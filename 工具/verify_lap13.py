"""Streaming audit of the v13 autonomous, coupled 225 km acceptance lap."""
import argparse
import hashlib
import io
import itertools
import json
import math
import re
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicHermiteSpline
from scipy.spatial.transform import Rotation
from scipy.special import lpmv

from verify_loads import AREA, FACES, REF, ROOT, config, dot, norm, flexible_momentum, internal

BLOCK = 8192
KEY = r"KSP-RO\.(VLEO_Principia_\d{8}_\d{6}_\d{3})"
TOL = dict(orbital_work=.005, orbital_h=.005, body_h=.002,
           nadir_deg=1., rate_error_radps=.01)


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def blocks(stream, sha, header, size=BLOCK):
    raw = stream.readline()
    sha.update(raw)
    names = raw.decode("utf-8-sig").strip().split(",")
    require(names == header and len(set(names)) == len(names), "CSV header differs from flight schema")
    while True:
        lines = list(itertools.islice(stream, size))
        if not lines:
            break
        buf = b"".join(lines)
        sha.update(buf)
        a = np.loadtxt(io.BytesIO(buf), delimiter=",", ndmin=2, comments=None)
        require(a.shape == (len(lines), len(names)) and np.isfinite(a).all(), "Missing or nonfinite telemetry")
        yield dict(zip(names, a.T))


class Reference:
    """RSS potential and full Cartesian gradient, using verify_loads' SI convention."""
    def __init__(self, epoch):
        lines = REF.read_text(encoding="ascii").splitlines()
        self.mu, self.radius, count = map(float, lines[0].split())
        self.coef = np.loadtxt(lines[1:63])
        require(count == len(self.coef) == 62, "Expected RSS non-central coefficients")
        start = next((k for k in (63, 80) if float(lines[k].split()[0]) == epoch), None)
        require(start is not None, "Unknown ephemeris epoch")
        ephem = np.loadtxt(lines[start+1:start+17])
        align = Rotation.from_euler("z", -99.950408751145, degrees=True)
        self.tides = [(gm, CubicHermiteSpline(epoch+np.arange(16)*600.,
                      align.apply(ephem[:, j:j+3]), align.apply(ephem[:, j+3:j+6]), extrapolate=False))
                      for gm, j in ((1.3271244004193938e20, 0), (4.9028000661637961e12, 6))]

    def __call__(self, t, p, period):
        r = norm(p)
        lon = np.arctan2(p[:, 1], p[:, 0])-2*np.pi*np.remainder(t, period)/period
        radial = p/r[:, None]
        z, h = radial[:, 2], norm(radial[:, :2])
        require(np.min(h) > 1.e-8, "Orbit outside nonpolar chart")
        east = np.cross([0., 0., 1.], radial)/h[:, None]
        north = np.cross(radial, east)
        U = self.mu/r
        gr = -U/r
        gn, ge = np.zeros_like(r), np.zeros_like(r)
        for n, m, c, s in self.coef:
            # Unnormalized associated Legendre functions without Condon-Shortley sign.
            P = (-1)**int(m)*lpmv(m, n, z)
            prev = (-1)**int(m)*lpmv(m, n-1, z) if n > m else 0.
            scale = self.mu/r*(self.radius/r)**n
            co, si = np.cos(m*lon), np.sin(m*lon)
            A = scale*(c*co+s*si)
            U += A*P
            gr -= (n+1)*A*P/r
            gn += A*((n+m)*prev-n*z*P)/(h*r)
            ge += scale*m*P*(s*co-c*si)/(h*r)
        tide = np.zeros_like(p)
        for mu, spline in self.tides:
            x = spline(t)
            tide += mu*((x-p)/norm(x-p)[:, None]**3-x/norm(x)[:, None]**3)
        return U, gr[:, None]*radial + gn[:, None]*north + ge[:, None]*east, tide


class Audit:
    def __init__(self, tags, settings, gravity):
        self.tags, self.cfg, self.gravity = tags, settings, gravity
        self.rows = 0
        self.previous = None
        self.checks, self.sums, self.ranges, self.counters = {}, {}, {}, {}
        self.W = np.array([settings["wheel_"+k+"_axis_B"] for k in "xyz"])
        self.W /= norm(self.W)[:, None]
        require(np.linalg.det(self.W) >= .5, "Invalid wheel triad")
        self.J = Rotation.from_rotvec(np.array(settings["principal_to_B_urad"])*1.e-6)
        self.cap = float(tags["capacity_Nms"])

    def gate(self, name, values, limit, intervals=False):
        x = np.abs(values)
        i = int(np.argmax(x))
        val = float(x.flat[i])
        row = self.offset + int(np.unravel_index(i, x.shape)[0]) + int(intervals)
        require(val < limit, f"{name} at row {row}: {val} >= {limit}")
        if name not in self.checks or val > self.checks[name]["peak"]:
            self.checks[name] = dict(peak=val, row=row, bound=float(limit))

    def add(self, key, delta):
        # Each input row represents one NEW interval, even at a block boundary.
        total = self.sums.setdefault(key, dict(final=0., peak=-1., row=-1))
        trace = np.cumsum(delta, axis=0) + total["final"]
        size = norm(trace) if trace.ndim == 2 else np.abs(trace)
        j = int(np.argmax(size))
        if size[j] > total["peak"]:
            total.update(peak=float(size[j]), row=self.offset+j+1)
        total["final"] = trace[-1].tolist()

    def orbit(self, d, v, fi, air):
        t, period = d["ut_s"], d["rotation_s"]
        p, u = v("*i_m"), v("v*_center_mps")
        mass = d["mass_kg"][:, None]
        r, dt = norm(p), np.diff(t)
        w = 2*np.pi/period
        h = np.cross(p, u)
        a = p[:-1]/r[:-1, None]
        b = p[1:]/r[1:, None]
        swept = np.rad2deg(np.arctan2(norm(np.cross(a, b)), dot(a, b)))
        require(np.all((swept > 0) & (swept < .003)), "Invalid sweep increment")
        self.add("sweep_deg", swept)
        self.last_angle = float(swept[-1])
        self.gate("gravity_mu_m3s2", d["mu_m3s2"]-self.gravity.mu, 1.)
        self.gate("RSS_height_m", d["h_rss_m"]+d["radius_m"]-r, 1.e-5)
        raw = v("v*i_mps")
        self.gate("centred_velocity_mps", norm(u[1:]-.5*(raw[1:]+raw[:-1])), 1.e-8, True)
        U, g, tide = self.gravity(t, p, period)
        extra = v("grav_add_*_mps2")
        self.gate("differential_gravity_mps2", norm(extra-sum(v("grav_"+k+"_*_mps2")
                  for k in ("static", "solid", "ocean", "pn"))), 1.e-15)
        # Game rotation for Jacobi work. ITRF, wind and spin enter collisions only.
        E = .5*dot(u, u)-w*h[:, 2]-U
        rotating = u-w[:, None]*np.cross([0., 0., 1.], p)
        def trap(x):
            return .5*(x[1:]+x[:-1])*(dt[:, None] if x.ndim == 2 else dt)
        def work(x):
            return trap(dot(rotating, x))
        def impulse(x):
            return trap(np.cross(p, x))
        ext = tide+extra+fi/mass
        de = np.diff(E)-work(ext)
        dh = np.diff(h, axis=0)-impulse(g+ext)
        neutral, ah = work(air/mass), impulse(air/mass)
        for name, value in (("delta_jacobi", np.diff(E)), ("sun_moon", work(tide)),
                            ("gravity_correction", work(extra)), ("non_gravity", work(fi/mass)),
                            ("neutral", neutral), ("residual", de), ("omit_neutral", de+neutral),
                            ("double_neutral", de-neutral)):
            self.add(name+"_J_kg", value)
        for name, value in (("delta_orbit_h", np.diff(h, axis=0)), ("gravity_h", impulse(g+tide+extra)),
                            ("non_gravity_h", impulse(fi/mass)), ("neutral_h", ah),
                            ("residual_h", dh), ("omit_neutral_h", dh+ah), ("double_neutral_h", dh-ah)):
            self.add(name+"_m2_s", value)
        # Absolute local jump budget from the ULP of the UT clock and 50 Hz
        # centred-velocity alignment. Separate full-lap ratios bound slow drift.
        epsilon = 8*np.spacing(t[1:])
        speed, acc = norm(u[1:]), norm((g+ext)[1:])
        dr, dv = speed*epsilon, acc*epsilon
        self.gate("position_jump_units", norm(np.diff(p, axis=0)-trap(u))/dr, 1., True)
        self.gate("velocity_jump_units", norm(np.diff(u, axis=0)-trap(g+ext))/dv, 1., True)
        self.gate("jacobi_jump_units", de/(speed*dv+acc*dr), 1., True)
        self.gate("orbital_h_jump_units", norm(dh)/(r[1:]*dv+speed*dr), 1., True)

    def rotation(self, d, v, B, face_torque):
        cfg = self.cfg
        dt = d["physics_dt_s"][:, None]
        R = Rotation.from_matrix(B)
        h, axis = v("h*_Nms"), v("axis_*_Nm")
        motor, friction, stop = [v(k+"_*_Nm") for k in ("motor", "fric", "stop")]
        initial = h+axis*dt
        self.gate("rotor_step_Nms", norm(initial[1:]-h[:-1]), 2.e-14, True)
        self.gate("rotor_balance_Nm", norm(axis+motor+friction+stop), 1.e-12)
        self.gate("action_reaction_Nm", norm(axis@self.W-v("wheel_*_Nm")), 1.e-14)
        self.gate("wheel_capacity_ratio", np.max(abs(h), axis=1)/self.cap, 1.000001)
        self.gate("wheel_ratio", np.max(abs(h), axis=1)/self.cap-d["wheel_peak_ratio"], 1.e-12)
        self.gate("motor_Nm", np.max(abs(motor), axis=1), float(self.tags["max_torque_Nm"])+1.e-9)
        # A wheel's electromagnetism supplies its rotor. Neither its torque nor
        # bearing reaction is an external input to the whole assembly.
        scale = cfg["rpm_at_capacity"]*np.pi/(30*self.cap)
        spin = v("spin_*_radps")
        self.gate("rotor_speed_radps", spin-initial*scale, 1.e-8)
        self.gate("motor_current_A", v("motor_*_A")-motor/cfg["motor_Kt_Nm_A"], 1.e-10)
        i0, i1, rms = (v("motor_"+k+"_*_A") for k in ("start", "end", "rms"))
        L, resistance = cfg["motor_L_H"], cfg["motor_R_ohm"]
        self.gate("winding_J", d["motor_inductive_J"]-.5*L*dot(i1, i1), 1.e-12)
        self.gate("copper_W", d["motor_copper_W"]-resistance*dot(rms, rms), 1.e-10)
        circuit = resistance*rms*rms + motor*spin + .5*L*(i1*i1-i0*i0)/dt
        correction = motor*(h*scale-spin)*.5
        for name, expected in (("terminal", circuit), ("mid_adjust", correction),
                               ("brake", np.maximum(0., -circuit-correction))):
            self.gate(name+"_W", expected.sum(axis=1)-d["motor_"+name+"_W"], 1.e-10)
        power = 3*cfg["motor_idle_W"]+np.maximum(0., circuit+correction).sum(axis=1)/cfg["motor_efficiency"]
        self.gate("wheel_power_W", d["wheel_power_W"]-power, 1.e-9)
        self.gate("dipole_Am2", norm(v("dipole_*_Am2")), float(self.tags["dipole_limit_Am2"])+1.e-10)
        self.gate("magnetic_torque_Nm", norm(np.cross(v("dipole_*_Am2")+v("disturbance_*_Am2"), v("geomag_*_T"))
                  -v("mag_*_Nm")-v("residual_*_Nm")), 1.e-15)
        self.gate("mass_centre_m", v("com_*_m")-cfg["center_mass_B_m"], 1.e-8)
        self.gate("principal_kg_m2", v("i*_kgm2")-cfg["principal_kg_m2"], 1.e-8)
        omega = v("w*_b_radps")
        wheel = initial@self.W
        self.gate("gyro_Nm", norm(v("gyro_*_Nm")+np.cross(omega, wheel)), 1.e-14)
        other = sum(v(k+"_*_Nm") for k in ("srp", "gg", "mag", "residual", "plasma"))
        pos = v("*i_m")
        distance = norm(pos)
        radial = np.einsum("nji,nj->ni", B, pos/distance[:, None])
        Jr = self.J.apply(cfg["principal_kg_m2"]*self.J.inv().apply(radial))
        central = (3*398600441500000./distance**3)[:, None]*np.cross(radial, Jr)
        self.gate("gravity_gradient_Nm", norm(v("gg_*_Nm")-v("gg_extra_*_Nm")-central), 3.e-13)
        ext = other+face_torque
        net = ext+v("wheel_*_Nm")+v("gyro_*_Nm")+v("body_flex_tau_*_Nm")
        self.gate("net_torque_Nm", norm(net-v("net_*_Nm")), 1.e-15)
        # Body and rate are at step start. Reconstruct wheel and flex states there.
        carrier = self.J.apply(v("i*_kgm2")*self.J.inv().apply(omega))
        flex, _, _ = flexible_momentum(d, v)
        H = R.apply(carrier+wheel+flex)
        total = np.diff(H, axis=0)
        impulse = (dt*R.apply(ext))[:-1]
        aero = (dt*R.apply(face_torque))[:-1]
        err = total-impulse
        for name, value in (("body_delta_h", total), ("external", impulse), ("aero", aero),
                            ("body_residual", err), ("omit_aero", err+aero), ("double_aero", err-aero),
                            ("wheel_carrier_exchange", (dt*R.apply(v("wheel_*_Nm")))[:-1])):
            self.add(name+"_Nms", value)
        scale_h = norm(carrier)+norm(wheel)+norm(flex)
        roundoff = 32*np.finfo(np.float32).eps*(scale_h+1.e-6)
        rotation = dt[:, 0]**2*(norm(omega)*norm(ext)+scale_h*norm(net)/min(cfg["principal_kg_m2"]))
        self.gate("body_h_jump_units", norm(err)/(roundoff+rotation)[:-1], 1., True)
        self.gate("nadir_geometry_deg", d["nadir_deg"]-np.rad2deg(np.arctan2(
                  norm(np.cross(B[:, :, 2], -pos)), dot(B[:, :, 2], -pos))), 1.e-6)
        rate = R.apply(omega)-np.cross(pos, v("v*i_mps"))/distance[:, None]**2
        self.gate("rate_geometry_radps", d["rate_error_radps"]-norm(rate), 1.e-8)
        self.gate("nadir_deg", d["nadir_deg"], TOL["nadir_deg"])
        self.gate("rate_error_radps", d["rate_error_radps"], TOL["rate_error_radps"])
        self.gate("B_orthogonality", B.transpose(0, 2, 1)@B-np.eye(3), 2.e-6)
        require(np.all(np.linalg.det(B) > 0.), "Left-handed body triad")

    def energy(self, d, v, flux):
        dt = d["physics_dt_s"]
        cfg = self.cfg
        wall = np.column_stack([d["T_"+k+"_K"] for k in FACES])
        heat = flux@AREA
        self.gate("face_heating_W", heat-d["aero_heat_W"], 1.e-10)
        self.gate("heat_residual_W", d["heat_residual_W"], 1.e-5)
        cell, amp, chem = d["cell_V"], d["cell_A"], d["cell_chemical_W"]
        require(np.all((cell >= cfg["battery_min_V"]-1.e-7) & (cell <= cfg["battery_max_V"]+1.e-7)
                & (amp >= -cfg["battery_charge_A"]-1.e-7) & (amp <= cfg["battery_discharge_A"]+1.e-7)),
                "Cell envelope")
        require(np.all((d["ec"] >= 0) & (d["ec"] <= d["ec_cap"]+1.e-5) & (d["cell_heat_W"] >= -1.e-9)),
                "Invalid cell charge or heat")
        require(np.all((wall > 1) & (wall < 1500)) and np.all((d["T_core_K"] > 1) &
                (d["T_core_K"] < 1500)), "Thermal envelope")
        self.gate("ADCS_W", d["adcs_W"]-d["wheel_power_W"]-d["mtq_W"], 1.e-10)
        self.gate("electrical_W", cell*amp-d["cell_W"], 1.e-10)
        self.gate("chemical_W", d["cell_oc_V"]*amp-chem, 1.e-10)
        self.gate("cell_W", chem-d["cell_W"]-d["cell_heat_W"]-d["cell_rc_W"], 1.e-10)
        self.gate("polarization_W", np.diff(d["cell_rc_J"])/dt[1:]-d["cell_rc_W"][1:], 1.e-9, True)
        self.gate("chemical_store_W", 1000*np.diff(d["ec"])/dt[1:]+chem[1:], 1.e-5, True)
        self.gate("EPS_step_W", d["eps_error_W"], 1.e-8)
        self.gate("unmet_W", d["unmet_W"], 1.e-8)
        incoming = d["solar_W"]-d["eps_base_W"]-d["adcs_W"]-d["eps_loss_W"]
        change = 1000*np.diff(d["ec"])+np.diff(d["cell_rc_J"])
        residual = change-dt[1:]*incoming[1:]
        self.gate("EPS_balance_W", residual/dt[1:], 1.e-5, True)
        # v12's independent thermal + electrical + rotating stores check.
        detail = internal(d, v, cfg, self.tags, wall, heat[1:])
        self.max_internal = max(self.max_internal, float(detail["max_error_W"]))
        self.add("EPS_residual_J", residual)
        self.add("wall_core_store_J", np.diff(np.c_[wall, d["T_core_K"]], axis=0) @
                 np.r_[cfg["face_capacity_J_K"], cfg["core_capacity_J_K"]])
        self.add("chemical_store_J", 1000*np.diff(d["ec"]))
        self.add("polar_store_J", np.diff(d["cell_rc_J"]))
        self.add("rotor_store_J", .5*np.diff(dot(v("h*_Nms"), v("h*_Nms"))) *
                 cfg["rpm_at_capacity"]*np.pi/(30*self.cap))
        for k in ("motor_inductive_J", "eddy_stored_J", "body_flex_energy_J"):
            self.add("delta_"+k, np.diff(d[k]))
        for k in ("solar", "eps_base", "adcs", "eps_loss", "wheel_power", "mtq", "aero_heat",
                  "solar_abs", "earth_abs", "radiated", "eddy_input",
                  "rod_heat", "eddy_heat", "body_flex_heat", "motor_copper", "motor_brake", "motor_dump"):
            self.add(k+"_J", d[k+"_W"][1:]*dt[1:])
        self.add("plasma_heat_J", .5*(norm(v("ion_*_N"))*norm(v("v*e_mps")))[1:]*dt[1:])

    def append(self, fresh):
        count = len(fresh["ut_s"])
        require(count > 0 and (self.rows or count > 1), "Too few samples")
        if not self.rows:
            self.first_ut = float(fresh["ut_s"][0])
            self.max_internal = 0.
        self.offset = max(0, self.rows-1)
        d = fresh if not self.rows else {k: np.r_[self.previous[k], a] for k, a in fresh.items()}
        def v(pattern):
            return np.column_stack([d[pattern.replace("*", k)] for k in "xyz"])
        dt = d["physics_dt_s"]
        self.gate("mass_kg", d["mass_kg"]-3.2, 1.e-5)
        self.gate("physics_dt_s", dt-.02, 1.e-6)
        self.gate("continuous_UT_s", np.diff(d["ut_s"])-.02, 3.e-6, True)
        self.gate("reported_dt_s", np.diff(d["ut_s"])-d["step_s"][1:], 1.e-6, True)
        self.gate("elapsed_s", d["ut_s"]-self.first_ut-d["t_s"], 1.e-6)
        for key, expected in (("applied", 1), ("field_ok", 1), ("iri_ok", 1), ("af_valid", 1),
                              ("hold", 1), ("bus_power", 1), ("sensor_feedback", 1), ("pilot_frame", -1),
                              ("pilot_mode", 0), ("ref_source", 0), ("ref_age_s", -1), ("motor_rl", 1)):
            require(np.all(d[key] == expected), f"Unexpected {key} near row {self.offset}")
        require(np.all((d["h_rss_m"] > 140001.) & (d["rho_kgm3"] > 0.) & (d["drag_N"] > 0.)),
                "Left coupled VLEO domain")
        B = np.stack([v("b"+k+"_i_*") for k in "xyz"], axis=2)
        self.gate("rho_multiplier", d["rho_kgm3"]/d["rho_base_kgm3"]-d["rho_multiplier"], 1.e-10)
        if not self.cfg["density_log_sigma"]:
            self.gate("density_wave", d["rho_multiplier"]-self.cfg["density_multiplier"]*d["wave_rho_factor"], 1.e-11)
        self.gate("dynamic_pressure_Pa", .5*d["rho_kgm3"]*d["rel_speed_mps"]**2-d["q_Pa"], 1.e-12)
        self.gate("flow_speed_mps", norm(v("vs_*_mps"))-d["rel_speed_mps"], 1.e-9)
        # Actual collision velocity uses the ITRF rate and full 3-D wind.
        lat, lon = np.deg2rad(d["lat_geod_deg"]), np.deg2rad(d["lon_deg"])
        east = np.column_stack((-np.sin(lon), np.cos(lon), np.zeros_like(lon)))
        up = np.column_stack((np.cos(lat)*np.cos(lon), np.cos(lat)*np.sin(lon), np.sin(lat)))
        wind = d["wind_n_mps"][:, None]*np.cross(up, east)+d["wind_e_mps"][:, None]*east+d["wind_up_mps"][:, None]*up
        ie = np.column_stack([d[f"ie_{i}{j}"] for i in range(3) for j in range(3)]).reshape(-1, 3, 3)
        earth = v("earth_w*_radps")
        surface = v("v*i_mps")-np.cross(earth, v("*i_m"))
        self.gate("surface_motion_mps", norm(np.einsum("nij,nj->ni", ie, surface)-v("v*e_mps")), 1.e-7)
        rel = surface-np.einsum("nji,nj->ni", ie, wind)
        self.gate("wind_motion_mps", norm(np.einsum("nji,nj->ni", B, rel)-v("vs_*_mps")), 1.e-7)
        self.gate("air_spin_radps", norm(v("w*_b_radps")-np.einsum("nji,nj->ni", B, earth)-v("af_w*_radps")), 1.e-9)
        force, torque = [sum(v("af_"+k+suffix) for k in FACES) for suffix in ("_f*_N", "_t*_Nm")]
        flux = np.column_stack([d["gas_"+k+"_Wm2"] for k in FACES])
        self.gate("neutral_sum_N", norm(force-v("fa_*_N")), 3.e-16)
        self.gate("neutral_sum_Nm", norm(torque-v("aero_*_Nm")), 2.e-17)
        self.gate("opposing_drag_N", dot(force, v("vs_*_mps"))/d["rel_speed_mps"]+d["drag_N"], 1.e-15)
        other = v("photon_*_N")+v("ion_*_N")+v("lorentz_*_N")
        fi = np.einsum("nij,nj->ni", B, force+other)
        air = np.einsum("nij,nj->ni", B, force)
        self.gate("inertial_force_N", norm(fi-v("f*_i_N")), 1.e-14)
        self.add("gas_relative_removal_J", (-dot(force, v("vs_*_mps"))-
                 dot(torque, v("af_w*_radps")))[1:]*dt[1:])
        self.orbit(d, v, fi, air)
        self.rotation(d, v, B, torque)
        self.energy(d, v, flux)
        for k in ("nadir_deg", "rate_error_radps", "h_rss_m", "inc_deg", "wheel_peak_ratio", "T_core_K",
                  "ec", "cell_V", "cell_A", "drag_N", "control_err_rad", "star_age_s"):
            self.ranges.setdefault(k, []).append(fresh[k].copy())
        for k, condition in dict(star_samples=fresh["star_sample"] == 1,
                valid_star_samples=(fresh["star_sample"] == 1) & (fresh["star_valid"] == 1),
                tam_samples=fresh["tam_sample"] == 1, actuator_limited=fresh["limits"] != 0,
                tam_unmasked=(fresh["tam_sample"] == 1) & (fresh["tam_mask"] == 0),
                fresh_magnetic_feedback=fresh["tam_fresh"] == 1,
                eclipse=fresh["sun_fraction"] == 0, prior_only=fresh["ref_source"] == 0,
                shunt=(fresh["eps_mask"].astype(int) & 4) != 0).items():
            self.counters[k] = self.counters.get(k, 0)+int(np.count_nonzero(condition))
        self.previous = {k: float(a[-1]) for k, a in fresh.items()}
        self.rows += count

    def finish(self):
        t, s = self.tags, self.sums
        require(self.rows == int(t["rows"]), "Wrong row count")
        span = self.previous["ut_s"]-self.first_ut
        require(abs(span-float(t["span_s"])) < 1.e-6, "Wrong span")
        angle = s["sweep_deg"]["final"]
        require(abs(angle-float(t["angle_deg"])) < 1.e-6 and
                angle >= 360.-1.e-8 and angle-self.last_angle < 360.+1.e-8, "Not exactly one revolution")
        require(s["non_gravity_J_kg"]["final"] < 0 and s["neutral_J_kg"]["final"] < 0, "Invalid work sign")
        require(self.counters["star_samples"] and self.counters["tam_samples"], "No sensor acquisition")
        ratios = {}
        for name, residual, signal, use_end in (
            ("orbital_work", "residual_J_kg", "neutral_J_kg", True),
            ("orbital_h", "residual_h_m2_s", "neutral_h_m2_s", False),
            ("body_h", "body_residual_Nms", "aero_Nms", False)):
            denominator = abs(s[signal]["final"]) if use_end else s[signal]["peak"]
            require(denominator > 0, f"No {signal} signal")
            ratios[name] = s[residual]["peak"]/denominator
            require(ratios[name] < TOL[name], f"{name} ratio {ratios[name]} >= {TOL[name]}")
        stats = {}
        for k, pieces in self.ranges.items():
            x = np.concatenate(pieces)
            stats[k] = dict(min=float(x.min()), max=float(x.max()), mean=float(x.mean()),
                            p95=float(np.percentile(x, 95)), rms=float(np.sqrt(np.mean(x*x))))
        return dict(passed=True, rows=self.rows, intervals=self.rows-1, span_s=span, angle_deg=angle,
                    thresholds=TOL, ratios=ratios, checks=self.checks, cumulative=s, statistics=stats,
                    internal_peak_W=self.max_internal, counts=self.counters,
                    control=dict(pilot=False, sensor_feedback=True, gps=t["gps"]=="True", ref_source=0,
                                 orbit="injection prior + central/J2 prediction", online_pvt_updates=0),
                    scope="one recorded controlled revolution, not free drift or navigation accuracy")


def audit(key):
    m = re.fullmatch(KEY, key)
    require(m, "Expected --key KSP-RO.VLEO_Principia_YYYYMMDD_hhmmss_fff")
    path = ROOT/"KSP-RO"/"OrbitData"/(m[1]+".csv")
    txt, ini = path.with_suffix(".txt"), path.with_suffix(".ini")
    tags = dict(s.split("=", 1) for s in txt.read_text(encoding="utf-8-sig").splitlines() if "=" in s)
    require(re.search(r"\bVLEOOrbitLab 13\b", tags["source"]), "Expected v13 record")
    for k, value in dict(bus="VLEO2U", ro="True", stop_reason="lap", stop_at_lap="True", pilot="False",
                         sensor_feedback="True", reference="False", drift="False", pulse="False", gps="True",
                         aero="2", panel_rotation="True", gas_energy="True", fault_injection="False").items():
        require(tags.get(k) == value, f"Unexpected {k} in metadata")
    require(float(tags["demo_km"]) == 225 and float(tags["inc"]) == 51.6, "Wrong nominal orbit")
    cfg = config(ini)
    require(cfg["thermal"] == cfg["motor_electrical"] == 1, "Missing actual thermal or motor dynamics")
    from physics_spec import header
    names, sha = header(), hashlib.sha256()
    record = Audit(tags, cfg, Reference(float(tags["epoch_ut_s"])))
    with path.open("rb") as f:
        for block in blocks(f, sha, names):
            record.append(block)
    report = record.finish()
    report.update(run=key, columns=len(names), batch=float(tags["batch"]), surface=tags["surface"]=="True",
                  hashes=dict(csv=sha.hexdigest(), settings=digest(ini), metadata=digest(txt),
                              gravity=digest(REF), verifier=digest(Path(__file__)),
                              load_checks=digest(Path(__file__).with_name("verify_loads.py"))))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", required=True)
    result = audit(parser.parse_args().key)
    dest = ROOT/"记录"/("2U_整轨核验_v13_"+result["run"]+".json")
    dest.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)+"\n", encoding="utf-8")
    print(dest, result["rows"], result["ratios"])
