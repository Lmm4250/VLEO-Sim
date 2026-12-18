"""Resolve one nominal, seeded or fixed 2U physics configuration before startup.

Pure Python. No simulation, mutable PRNG, clock, environment or working-directory
dependency in realize(). The effective file contains only existing physics keys.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "配置/physics.ini"
PROFILE = ROOT / "配置/uncertainty.ini"
SCHEMA = "VLEO-uncertainty-13.1"
GROUPS = {
    "atmosphere": "density waves vertical",
    "surface": "common split heat adsorption binding",
    "face": "px py pz mx my mz",
    "material": "bus rail lens",
    "com": "x y z",
    "spread": "common x y z",
    "axis": "x y z",
}
WIDTHS = ("density_log_width wave_fraction vertical_bias_mps momentum_logit_width "
          "heat_logit_width adsorption_log_width binding_fraction clean_fraction "
          "spread_common_fraction").split()
# Unit, arity and inclusive bounds from the C# readers.
FIELDS = {
    "density_multiplier": ("1", 1, .01, 20.),
    "wave_log_sigma": ("1", 1, 0., .15),
    "wave_horizontal_rms_mps": ("m/s", 1, 0., 60.),
    "wave_vertical_rms_mps": ("m/s", 1, 0., 30.),
    "vertical_wind_bias_mps": ("m/s", 1, -500., 500.),
    "sigma_n": ("1", 6, 0., 1.),
    "sigma_t": ("1", 6, 0., 1.),
    "heat_accommodation": ("1", 1, 0., 1.),
    "gsi_K300_per_Pa": ("1/Pa", 1, 0., 1.e10),
    "gsi_binding_K": ("K", 1, 0., 1.e4),
    "gsi_clean_delta": ("1", 3, 0., 1.),
    "center_mass_B_m": ("m", 3, -.1, .1),
    "principal_kg_m2": ("kg m^2", 3, .0001, .05),
    "principal_to_B_urad": ("urad", 3, -5.e5, 5.e5),
}


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _read(data):
    values = {}
    for line in data.decode("utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key or key in values:
            raise ValueError(f"重复或空参数名 {key!r}")
        row = [float(x) for x in value.split(",")]
        if not all(map(math.isfinite, row)):
            raise ValueError(f"{key} 含非有限数")
        values[key] = row[0] if len(row) == 1 else row
    return values


def _validate(values, key, count, low, high):
    row = values.get(key, [])
    if not isinstance(row, list):
        row = [row]
    if len(row) != count or not all(math.isfinite(x) and low <= x <= high for x in row):
        raise ValueError(f"{key} 应有 {count} 项，均在 [{low},{high}] 内")


def _draw(profile, mode, seed):
    widths = {key: 1 for key in WIDTHS}
    widths.update(com_mm=3, spread_axis_fraction=3, axis_urad=3)
    weights = {"momentum_mix": 3, "heat_shared": 1, "clean_shared": 1}
    expected = set(widths) | set(weights) | {"fixed_"+key for key in GROUPS}
    if expected != set(profile):
        raise ValueError(f"不确定性配置键不匹配 {sorted(expected ^ set(profile))}")
    for key, count in widths.items():
        _validate(profile, key, count, 0, 1 if key.endswith("_fraction") else math.inf)
    for key, count in weights.items():
        _validate(profile, key, count, 0, 1)
    if abs(math.fsum(profile["momentum_mix"])-1.) > 1.e-12:
        raise ValueError("momentum_mix 三项权重之和应为 1")
    if profile["spread_common_fraction"] + max(profile["spread_axis_fraction"]) >= 1:
        raise ValueError("尺度偏差之和必须小于 1")
    draws = {}
    for group, fields in GROUPS.items():
        fixed = "fixed_" + group
        _validate(profile, fixed, len(fields.split()), -1, 1)
        for name, value in zip(fields.split(), profile[fixed]):
            label = f"{group}.{name}"
            if mode == "sample":
                # Labelled streams preserve all other draws when a group is disabled.
                digest = _hash(f"{SCHEMA}/{seed}/{label}".encode("ascii"))
                value = (int(digest[:13], 16) + .5) * 2.**-51 - 1
            draws[label] = 0. if mode == "nominal" else value
    return draws


def _second_moments(x):
    # Integral of squared principal coordinates about this realization's COM.
    j = x["principal_kg_m2"]
    second = [math.fsum(j)/2 - a for a in j]
    if min(second) <= 0:
        raise ValueError("主惯量不满足严格三角不等式")
    return second


def _physical(x):
    for key, (_, count, lo, hi) in FIELDS.items():
        _validate(x, key, count, lo, hi)
    for key in ("thermosphere_waves", "aero_surface_response"):
        if x.get(key) not in (0, 1):
            raise ValueError(f"{key} 应为 0 或 1")
    cm = x["center_mass_B_m"]
    envelope = [.1, .05, .05]
    if any(abs(a) >= b for a, b in zip(cm, envelope)):
        raise ValueError("质心超出 2U 包络")
    # Equal point masses at the eight signed corners of this central moment
    # ellipsoid's enclosing principal box realize exactly the requested J.
    arms = [math.sqrt(a/3.2) for a in _second_moments(x)]
    rx, ry, rz = [a*1.e-6 for a in x["principal_to_B_urad"]]
    angle = math.hypot(rx, ry, rz)
    S = [[0., -rz, ry], [rz, 0., -rx], [-ry, rx, 0.]]
    a = math.sin(angle)/angle if angle else 1.
    b = .5*(math.sin(.5*angle)/(.5*angle))**2 if angle else .5
    Q = [[float(i == j) + a*S[i][j] + b*sum(S[i][k]*S[k][j] for k in range(3))
          for j in range(3)] for i in range(3)]
    margin = [envelope[i] - abs(cm[i]) - sum(abs(Q[i][k])*arms[k] for k in range(3))
              for i in range(3)]
    if x.get("body_flex") == 1:
        _validate(x, "body_flex_axis_B", 3, -1, 1)
        _validate(x, "body_flex_J_kg_m2", 1, 1.e-12, 1)
        axis = x["body_flex_axis_B"]
        size = math.hypot(*axis)
        if size <= 1.e-6:
            raise ValueError("扭转模态轴过短")
        local = [sum(Q[i][k]*axis[i] for i in range(3))/size for k in range(3)]
        inv = sum(u*u/j for u, j in zip(local, x["principal_kg_m2"]))
        if 1 - x["body_flex_J_kg_m2"]*inv <= 1.e-6:
            raise ValueError("柔性模态与整星惯量不相容")
    return {"principal_rms_m": arms, "witness_margin_B_m": margin}


def _logit_shift(p, delta):
    if delta == 0 or p in (0, 1):
        return p
    # Exponents are nonpositive even with a large custom logit width.
    if delta > 0:
        return p/(p+(1-p)*math.exp(-delta))
    y = p*math.exp(delta)
    return y/(1-p+y)


def _vary(base, p, draws, strength):
    x = base.copy()
    u = {k: v*strength for k, v in draws.items()}
    x["density_multiplier"] *= math.exp(p["density_log_width"]*u["atmosphere.density"])
    if base["thermosphere_waves"]:
        for key in ("wave_log_sigma", "wave_horizontal_rms_mps", "wave_vertical_rms_mps"):
            x[key] *= 1 + p["wave_fraction"]*u["atmosphere.waves"]
    x["vertical_wind_bias_mps"] += p["vertical_bias_mps"]*u["atmosphere.vertical"]
    common = u["surface.common"]
    a, b, c = p["momentum_mix"]
    h, clean = p["heat_shared"], p["clean_shared"]
    for key, sign in (("sigma_n", 1), ("sigma_t", -1)):
        x[key] = [_logit_shift(value, p["momentum_logit_width"]*(
            a*common + b*u["face."+face] + c*sign*u["surface.split"]))
            for value, face in zip(base[key], GROUPS["face"].split())]
    x["heat_accommodation"] = _logit_shift(base["heat_accommodation"],
        p["heat_logit_width"]*(h*common+(1-h)*u["surface.heat"]))
    if base["aero_surface_response"]:
        x["gsi_K300_per_Pa"] *= math.exp(p["adsorption_log_width"]*u["surface.adsorption"])
        x["gsi_binding_K"] *= 1 + p["binding_fraction"]*u["surface.binding"]
        x["gsi_clean_delta"] = [v*(1+p["clean_fraction"]*((1-clean)*u["material."+key]-clean*common))
                                for v, key in zip(base["gsi_clean_delta"], GROUPS["material"].split())]
    for key, width, group, scale in (("center_mass_B_m", "com_mm", "com", .001),
                                     ("principal_to_B_urad", "axis_urad", "axis", 1.)):
        x[key] = [value + scale*w*u[group+"."+axis] for axis, w, value in zip("xyz", p[width], base[key])]
    factors = [1 + p["spread_common_fraction"]*u["spread.common"] + width*u["spread."+axis]
               for axis, width in zip("xyz", p["spread_axis_fraction"])]
    if any(f != 1 for f in factors):
        s = [v*f*f for v, f in zip(_second_moments(base), factors)]
        x["principal_kg_m2"] = [s[1]+s[2], s[0]+s[2], s[0]+s[1]]
    return x


def _render(data, changes):
    if not changes:
        return data.decode("utf-8")
    lines = data.decode("utf-8").splitlines(keepends=True)
    for i, line in enumerate(lines):
        prefix, sep, rest = line.partition("=")
        key = prefix.lstrip("\ufeff").strip()
        if sep and key in changes:
            value = changes[key]["after"]
            row = value if isinstance(value, list) else [value]
            lines[i] = prefix + "=" + ",".join(map(repr, row)) + rest[len(rest.rstrip()):]
    return "".join(lines)


def realize(base=BASE, mode="nominal", seed=20240509, strength=None, profile=PROFILE):
    """Return (UTF-8 configuration text, JSON-compatible provenance dictionary)."""
    if mode not in ("nominal", "sample", "fixed"):
        raise ValueError("模式应为 nominal、sample 或 fixed")
    if type(seed) is not int or not 1 <= seed <= 2_000_000_000:
        raise ValueError("种子应为 1–2000000000 的整数")
    strength = 1. if strength is None else float(strength)
    if not 0 <= strength <= 1:
        raise ValueError("强度应在 0–1 之间")
    if mode == "nominal":
        strength = 0.
    data = Path(base).read_bytes()
    source = Path(profile).read_bytes()
    original, p = _read(data), _read(source)
    draws = _draw(p, mode, seed)
    _physical(original)
    try:
        result = _vary(original, p, draws, strength) if strength else original
    except OverflowError as ex:
        raise ValueError("抽样超出数值范围，请调整不确定性半宽") from ex
    proof = _physical(result)
    mass_keys = ("principal_kg_m2", "principal_to_B_urad", "center_mass_B_m")
    if min(proof["witness_margin_B_m"]) < 0 and any(result[k] != original[k] for k in mass_keys):
        raise ValueError("无法在 2U 包络内构造对应的八点质量分布，请核对质量参数")
    changes = {k: {"before": original[k], "after": result[k], "unit": field[0]}
               for k, field in FIELDS.items() if result[k] != original[k]}
    text = _render(data, changes)
    if _read(text.encode("utf-8")) != result:
        raise ValueError("生成配置回读不一致")
    meta = dict(schema=SCHEMA, mode=mode, seed=seed, strength=strength, base_sha256=_hash(data),
                profile_sha256=_hash(source), effective_sha256=_hash(text.encode("utf-8")),
                profile=p, draws=draws, changes=changes, mass_check=proof)
    return text, meta


def _publish(path, data):
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(f.name)
    try:
        with f:
            f.write(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def write_effective(base, out, mode="nominal", seed=20240509, strength=None, profile=PROFILE):
    """Write the effective physics parameters and a sibling .uncertainty.json."""
    out = Path(out).absolute()
    report = out.with_suffix(".uncertainty.json")
    for path in (out, report):
        if path.is_dir():
            raise ValueError(f"输出位置是目录 {path}")
        for original in (Path(base), Path(profile), BASE, PROFILE):
            if path.resolve() == original.resolve() or (path.exists() and original.exists() and path.samefile(original)):
                raise ValueError("不能覆盖物理基线或不确定性配置")
    text, meta = realize(base, mode, seed, strength, profile)
    out.parent.mkdir(parents=True, exist_ok=True)
    _publish(report, (json.dumps(meta, ensure_ascii=False, allow_nan=False, indent=2)+"\n").encode("utf-8"))
    _publish(out, text.encode("utf-8"))
    return meta


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="离线生成 2U 单航次物理配置与不确定性记录")
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--profile", type=Path, default=PROFILE)
    parser.add_argument("--mode", choices=("nominal", "sample", "fixed"), default="nominal")
    parser.add_argument("--seed", type=int, default=20240509)
    parser.add_argument("--strength", type=float)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    meta = write_effective(**vars(args))
    print(json.dumps({k: meta[k] for k in ("mode", "seed", "strength", "effective_sha256")}))
