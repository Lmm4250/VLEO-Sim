"""V12 component replay. Uses the native polygon clipper only, no load or wave calls."""
import ctypes as c
from pathlib import Path

import numpy as np
from scipy.special import ndtr

HERE = Path(__file__).resolve().parent
P = np.ctypeslib.ndpointer(np.float64, ndim=1, flags="C_CONTIGUOUS")
MASS00 = np.array([4, 16, 28, 32, 40, 1, 14]) * 1.66053906660e-27
MASS21 = np.array([4, 15.9994, 28.0134, 31.9988, 39.948, 1, 14.0067]) / 6.02214076e26
L = np.array([.2, .1, .1])
AREA = np.array([.01, .02, .02]*2)
K = 1.380649e-23
DETAILS = ("aero_detail_mask geom_unmasked_m2 geom_shadow_m2 geom_facets rail_drag_N lens_drag_N "
           "gsi_sigma_n gsi_sigma_t gsi_alpha gsi_coverage rail_heat_W lens_heat_W geom_wetted_m2").split()


def options(cfg, msis21):
    return np.array([int(cfg["aero_geometry"]) + 2*int(cfg["aero_surface_response"]),
                     *cfg["aero_bus_m"], cfg["aero_rail_width_m"], cfg["aero_lens_radius_m"],
                     cfg["aero_lens_height_m"], *cfg["aero_lens_xy_m"], cfg["gsi_K300_per_Pa"],
                     cfg["gsi_binding_K"], *cfg["gsi_clean_delta"], cfg["heat_accommodation"],
                     cfg["gas_energy_flux"], int(msis21)], dtype=float)


def wave_options(cfg):
    return np.array([cfg["wave_log_sigma"], cfg["wave_horizontal_rms_mps"],
                     cfg["wave_vertical_rms_mps"], cfg["wave_weather_gain"],
                     *cfg["wave_wavelength_km"], *cfg["wave_phase_speed_mps"]], dtype=float)


def dot(x, y):
    return np.sum(x*y, axis=-1)


def reference_wave(seed, ut, lat, lon, height, ap, cfg):
    """Vectorized counterpart for checking the phase, frame and amplitude convention."""
    q = wave_options(cfg)
    def uniform(i):
        x = (int(seed) + 0x9e3779b9*(i+1)) & 0xffffffff
        x = ((x ^ (x >> 16))*0x7feb352d) & 0xffffffff
        x = ((x ^ (x >> 15))*0x846ca68b) & 0xffffffff
        return ((x ^ (x >> 16))+.5)/2**32
    i = np.arange(12)
    z = 1 - (2*i+1)/12
    a = 2*np.pi*((np.sqrt(5)-1)/2*i + uniform(0))
    d = np.stack((np.cos(a)*np.sqrt(1-z*z), np.sin(a)*np.sqrt(1-z*z), z))
    p, l = np.radians(lat), np.radians(lon)
    up = np.column_stack((np.cos(l)*np.cos(p), np.sin(l)*np.cos(p), np.sin(p)))
    east = np.column_stack((-np.sin(l), np.cos(l), np.zeros_like(l)))
    north = np.cross(up, east)
    s = (5*i % 12+.5)/12
    length = q[4]*1.e3*(q[5]/q[4])**s
    speed = q[6]*(1-s)+q[7]*s
    cycles = (6596000*(up@d)-np.outer(ut-2314872000., speed))/length
    cycles -= np.outer(height-225000., 1/(105000+145000*s))
    cycles += [uniform(j+1) for j in range(12)]
    phase = 2*np.pi*(cycles-np.rint(cycles))
    b = np.minimum(1., np.remainder(ut, 10800.)/1800.)
    f = b*b*(3-2*b)
    level = ((1-f)*(ap[:, 2:5]@[4, 2, 1])+f*(ap[:, 1:4]@[4, 2, 1]))/7
    activity = level/(40+level)
    scale = (1+q[3]*activity)/np.sqrt(6)
    density = np.exp(q[0]*scale*np.cos(phase).sum(1))/np.i0(q[0]*scale)**12
    def wind(target):
        return dot(np.sin(phase), target@d)*np.sqrt(3)*scale*q[1]
    return np.column_stack((density, wind(north), wind(east), q[2]*scale*np.sin(phase).sum(1), activity))


class Replay:
    def __init__(self, cfg, msis21, library=None):
        self.lib = library or c.CDLL(str(HERE.parent/"KSP-RO/VLEOVleo_x64.dll"))
        self.lib.vleo_facets12.argtypes = [P]*5
        self.opt = options(cfg, msis21)
        self.mass = MASS21 if msis21 else MASS00
        self.diagnostics = []

    def __call__(self, cm, flow, spin, partial, temp, wall, cfg):
        # Raw ABI includes clipped centroid and two independent vectors of the
        # second-moment rule. The following momentum and heat integrals are Python.
        n = len(flow)
        mesh = np.zeros((n, 48*27))
        rho = partial.sum(1)
        air = np.c_[rho, temp, partial/rho[:, None], (partial/self.mass).sum(1)]
        for i in range(n):
            count = self.lib.vleo_facets12(L, np.ascontiguousarray(flow[i]), air[i], self.opt, mesh[i])
            if not 0 < count <= 48:
                raise ValueError(("Geometry replay", count))
        mesh = mesh.reshape(n, 48, 27)[:, :count]
        flat = mesh[0]
        group, material = flat[:, :2].T.astype(int)
        host = np.eye(6)[group]
        normal = mesh[:, :, 2:5]
        arm = mesh[:, :, 6:9] - cm
        t = wall[:, group]
        coverage = np.zeros_like(t)
        delta = np.zeros_like(t)
        if cfg["aero_surface_response"]:
            oxygen = partial[:, 1]/self.mass[1]*K*temp
            scale = np.exp(np.clip(cfg["gsi_binding_K"]*(1/t-1/300), -60, 60))
            y = cfg["gsi_K300_per_Pa"]*oxygen[:, None]*scale
            coverage = y/(1+y)
            delta = np.array(cfg["gsi_clean_delta"])[material]*(1-coverage)
        sn = np.maximum(0, np.array(cfg["sigma_n"])[group]-delta)
        st = np.maximum(0, np.array(cfg["sigma_t"])[group]-delta)
        alpha = np.maximum(0, cfg["heat_accommodation"]-delta)
        density = partial[:, None, :]
        var = K*temp[:, None, None]/self.mass
        thermal = np.sqrt(var)
        exit_speed = np.sqrt(np.pi*K*t[..., None]/(2*self.mass))
        internal = K*((temp[:, None, None]-t[..., None])*[0, 0, 1, 1, 0, 0, 0]-2*t[..., None])/self.mass
        area = mesh[:, :, 5]
        def per_face(velocity):
            un = dot(velocity, normal)[..., None]
            tangent = velocity - normal*un
            z = un/thermal
            # Truncated-normal recursion M_k = u M_{k-1} + (k-1) s² M_{k-2}.
            m0 = ndtr(z)
            m1 = un*m0 + thermal*np.exp(-.5*z*z)/np.sqrt(2*np.pi)
            m2 = un*m1 + var*m0
            m3 = un*m2 + 2*var*m1
            incoming = density*m1
            normal_load = (2-sn)*dot(density, m2) + sn*dot(incoming, exit_speed)
            shear = st*incoming.sum(-1)
            force = -area[..., None]*(normal_load[..., None]*normal + shear[..., None]*tangent)
            if cfg["gas_energy_flux"]:
                energy = .5*dot(density, m3)+dot(incoming, internal+var+.5*dot(tangent, tangent)[..., None])
            else:
                energy = .5*rho[:, None]*dot(velocity, velocity)*np.maximum(0., un[..., 0])
            return force, area*alpha*energy, area*incoming.sum(-1)
        f0, q0, mass0 = per_face(flow[:, None])
        rate = np.divide(mass0, area, out=np.zeros_like(t), where=area>0)
        # Directional clipping gives integrals of the deviation from each
        # face's incident mean speed, about the geometric center.
        dv = mesh[:, :, 17:20]
        dn = normal*dot(dv, normal)[..., None]
        transverse = dv-dn
        force = -rate[..., None]*((2-sn)[..., None]*dn + st[..., None]*transverse)
        moment = -rate[..., None]*((2-sn)[..., None]*mesh[:, :, 23:26]
                                   + st[..., None]*(mesh[:, :, 20:23]-mesh[:, :, 23:26]))
        moment -= np.cross(cm, force)
        heat = .5*alpha*rate*mesh[:, :, 26] if cfg["gas_energy_flux"] else np.zeros_like(t)
        q0 += heat
        baseline = (np.cross(arm, f0)+moment).sum(1)
        weights = np.zeros_like(t)
        for a, b in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            r = arm+a*mesh[:, :, 9:12]+b*mesh[:, :, 12:15]
            velocity = flow[:, None] + np.cross(spin[:, None], r) if cfg["rotating_panels"] else flow[:, None]
            df, joule, mass = per_face(velocity)
            force += .25*df
            moment += .25*np.cross(r, df)
            heat += .25*joule
            weights += .25*mass
        drag = -dot(force, flow[:, None])/np.linalg.norm(flow, axis=1)[:, None]
        rails, lens = material == 1, material == 2
        def avg(a):
            return dot(weights, a)/weights.sum(1)
        self.diagnostics.append(np.column_stack((
            np.full(n, self.opt[0]), mesh[:, :, 15].sum(1), (mesh[:, :, 15]-mesh[:, :, 16]).sum(1),
            np.full(n, count), drag[:, rails].sum(1), drag[:, lens].sum(1), avg(sn), avg(st), avg(alpha),
            avg(coverage), heat[:, rails].sum(1), heat[:, lens].sum(1), area.sum(1))))
        return host.T@force, host.T@moment, baseline, (heat@host)/AREA, (q0@host)/AREA

    def verify(self, d):
        ref = np.concatenate(self.diagnostics)
        metrics = {}
        for k, key in enumerate(DETAILS):
            error = float(np.max(abs(d[key][1:]-ref[:, k])))
            if not error < 1.e-9:
                raise ValueError((key, error))
            metrics[key] = error
        error = float(np.max(abs(ref[:, 1]-ref[:, 2]-d["area_drag_m2"][1:])))
        if not error < 1.e-11:
            raise ValueError(("shadow area", error))
        metrics["shadow_area_m2"] = error
        return metrics
