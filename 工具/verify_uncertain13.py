"""Independent synthetic tests. No flight records, game process or baseline writes."""
import argparse
import ctypes as ct
from functools import partial
import hashlib
import itertools
import json
import math
import tempfile
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

import uncertain13 as model

FIXTURE = """# A synthetic 3.2 kg mass distribution, no captured engineering data
center_mass_B_m=0.0003,-0.0001,0.001
principal_kg_m2=0.00535,0.01270,0.01370
principal_to_B_urad=800,-500,120
body_flex=1
body_flex_axis_B=0.8,0.2,-0.1
body_flex_J_kg_m2=0.000015
thermosphere_waves=1
wave_log_sigma=0.026
wave_horizontal_rms_mps=10.0
wave_vertical_rms_mps=3.5
vertical_wind_bias_mps=0
density_multiplier=0.99
sigma_n=0.94,0.96,0.97,0.94,0.96,0.97
sigma_t=0.97,0.98,0.94,0.97,0.98,0.94
heat_accommodation=0.82
aero_surface_response=1
gsi_K300_per_Pa=1500000
gsi_binding_K=860
gsi_clean_delta=0.12,0.17,0.08
unrelated_setting = 52.000, 0.00000
"""
TEST_PROFILE = """density_log_width=0.18
wave_fraction=0.25
vertical_bias_mps=2
momentum_logit_width=0.45
heat_logit_width=0.35
adsorption_log_width=0.40
binding_fraction=0.10
clean_fraction=0.20
momentum_mix=0.50,0.35,0.15
heat_shared=0.75
clean_shared=0.50
com_mm=1.0,0.75,0.75
spread_common_fraction=0.010
spread_axis_fraction=0.008,0.008,0.008
axis_urad=1500,1500,1500
fixed_atmosphere=1,0.5,0.5
fixed_surface=-0.5,0.4,-0.5,-0.5,0.5
fixed_face=-0.5,0,0.5,0.5,0,-0.5
fixed_material=0.5,1,-0.5
fixed_com=0.5,-1,0.5
fixed_spread=0.5,0.5,-0.5,1
fixed_axis=0.5,-0.5,1
"""
SIGNS = np.array(list(itertools.product((-1., 1.), repeat=3)))


def parse(text):
    data = {}
    for line in text.lstrip("\ufeff").splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        key, value = line.split("=")
        row = list(map(float, value.split(",")))
        data[key.strip()] = row if len(row) > 1 else row[0]
    return data


def tensor(cfg):
    q = Rotation.from_rotvec(np.asarray(cfg["principal_to_B_urad"])*1.e-6).as_matrix()
    return q @ np.diag(cfg["principal_kg_m2"]) @ q.T


def mass_check(cfg, meta):
    # Construct eight point masses and compute all nine entries from first principles.
    cm = np.asarray(cfg["center_mass_B_m"])
    rot = Rotation.from_rotvec(np.asarray(cfg["principal_to_B_urad"])*1.e-6)
    points = cm + rot.apply(SIGNS * meta["mass_check"]["principal_rms_m"])
    margin = np.array([.1, .05, .05]) - np.max(abs(points), axis=0)
    assert min(margin) > 0 and np.max(abs(points.mean(axis=0)-cm)) < 1.e-16
    assert np.max(abs(meta["mass_check"]["witness_margin_B_m"]-margin)) < 1.e-16
    j = sum(.4*(np.dot(x, x)*np.eye(3)-np.outer(x, x)) for x in points-cm)
    assert np.linalg.eigvalsh(j).min() > 0
    return float(np.max(abs(j-tensor(cfg))))


def rejects(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("invalid input was accepted")


def native(path, base, sample):
    # Isolate one parameter group at a time on a synthetic flow and wall.
    lib = ct.CDLL(str(Path(path).resolve()))
    ptr = np.ctypeslib.ndpointer(np.float64, ndim=1, flags="C_CONTIGUOUS")
    lib.vleo_panels12.argtypes = [ptr]*8 + [ct.c_int] + [ptr]*4
    lib.vleo_wave12.argtypes = [ct.c_int] + [ct.c_double]*4 + [ptr]*3
    def loads(cfg, coverage=True):
        partial = np.array([.0002, .4098, .55, .039, .0006, .0001, .0003])
        molar = np.array([4., 15.9994, 28.0134, 31.9988, 39.948, 1., 14.0067])
        rho = 1.1e-9 * cfg["density_multiplier"]
        air = np.r_[rho, 805., partial, rho*6.02214076e26*np.sum(partial/molar)]
        params = np.array([3 if coverage else 1, .199, .093, .093, .008, .029, .003, 0., 0.,
                           cfg["gsi_K300_per_Pa"], cfg["gsi_binding_K"], *cfg["gsi_clean_delta"],
                           cfg["heat_accommodation"], 1., 1.])
        out, flux, diag = np.zeros(51), np.zeros(6), np.zeros(13)
        rc = lib.vleo_panels12(np.array([.2, .1, .1]), np.array(cfg["center_mass_B_m"]),
            np.array([7590., -600., 834.]), air, np.array([295., 289., 294., 297., 290., 291.]),
            np.array(cfg["sigma_n"]), np.array(cfg["sigma_t"]), np.zeros(3), 0, params, out, flux, diag)
        assert rc == 0
        return out[:3], out[3:6], flux @ np.array([.01, .02, .02]*2)
    def waves(cfg):
        w = np.zeros(5)
        p = np.array([cfg["wave_log_sigma"], cfg["wave_horizontal_rms_mps"],
                      cfg["wave_vertical_rms_mps"], 1.1, 350., 1250., 170., 290.])
        rc = lib.vleo_wave12(345, 2314872170., 5., -30., 200000., np.full(7, 33.), p, w)
        assert rc == 0
        return w
    f, t, q = loads(base)
    cm = sample["center_mass_B_m"]
    f1, t1, q1 = loads(dict(base, center_mass_B_m=cm))
    arm_error = np.linalg.norm(t1-t+np.cross(np.subtract(cm, base["center_mass_B_m"]), f))
    assert np.array_equal(f, f1) and q1 == q and arm_error < 1.e-16
    f0, t0, q0 = loads(base, False)
    density = sample["density_multiplier"]
    f2, t2, q2 = loads(dict(base, density_multiplier=density), False)
    ratio = density/base["density_multiplier"]
    assert abs(ratio-1.) > .01
    assert np.linalg.norm(f2-ratio*f0) < 1.e-16 and np.linalg.norm(t2-ratio*t0) < 1.e-16
    assert abs(q2-ratio*q0) < 1.e-12
    # With O adsorption active, density also changes the coverage and coefficients.
    fc, tc, qc = loads(dict(base, density_multiplier=density))
    assert np.linalg.norm(fc-ratio*f) > 1.e-12 and np.linalg.norm(tc-ratio*t) > 1.e-14
    assert abs(qc-ratio*q) > 1.e-10
    subset = {k: val for k, val in sample.items() if k.startswith(("sigma_", "heat_", "gsi_"))}
    f3, t3, q3 = loads(dict(base, **subset))
    difference = [np.linalg.norm(f3-f), np.linalg.norm(t3-t), abs(q3-q)]
    assert min(difference) > 1.e-14
    scale = sample["wave_horizontal_rms_mps"]/base["wave_horizontal_rms_mps"]
    a, b = waves(base), waves(sample)
    assert np.max(abs(b[1:4]-scale*a[1:4])) < 1.e-12 and a[4] == b[4] and a[0] != b[0]
    accel = np.linalg.norm(np.linalg.solve(tensor(sample), t) - np.linalg.solve(tensor(base), t))
    assert accel > 1.e-12
    return dict(dll_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                com_law_error_Nm=float(arm_error), density_force_ratio=float(np.linalg.norm(f2)/np.linalg.norm(f0)),
                density_force_ratio_with_surface=float(np.linalg.norm(fc)/np.linalg.norm(f)),
                surface_force_change_N=float(difference[0]), surface_torque_change_Nm=float(difference[1]),
                surface_heat_change_W=float(difference[2]), inertia_accel_change_radps2=float(accel),
                wind_scale=scale)


def run(work, dll):
    profile = work/"synthetic_uncertainty.ini"
    profile.write_text(TEST_PROFILE, encoding="utf-8")
    realize = partial(model.realize, profile=profile)
    write_effective = partial(model.write_effective, profile=profile)
    base = work/"synthetic.ini"
    data = ("\ufeff"+FIXTURE.replace("\n", "\r\n")).encode()
    base.write_bytes(data)
    for mode, strength in [("nominal", 1.), ("sample", 0.), ("fixed", 0.)]:
        text, meta = realize(base, mode, strength=strength)
        assert text.encode() == data and not meta["changes"] and meta["strength"] == 0
    target = work/"new"/"physics.ini"
    first = write_effective(base, target, "sample", 731, .7)
    again, replay = realize(base, "sample", 731, .7)
    assert again.encode() == target.read_bytes() and replay == first
    assert json.loads(target.with_suffix(".uncertainty.json").read_bytes()) == first
    assert first["effective_sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert first["base_sha256"] == hashlib.sha256(data).hexdigest()
    assert first["profile_sha256"] == hashlib.sha256(profile.read_bytes()).hexdigest()
    sha = hashlib.sha256(b"VLEO-uncertainty-13.1/731/atmosphere.density").digest()
    expected = (2*(int.from_bytes(sha, "big") >> 204)+1)/2**52-1
    assert first["draws"]["atmosphere.density"] == expected
    assert "unrelated_setting = 52.000, 0.00000\r\n" in again
    assert all(first["draws"] == realize(base, "sample", 731, f)[1]["draws"] for f in (.1, 1.))
    fixed, fm = realize(base, "fixed", 17)
    assert fixed == realize(base, "fixed", 51)[0] and fixed != again
    nominal, scenario = parse(FIXTURE), parse(fixed)
    assert all(set(nominal) == set(parse(s)) for s in (fixed, again))
    actual = {k for k, x in nominal.items() if scenario[k] != x}
    assert actual == set(fm["changes"])
    for key in actual:
        row = fm["changes"][key]
        assert nominal[key] == row["before"] and scenario[key] == row["after"] and row["unit"]
    assert abs(math.log(scenario["density_multiplier"]/.99)-.18) < 1.e-14
    assert np.max(abs(np.subtract(scenario["center_mass_B_m"], [.0008, -.00085, .001375]))) < 1.e-16
    logit = lambda x: math.log(x/(1-x))
    delta = logit(scenario["sigma_n"][0])-logit(nominal["sigma_n"][0])
    assert abs(delta-.45*(-.5*.5-.35*.5+.15*.4)) < 1.e-14
    seeds, observed, worst = 512, [], 0.
    for seed in range(1, seeds+1):
        s, m = realize(base, "sample", seed)
        config = parse(s)
        worst = max(worst, mass_check(config, m))
        observed.append(list(m["draws"].values()))
        assert abs(math.log(config["density_multiplier"]/.99)) <= .18
        assert min(config["sigma_n"]+config["sigma_t"]) >= 0
        assert max(config["sigma_n"]+config["sigma_t"]) <= 1
        assert np.isclose(config["wave_horizontal_rms_mps"]/10, config["wave_vertical_rms_mps"]/3.5)
    assert len(np.unique(observed, axis=0)) == seeds and np.max(np.abs(observed)) < 1 and worst < 1.e-16
    bad = work/"bad.ini"
    for wrong in (FIXTURE.replace(".00535", ".04"), FIXTURE.replace("0.0003", "0.101"),
                  FIXTURE.replace("0.99", "NaN"), FIXTURE.replace("0.000015", "0.05"),
                  FIXTURE.replace("0.0003", "0.09"), FIXTURE+"sigma_n=0.9"):
        bad.write_text(wrong, encoding="utf-8")
        rejects(lambda: realize(bad, "fixed"))
    for kwargs in ({"seed": 0}, {"strength": float("nan")}, {"strength": 2}, {"mode": "err"}):
        rejects(lambda: realize(base, **kwargs))
    rejects(lambda: write_effective(base, base, "sample"))
    rejects(lambda: write_effective(base, profile, "sample"))
    assert base.read_bytes() == data
    off = FIXTURE.replace("thermosphere_waves=1", "thermosphere_waves=0").replace(
        "aero_surface_response=1", "aero_surface_response=0")
    bad.write_text(off, encoding="utf-8")
    assert not any(k.startswith(("gsi_", "wave_")) for k in realize(bad, "fixed")[1]["changes"])
    for wrong in (TEST_PROFILE.replace("0.50,0.35", "0.60,0.35"),
                  TEST_PROFILE.replace("fixed_axis=0.5", "fixed_axis=1.1"),
                  TEST_PROFILE.replace("spread_common_fraction=0.010", "spread_common_fraction=1")):
        bad.write_text(wrong, encoding="utf-8")
        rejects(lambda: realize(base, "fixed", profile=bad))
    isolated = "\n".join(k.partition("=")[0]+"="+",".join(["0"]*(k.count(",")+1))
                         if k.startswith("fixed_") else k for k in TEST_PROFILE.splitlines())
    bad.write_text(isolated, encoding="utf-8")
    assert realize(base, "fixed", profile=bad)[0].encode() == data
    bad.write_text(isolated.replace("fixed_com=0,0,0", "fixed_com=0,1,0"), encoding="utf-8")
    assert set(realize(base, "fixed", profile=bad)[1]["changes"]) == {"center_mass_B_m"}
    report = dict(scope="synthetic input only", seeds=seeds, draws=len(observed[0]),
                  max_tensor_error_kg_m2=worst, nominal_byte_match=True, independent_replay=True)
    if dll:
        report["native"] = native(dll, nominal, scenario)
    return report


if __name__ == "__main__":
    flags = argparse.ArgumentParser()
    flags.add_argument("--aero-dll", type=Path, help="Optional isolated V12Aero test DLL")
    args = flags.parse_args()
    with tempfile.TemporaryDirectory(dir=model.ROOT/"下载", prefix="uncertain13_") as temp:
        print(json.dumps(run(Path(temp), args.aero_dll), indent=2, allow_nan=False))
