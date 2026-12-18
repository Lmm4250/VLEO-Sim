"""Analytic, generated fixtures only. No access to game or flight archives."""
import hashlib
import io
import json
import math

import numpy as np

from physics_spec import header
from verify_lap13 import Audit, Reference, blocks
from verify_loads import FACES, norm, orbit

MU, R, EPOCH, DT = 398600435436096., 6596000., 2314872000., .02
O = math.sqrt(MU/R**3)
ALPHA = 6.e-12
END = 4*math.pi/(O+math.sqrt(O**2-4*math.pi*ALPHA))
N = math.ceil(END/DT)+1
NAMES = header()


class Central:
    mu = MU

    def __call__(self, t, p, period):
        r = norm(p)
        return MU/r, -MU*p/r[:, None]**3, np.zeros_like(p)


def fixture():
    span = float(EPOCH+(N-1)*DT-EPOCH)
    tags = dict(rows=N, span_s=span, angle_deg=math.degrees((O-.5*ALPHA*span)*span),
                capacity_Nms=.003, max_torque_Nm=.001, dipole_limit_Am2=.2, gps="True")
    cfg = dict(principal_to_B_urad=[0, 0, 0], principal_kg_m2=[.005, .013, .013],
               center_mass_B_m=[0., 0., .001], rpm_at_capacity=8500., rod_to_tam_m=[0., .08, 0.],
               rod_tau_ms=12, face_capacity_J_K=[70.]*6, core_capacity_J_K=1200.,
               body_flex_axis_B=[1., 0., 0.], body_flex_Hz=120., body_flex_J_kg_m2=.00002,
               motor_L_H=.002, motor_R_ohm=4., motor_Kt_Nm_A=.0045, motor_idle_W=.05,
               motor_efficiency=.85, density_log_sigma=0., density_multiplier=1.,
               battery_min_V=6., battery_max_V=8.4, battery_charge_A=.8, battery_discharge_A=2.)
    cfg.update({"wheel_"+a+"_axis_B": x.tolist() for a, x in zip("xyz", np.eye(3))})
    return tags, cfg


def make(i, j):
    # Exact circle at slowly decreasing angular rate. The radial correction
    # enforces this manufactured path. An opposing tangential force sets dΩ/dt.
    k = np.arange(i, j)
    zero = np.zeros_like(k, dtype=float)
    d = dict.fromkeys(NAMES, zero)
    def put(name, mat):
        for axis, col in zip("xyz", mat.T):
            d[name.replace("*", axis)] = col
    def const(name, val):
        d[name] = zero+val
    t = EPOCH+k*DT
    s = t-EPOCH
    d["ut_s"], d["t_s"], d["step_s"] = t, s, t-(EPOCH+(k-1)*DT)
    for a in ("applied", "hold", "sensor_feedback", "bus_power", "iri_ok", "field_ok", "af_valid",
              "motor_rl", "wave_rho_factor", "rho_multiplier"):
        const(a, 1)
    d["star_sample"] = (k%100 == 0).astype(float)
    d["tam_sample"] = (k%5 == 0).astype(float)
    for a in ("pilot_frame", "ref_age_s"):
        const(a, -1)
    for a, b in dict(physics_dt_s=DT, mass_kg=3.2, radius_m=6371000., h_rss_m=225000.,
                     mu_m3s2=MU, rotation_s=86164.09622750532, inc_deg=51.6, rho_kgm3=1.e-9, rho_base_kgm3=1.e-9,
                     ec=35., ec_cap=43.2, cell_V=7.6, cell_oc_V=7.6, T_core_K=297.,
                     ix_kgm2=.005, iy_kgm2=.013, iz_kgm2=.013, com_z_m=.001).items():
        const(a, b)
    inc = np.deg2rad(51.6)
    a = np.array([1., 0., 0.])
    b = np.array([0., np.cos(inc), np.sin(inc)])
    normal = np.cross(a, b)
    def path(t):
        theta = ((O-.5*ALPHA*t)*t)[:, None]
        return np.cos(theta)*a+np.sin(theta)*b, -np.sin(theta)*a+np.cos(theta)*b
    x, y = path(s)
    def halfstep(index):
        tt = EPOCH+index*DT-EPOCH+.5*DT
        return R*(O-ALPHA*tt[:, None])*path(tt)[1]
    raw = halfstep(k)
    put("*i_m", R*x)
    put("v*i_mps", raw)
    put("v*e_mps", raw)
    for name in ("ie_00", "ie_11", "ie_22"):
        const(name, 1.)
    put("v*_center_mps", .5*(raw+halfstep(k-1)))
    put("bx_i_*", y)
    put("by_i_*", np.broadcast_to(-normal, x.shape))
    put("bz_i_*", -x)
    w = O-ALPHA*s
    d["wy_b_radps"] = -w
    d["af_wy_radps"] = -w
    d["rate_error_radps"] = norm(w[:, None]*normal-np.cross(x, raw)/R)
    radial = R*(O**2-w[:, None]**2)*x
    put("grav_add_*_mps2", radial)
    put("grav_static_*_mps2", radial)
    drag = R*ALPHA*3.2
    put("f*_i_N", -drag*y)
    d["vs_x_mps"] = (raw*y).sum(axis=1)
    d["vs_y_mps"] = -(raw*normal).sum(axis=1)
    d["vs_z_mps"] = -(raw*x).sum(axis=1)
    d["drag_N"] = drag*d["vs_x_mps"]/norm(raw)
    const("fa_x_N", -drag)
    const("af_px_fx_N", -drag)
    d["rel_speed_mps"] = norm(raw)
    d["q_Pa"] = .5e-9*norm(raw)**2
    # External torque drives the rotor and the spinning carrier together.
    tau = 1.e-7
    motor = tau-.013*ALPHA
    for name, value in (("af_px_ty_Nm", tau), ("aero_y_Nm", tau), ("wheel_y_Nm", -motor),
                        ("axis_y_Nm", -motor), ("motor_y_Nm", motor), ("net_y_Nm", tau-motor)):
        const(name, value)
    d["hy_Nms"] = (k+1)*DT*motor
    d["wheel_peak_ratio"] = d["hy_Nms"]/.003
    speed_per_h = 8500*np.pi/.09
    mechanical = (k+.5)*DT*motor**2*speed_per_h
    current = motor/.0045
    for field in ("motor_y_A", "motor_start_y_A", "motor_end_y_A", "motor_rms_y_A"):
        const(field, current)
    d["spin_y_radps"] = k*DT*motor*speed_per_h
    const("motor_copper_W", 4*current**2)
    const("motor_inductive_J", .001*current**2)
    d["motor_terminal_W"] = d["spin_y_radps"]*motor+d["motor_copper_W"]
    const("motor_mid_adjust_W", .5*DT*motor**2*speed_per_h)
    d["adcs_W"] = d["wheel_power_W"] = .15+(mechanical+d["motor_copper_W"])/.85
    for key in FACES:
        const("T_"+key+"_K", 294.)
    const("aero_heat_W", .1)
    const("gas_px_Wm2", 10.)
    const("eps_base_W", 2.)
    d["solar_W"] = 2.+d["adcs_W"]
    d["solar_abs_W"] = d["solar_W"]+1.
    d["radiated_W"] = 3.1+d["wheel_power_W"]-mechanical
    return d


def reject(fn, expected):
    try:
        fn()
    except ValueError as exc:
        if expected not in str(exc):
            raise
        return
    raise AssertionError("Unexpected pass: "+expected)


def reference_check():
    # Compare the RSS acceleration with a numerical potential derivative on
    # synthetic samples, then cross-check cumulative residuals against v12.
    d = make(0, 200)
    def v(k):
        return np.column_stack([d[k.replace("*", a)] for a in "xyz"])
    grav = Reference(EPOCH)
    t, p, period = d["ut_s"], v("*i_m"), d["rotation_s"]
    _, g, tide = grav(t, p, period)
    L = 80.
    fd = np.column_stack([(grav(t, p+h, period)[0]-grav(t, p-h, period)[0])/(2*L)
                          for h in L*np.eye(3)])
    error = float(np.max(abs(g-fd)))
    assert error < 5.e-9
    # Cancel the known noncentral gravity in the manufactured forcing.
    extra = v("grav_add_*_mps2") - (g+MU*p/norm(p)[:, None]**3+tide)
    for a, value in zip("xyz", extra.T):
        d["grav_add_"+a+"_mps2"] = d["grav_static_"+a+"_mps2"] = value
    record = Audit(*fixture(), grav)
    record.append(d)
    q = orbit(d, v, v("f*_i_N"), v("f*_i_N"))
    assert abs(record.sums["residual_J_kg"]["peak"]-q["peak_residual_J_kg"]) < 2.e-7
    assert abs(record.sums["residual_h_m2_s"]["peak"]-q["peak_h_residual_m2_s"]) < 1.e-5
    return error


def main():
    sample = b"x,y\n1,2\n3,4\n5,6\n"
    sha = hashlib.sha256()
    pieces = list(blocks(io.BytesIO(sample), sha, ["x", "y"], size=2))
    assert len(pieces) == 2 and pieces[1]["y"][0] == 6 and sha.digest() == hashlib.sha256(sample).digest()
    reject(lambda: list(blocks(io.BytesIO(sample+b"3,nan\n"), sha, ["x","y"])), "nonfinite")
    # Full-width CSV with a one-row final block.
    stream = io.BytesIO()
    generated = make(0, 15)
    np.savetxt(stream, np.column_stack([generated[k] for k in NAMES]), delimiter=",",
               header=",".join(NAMES), comments="")
    stream.seek(0)
    partial = Audit(*fixture(), Central())
    for part in blocks(stream, hashlib.sha256(), NAMES, size=7):
        partial.append(part)
    assert partial.rows == 15
    # The first row of the next chunk must close the previous step.
    for field, delta, message in (("hy_Nms", 1.e-7, "rotor_step"), ("ec", -.01, "chemical_store"),
                                  ("ut_s", .02, "continuous_UT"), ("ref_source", 1., "ref_source"),
                                  ("nadir_deg", 1.2, "nadir_geometry"), ("motor_y_Nm", 1.e-6, "rotor_balance"),
                                  ("wind_n_mps", .1, "wind_motion"), ("fx_i_N", 1.e-5, "inertial_force")):
        record = Audit(*fixture(), Central())
        record.append(make(0, 3))
        second = make(3, 7)
        second[field] = second[field].copy()
        second[field][0] += delta
        reject(lambda: record.append(second), message)
    check = reference_check()
    test = Audit(*fixture(), Central())
    for i in range(0, N, 7301):
        test.append(make(i, min(N, i+7301)))
    result = test.finish()
    for name in ("orbital_work", "orbital_h", "body_h"):
        signal = {"orbital_work": "neutral_J_kg", "orbital_h": "neutral_h_m2_s", "body_h": "aero_Nms"}[name]
        old = test.sums[signal]
        test.sums[signal] = {"final": -1.e-17, "peak": 1.e-17}
        reject(test.finish, name+" ratio")
        test.sums[signal] = old
    print(json.dumps(dict(scope="synthetic", rows=N, intervals=N-1, sweep_deg=result["angle_deg"],
                          max_internal_W=result["internal_peak_W"], ratios=result["ratios"],
                          gravity_derivative_error_mps2=check), indent=2))


if __name__ == "__main__":
    main()
