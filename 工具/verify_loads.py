"""Read-only post-processing of archived 2U flights. Run with python -B.

No simulator, research workspace, trajectory propagation, native load function or
nominal force fixtures. V12 reuses the geometry-only clipping routine and checks
momentum, heat and torque independently. Outputs one JSON report in the local records directory.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

import numpy as np
from scipy.integrate import cumulative_trapezoid
from scipy.interpolate import CubicHermiteSpline
from scipy.spatial.transform import Rotation
from scipy.special import lpmv

from verify_models import config

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REF = HERE / "longarc/reference.dat"
FACES = "px py pz mx my mz".split()
NORMAL = np.vstack((np.eye(3), -np.eye(3)))
AREA = np.array([.01, .02, .02] * 2)
KB = 1.380649e-23
MASS = np.array([4, 16, 28, 32, 40, 1, 14]) * 1.66053906660e-27
ROT = np.array([0, 0, 1, 1, 0, 0, 0])
GX, GW = np.polynomial.legendre.leggauss(64)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dot(x, y):
    return (x * y).sum(-1)


def norm(x):
    return np.linalg.norm(x, axis=-1)


def check(value, limit, label):
    if not (np.isfinite(value) and value < limit):
        raise ValueError((label, value, limit))
    return float(value)


def collision_moments(approach, sigma):
    # Integrate the positive part of a shifted 1D Gaussian directly. Do not use
    # the erfc expressions or the non-dimensional force coefficients in the DLL.
    lo = np.clip(-approach / sigma, -11., 11.)
    half = .5 * (11. - lo[..., None])
    z = 11. + half * (GX - 1.)
    w = half * GW * np.exp(-.5 * z**2) / np.sqrt(2 * np.pi)
    u = approach[..., None] + sigma[..., None] * z
    w *= u
    return w.sum(-1), dot(w, u), dot(w, u * u)


def panels(cm, flow, spin, partial, temp, wall, cfg):
    # [step, face, point, xyz/species]. Point 0 is the uniform-flow comparison.
    lengths = np.array([.2, .1, .1])
    arm = np.repeat((.5 * NORMAL * lengths - cm)[:, None], 5, axis=1)
    for j in range(6):
        a, b = (j + 1) % 3, (j + 2) % 3
        arm[j, 1:, a] += lengths[a] / np.sqrt(12) * np.array([-1, -1, 1, 1])
        arm[j, 1:, b] += lengths[b] / np.sqrt(12) * np.array([-1, 1, -1, 1])
    n = NORMAL[:, None]
    u = flow[:, None, None] + np.cross(spin[:, None, None], arm)
    u[:, :, 0] = flow[:, None]
    un = dot(n, u)[..., None]
    vt = u - un * n
    T = temp[:, None, None, None]
    Tw = wall[:, :, None, None]
    rho = partial[:, None, None]
    sigma = np.sqrt(KB * T / MASS)
    m1, m2, m3 = collision_moments(un, sigma)
    sn = np.asarray(cfg["sigma_n"])[None, :, None, None]
    st = np.asarray(cfg["sigma_t"])[None, :, None, None]
    outgoing = np.sqrt(np.pi * KB * Tw / (2 * MASS))
    pressure = (rho * ((2 - sn) * m2 + sn * outgoing * m1)).sum(-1)
    shear = (rho * st * m1).sum(-1)
    force = -AREA[:, None, None] * (pressure[..., None] * n + shear[..., None] * vt)
    moment = np.cross(arm, force)
    # Tangential velocity variance and the two active rotations of N2 and O2.
    energy = .5 * (m3 + (dot(vt, vt)[..., None] + 2 * sigma**2) * m1)
    energy += (ROT * (T - Tw) - 2 * Tw) * KB / MASS * m1
    flux = cfg["heat_accommodation"] * (rho * energy).sum(-1)
    return (force[:, :, 1:].mean(2), moment[:, :, 1:].mean(2),
            moment[:, :, 0].sum(1), flux[:, :, 0], flux[:, :, 1:].mean(2))


def orbit(d, v, force_i, air_i):
    # With a co-rotating geopotential the Jacobi energy changes through work
    # against the velocity relative to the *rotating frame*, without winds.
    rows = REF.read_text(encoding="ascii").splitlines()
    mu, radius, count = map(float, rows[0].split())
    if count != 62 or abs(mu - d["mu_m3s2"][0]) > 1:
        raise ValueError("Different gravity model")
    p, u = v("*i_m"), v("v*_center_mps")
    w = 2 * np.pi / d["rotation_s"][0]
    vrot = u - np.cross([0, 0, w], p)
    r = norm(p)
    # Reference.dat contains the game's own rotating potential. For v12 the
    # archived ITRF longitude includes EOP and cannot be used for this term.
    lon = np.arctan2(p[:,1],p[:,0])-w*np.remainder(d["ut_s"],d["rotation_s"]) if "ie_00" in d else np.arctan2(d["ye_m"], d["xe_m"])
    extra = v("grav_add_*_mps2") if "ie_00" in d else np.zeros_like(p)
    potential = mu / r
    # A second test uses orbital angular momentum. The central acceleration
    # cancels in r x a. Differentiate only the north/east harmonics on a sphere.
    radial = p / r[:, None]
    z, h = radial[:, 2], norm(radial[:, :2])
    if min(h) < 1.e-8:
        raise ValueError("Orbital gradient at a geographic pole is undefined in this chart")
    east = np.cross([0, 0, 1], radial) / h[:, None]
    north = np.cross(radial, east)
    an, ae = np.zeros_like(r), np.zeros_like(r)
    for n, m, c, s in np.loadtxt(rows[1:63]):
        # reference.dat stores denormalized coefficients without Condon-Shortley sign.
        P = (-1)**int(m) * lpmv(m, n, z)
        prev = (-1)**int(m) * lpmv(m, n-1, z) if n > m else 0.
        A = mu / r * (radius / r)**n
        B = c * np.cos(m * lon) + s * np.sin(m * lon)
        potential += A * P * B
        an += A * B * ((n+m) * prev - n*z*P) / (h * r)
        ae += A * P * m * (s*np.cos(m*lon) - c*np.sin(m*lon)) / (h * r)
    E = .5 * dot(u, u) - w * np.cross(p, u)[:, 2] - potential
    for start in (63, 80):
        t = d["ut_s"] - float(rows[start].split()[0])
        if 0 <= t[0] < t[-1] <= 9000:
            break
    else:
        raise ValueError("No Sun/Moon samples for this time span")
    ephem = np.loadtxt(rows[start+1:start+17])
    align = Rotation.from_euler("z", -99.950408751145, degrees=True)
    tide = np.zeros_like(u)
    for k, gm in ((0, 1.3271244004193938e20), (6, 4.9028000661637961e12)):
        spline = CubicHermiteSpline(np.arange(len(ephem)) * 600, ephem[:, k:k+3],
                                   ephem[:, k+3:k+6], extrapolate=False)
        x = align.apply(spline(t))
        tide += gm * ((x - p) / norm(x - p)[:, None]**3 - x / norm(x)[:, None]**3)
    def work(acc):
        return cumulative_trapezoid(dot(vrot, acc), t, initial=0.)
    Wt, W, Wa = work(tide), work(force_i / d["mass_kg"][:, None]), work(air_i / d["mass_kg"][:, None])
    We = work(extra)
    residual = E - E[0] - Wt - W - We
    def orbit_h(acc):
        return cumulative_trapezoid(np.cross(p, acc), t, axis=0, initial=0.)
    H = np.cross(p, u)
    dH = H - H[0] - orbit_h(an[:, None]*north + ae[:, None]*east + tide + extra + force_i / d["mass_kg"][:, None])
    dH_air = orbit_h(air_i / d["mass_kg"][:, None])
    if not (W[-1] < 0 and Wa[-1] < 0):
        raise ValueError("Work sign")
    return dict(delta_jacobi_J_kg=E[-1]-E[0], tidal_work_J_kg=Wt[-1], gravity_correction_J_kg=We[-1],
                omit_gravity_peak_J_kg=max(abs(residual+We)),double_gravity_peak_J_kg=max(abs(residual-We)),
                non_gravity_work_J_kg=W[-1], neutral_work_J_kg=Wa[-1],
                final_residual_J_kg=residual[-1], peak_residual_J_kg=max(abs(residual)),
                peak_over_abs_neutral_work=max(abs(residual))/abs(Wa[-1]),
                peak_h_residual_m2_s=max(norm(dH)), peak_h_neutral_m2_s=max(norm(dH_air)),
                peak_h_ratio=max(norm(dH))/max(norm(dH_air)),
                final_residual_omit_neutral_J_kg=residual[-1]+Wa[-1],
                final_residual_double_neutral_J_kg=residual[-1]-Wa[-1])


def flexible_momentum(d, v):
    dt = d["physics_dt_s"][:,None]
    if "body_flex_q_rad" not in d:
        a = np.zeros((len(dt),3))
        return a,a,a
    end = v("body_flex_h_*_Nms")
    mean = v("body_flex_mean_h_*_Nms")
    reaction = v("body_flex_tau_*_Nm")
    recovered = end + dt*(reaction + np.cross(v("w*_b_radps"),mean))
    check(max(norm(recovered[1:]-end[:-1])),1.e-17,"flex angular momentum")
    return np.vstack((recovered[0],end[:-1])),mean,end


def pointing(d, v, R, torque, cfg):
    dt = d["physics_dt_s"][:, None]
    # Undo only this step's wheel update to synchronize with measured rate.
    W = np.stack([cfg.get("wheel_"+k+"_axis_B", a) for k, a in zip("xyz", np.eye(3))])
    W = W / norm(W)[:, None]
    J = Rotation.from_rotvec(np.array(cfg.get("principal_to_B_urad", np.zeros(3))) * 1.e-6)
    carrier = J.apply(v("i*_kgm2") * J.inv().apply(v("w*_b_radps")))
    flex,_,_ = flexible_momentum(d,v)
    H = R.apply(carrier + v("h*_Nms") @ W + v("wheel_*_Nm") * dt + flex)
    def impulse(x):
        return np.cumsum((dt * R.apply(x))[:-1], axis=0)
    remaining = H[1:] - H[0] - impulse(sum(v(k + "_*_Nm") for k in ("srp", "gg", "mag", "residual", "plasma")))
    aero = impulse(torque)
    peak = max(norm(aero))
    error = max(norm(remaining - aero))
    return dict(peak_aero_impulse_Nms=peak, peak_residual_Nms=error,
                peak_over_peak_aero_impulse=error/peak if peak else None,
                omit_neutral_peak_residual_Nms=max(norm(remaining)),
                double_neutral_peak_residual_Nms=max(norm(remaining - 2 * aero)))


def internal(d, v, cfg, tags, wall, heat):
    # Body thermal storage + chemical, polarization, rotor and coil energies.
    # Recover end-of-step rod moment from the telemetered pre-step self-field.
    dt = d["physics_dt_s"]
    x = np.array(cfg["rod_to_tam_m"])
    axis = x / norm(x)
    start = v("tam_self_*_T") * norm(x)**3 / 1.e-7 @ (1.5 * np.outer(axis, axis) - np.eye(3))
    tau = cfg["rod_tau_ms"] * .001
    cmd = v("rod_cmd_*_Am2")
    end = cmd + np.exp(-dt[:, None] / tau) * (start - cmd)
    coil = .5 * (1.2/.04) * tau * dot(end, end)
    rotor = .5 * dot(v("h*_Nms"), v("h*_Nms")) * cfg["rpm_at_capacity"] * np.pi / (30 * float(tags["capacity_Nms"]))
    storage = 1000 * d["ec"] + d["cell_rc_J"] + rotor + coil
    capacity = np.r_[cfg["face_capacity_J_K"], cfg["core_capacity_J_K"]]
    thermal = np.diff(np.c_[wall, d["T_core_K"]], axis=0) @ capacity
    plasma = .5 * norm(v("ion_*_N")) * norm(v("v*e_mps"))
    incoming = (d["solar_abs_W"] + d["earth_abs_W"] - d["radiated_W"] + plasma)[1:] + heat
    if "motor_inductive_J" in d:
        storage = storage + d["motor_inductive_J"] + d["eddy_stored_J"]
        # The mechanical carrier is outside this heat / electric / rotor
        # account. Only the irreversible part of structural work enters it.
        incoming += d["eddy_input_W"][1:] + d["body_flex_heat_W"][1:]
        check(max(abs(np.diff(d["motor_inductive_J"])/dt[1:]-d["motor_inductive_W"][1:])),1.e-10,"winding field")
        check(max(abs(np.diff(d["eddy_stored_J"])/dt[1:]-d["eddy_input_W"][1:]+d["eddy_heat_W"][1:])),1.e-12,"eddy energy")
        flex0,mean,end=flexible_momentum(d,v)
        a=np.array(cfg["body_flex_axis_B"]);a/=np.linalg.norm(a)
        q=d["body_flex_q_rad"];qd=d["body_flex_rate_radps"];mu=cfg["body_flex_J_kg_m2"]
        check(max(norm(end-mu*qd[:,None]*a)),1.e-17,"flex state")
        check(max(abs(d["body_flex_energy_J"]-.5*mu*(qd**2+(2*np.pi*cfg["body_flex_Hz"]*q)**2))),1.e-17,"flex energy")
        check(max(norm(mean[1:]-mu*np.diff(q)[:,None]*a/dt[1:,None])),1.e-17,"flex mean momentum")
        if min(d["body_flex_heat_W"])<0:raise ValueError("Negative mechanical dissipation")
    residual = (thermal + np.diff(storage)) / dt[1:] - incoming
    return dict(max_error_W=check(max(abs(residual)), 1.e-6, "internal energy"),
                gas_energy_J=heat @ dt[1:], omit_gas_max_error_W=max(abs(residual + heat)))


def audit(key):
    match = re.fullmatch(r"(?:(KSP-RO|KSP-Lab)\.)?(VLEO_Principia_\d{8}_\d{6}_\d{3})(?:\.csv)?", key)
    if not match:
        raise ValueError("Expected KSP-RO.VLEO_Principia_YYYYMMDD_hhmmss_fff or KSP-Lab equivalent")
    path = ROOT / ("数据/历史资料/旧版文件/KSP-Lab" if match[1]=="KSP-Lab" else "KSP-RO") / "OrbitData" / (match[2] + ".csv")
    meta, ini = path.with_suffix(".txt"), path.with_suffix(".ini")
    tags = dict(s.split("=", 1) for s in meta.read_text(encoding="utf-8-sig").splitlines() if "=" in s)
    cfg = config(ini)
    with path.open(encoding="utf-8-sig") as f:
        names = next(f).strip().split(",")
        raw = np.loadtxt(f, delimiter=",")
    d = dict(zip(names, raw.T))
    if (tags["aero"] != "2" or tags["panel_rotation"] != "True" or tags["gas_energy"] != "True"
            or raw.shape != (int(tags["rows"]), len(d)) or not np.isfinite(raw).all()
            or np.any(d["applied"] != 1) or max(abs(np.diff(d["ut_s"]) - .02)) > 1.e-5):
        raise ValueError("Expected complete 50 Hz 2U flight with coupled panels")
    def v(pattern):
        return np.column_stack([d[pattern.replace("*", k)] for k in "xyz"])
    def faces(pattern):
        return np.column_stack([d[pattern.replace("?", k)] for k in FACES])
    B = np.stack([v("b" + k + "_i_*") for k in "xyz"], axis=2)
    R = Rotation.from_matrix(B)
    cm = np.fromstring(tags["cm_m"], sep=",")
    w = 2 * np.pi / d["rotation_s"][0]
    if "ie_00" in d:
        earth_rate = v("earth_w*_radps")
        ie = np.stack([d[f"ie_{a}{b}"] for a in range(3) for b in range(3)], axis=-1).reshape(-1, 3, 3)
    else:
        earth_rate = np.array([0., 0., w])
        ie = Rotation.from_euler("z", -w * (d["ut_s"] % d["rotation_s"])[:, None]).as_matrix()
    phi, lam = np.radians(d["lat_geod_deg"]), np.radians(d["lon_deg"])
    east = np.column_stack((-np.sin(lam), np.cos(lam), np.zeros_like(phi)))
    north = np.column_stack((-np.sin(phi)*np.cos(lam), -np.sin(phi)*np.sin(lam), np.cos(phi)))
    wind = d["wind_n_mps"][:, None] * north + d["wind_e_mps"][:, None] * east
    wind += d["wind_up_mps"][:, None] * np.cross(east, north)
    rel = v("v*i_mps") - np.cross(earth_rate, v("*i_m")) - np.einsum("nji,nj->ni", ie, wind)
    flow = np.einsum("nji,nj->ni", B, rel)
    spin = v("w*_b_radps") - np.einsum("nji,nj->ni", B, np.broadcast_to(earth_rate, flow.shape))
    wall = faces("T_?_K")
    partial = d["rho_kgm3"][:, None] * np.column_stack([d["frac_" + s] for s in "He O N2 O2 Ar H N".split()])
    # Wall temperatures are post-step. Row zero has no archived preceding wall state.
    detail = int(d.get("aero_detail_mask", [0])[0])
    replay = panels
    masses = MASS
    if "aero_detail_mask" in d:
        expected = int(cfg["aero_geometry"]) + 2*int(cfg["aero_surface_response"])
        if np.any(d["aero_detail_mask"] != expected):
            raise ValueError("Detail flags disagree with the archived configuration")
        if cfg["density_log_sigma"] == 0:
            check(max(abs(d["rho_multiplier"] - cfg["density_multiplier"] * d["wave_rho_factor"])), 1.e-11, "density")
        if cfg["vertical_wind_sigma_mps"] == 0:
            check(max(abs(d["wind_up_mps"] - cfg["vertical_wind_bias_mps"] - d["wave_up_mps"])), 1.e-10, "vertical wind")
        if detail:
            from verify_aero12 import Replay
            replay = Replay(cfg, tags["neutral_model"] == "NRLMSIS-2.1")
            masses = replay.mass
    blocks = []
    for i in range(1, len(raw), 64):
        j = min(i + 64, len(raw))
        blocks.append(replay(cm, flow[i:j], spin[i:j], partial[i:j], d["T_K"][i:j], wall[i-1:j-1], cfg))
    F, M, uniform, flux, rotating_flux = map(np.concatenate, zip(*blocks))
    targetF, targetM = [np.stack([v("af_" + k + pat) for k in FACES], axis=1)[1:] for pat in ("_f*_N", "_t*_Nm")]
    air, torque, heat = F.sum(1), M.sum(1), flux @ AREA
    air_all = np.vstack((v("fa_*_N")[0], air))
    torque_all = np.vstack((v("aero_*_Nm")[0], torque))
    force = air_all + v("photon_*_N") + v("ion_*_N") + v("lorentz_*_N")
    FI = np.einsum("nij,nj->ni", B, force)
    spin_delta = torque - uniform
    shift = np.cross(-cm, air)
    drag = -dot(F, flow[1:, None]) / norm(flow[1:])[:, None]
    errors = dict(flow_mps=check(max(norm(flow - v("vs_*_mps"))), 1.e-7, "flow"),
                  force_N=check(norm(F - targetF).max(), 1.e-14, "panel force"),
                  moment_Nm=check(norm(M - targetM).max(), 1.e-15, "panel torque"),
                  spin_Nm=check(max(norm(spin_delta - v("af_spin_*_Nm")[1:])), 1.e-15, "spin"),
                  flux_Wm2=check(abs(flux - faces("gas_?_Wm2")[1:]).max(), 1.e-8, "heat"),
                  total_i_N=check(max(norm(FI - v("f*_i_N"))), 1.e-14, "inertial force"))
    if np.any(drag.sum(1) <= 0):
        raise ValueError("Expected opposing drag")
    loads = dict(drag_N=drag.sum(1).mean(), drag_by_face_N=drag.mean(0).tolist(),
                 gas_heat_W=heat.mean(), gas_heat_by_face_W=(flux.mean(0)*AREA).tolist(),
                 flow_frame_removed_W=(-dot(air, flow[1:]) - dot(torque, spin[1:])).mean(),
                 torque_Nm=torque.mean(0).tolist(), arm_shift_Nm=shift.mean(0).tolist(),
                 about_geometry_center_Nm=(torque-shift).mean(0).tolist(),
                 spin_increment_Nm=spin_delta.mean(0).tolist(),
                 rotating_heat_max_difference_W=max(abs((rotating_flux - flux) @ AREA)),
                 min_Kn=min(d["Kn"]),
                 integer_mass_number_relative_error=max(abs((partial / MASS).sum(1)/d["number_m3"] - 1)),
                 kernel_mass_number_relative_error=max(abs((partial / masses).sum(1)/d["number_m3"] - 1)))
    if detail:
        errors.update(replay.verify(d))
        loads["geometry_source"] = "native clipping only, independent gas momentum and heat integration"
    orbital = orbit(d, v, FI, np.einsum("nij,nj->ni", B, air_all))
    attitude = pointing(d, v, R, torque_all, cfg)
    # Regression screen only. Retain the metrics even if the neutral signal is too weak.
    passed = (orbital["peak_over_abs_neutral_work"] < .005 and orbital["peak_h_ratio"] < .005
              and attitude["peak_over_peak_aero_impulse"] is not None and attitude["peak_over_peak_aero_impulse"] < .002)
    return dict(source=tags["source"], run=path.parent.parent.name+"."+path.stem, rows=len(raw), rederived_rows=len(air),
                hashes={ext: sha(path.with_suffix(ext)) for ext in (".csv",".ini",".txt",".camera.ini",".spots",".uncertainty.json",".desk.json") if path.with_suffix(ext).exists()}, max_errors=errors, means_and_limits=loads,
                orbit=orbital, attitude=attitude, internal=internal(d, v, cfg, tags, wall, heat), short_arc_screen=bool(passed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", help="KSP-RO.VLEO_Principia_YYYYMMDD_hhmmss_fff ...")
    parser.add_argument("-o", "--output", default="载荷交叉核验.json", help="JSON file name under 记录")
    args = parser.parse_args()
    name = args.output
    if not re.fullmatch(r"[\w. -]+\.json", name):
        parser.error("Use a JSON basename without directories")
    if not name.startswith("载荷交叉核验"):
        name = "载荷交叉核验_" + name
    results = [audit(k) for k in args.runs]
    report = dict(face_order=FACES, reference_sha256=sha(REF), records=results)
    out = ROOT / "记录" / name
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    for result in results:
        print(result["run"], "short_arc_screen", result["short_arc_screen"], "orbit W, H, body H ratios",
              result["orbit"]["peak_over_abs_neutral_work"], result["orbit"]["peak_h_ratio"],
              result["attitude"]["peak_over_peak_aero_impulse"])
