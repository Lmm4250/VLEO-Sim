"""Build the five x64 bridges and the IRI worker with a local MinGW-w64 toolchain.

External sources, coefficients and scratch files live outside the source release.
This build never installs into a game or runs the resulting programs.
"""
from argparse import ArgumentParser
from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
F = "-O2 -ffree-line-length-none -fallow-argument-mismatch -static -static-libgcc -static-libgfortran"
LINK = "-s -Wl,--no-insert-timestamp"
MSIS = "nrlmsise-00_data.c nrlmsise-00.c"
WIND = "alf dwm hwm qwm hwm14_utilities gd2qdc hwm14"
IRI = "irisub.for irifun.for iritec.for iridreg.for igrf.for cira.for iriflip.for rocdrift.for"
SAT = "42actuators 42jitter 42sensors"
KIT = "mathkit sigkit dcmkit fswkit"


def prepare_igrf(source, header):
    """Use the IAGA IGRF-14 release, 2020 and 2025 columns only."""
    if hashlib.sha256(source.read_bytes()).hexdigest() != \
            "8f8d88403028fc4ee92c4f38d97b46e0a87e2cfc496045b43c9e26c1d6b0903c":
        raise ValueError("Expected the original IAGA IGRF-14 coefficient release")
    lines = source.read_text(encoding="ascii").splitlines()
    columns = lines[3].split()
    records = [line.split() for line in lines[4:] if line.strip()]
    if len(records) != 195:
        raise ValueError("Invalid IGRF-14 coefficient count")
    with header.open("w", encoding="ascii", newline="\n") as fp:
        for epoch in (2020, 2025):
            index = columns.index(str(epoch)+".0")
            coeff = {(row[0], int(row[1]), int(row[2])):float(row[index]) for row in records}
            for kind in "gh":
                fp.write(f"static const double {kind}{epoch}[14][14]={{\n")
                for degree in range(14):
                    values = [str(coeff.get((kind, degree, m), 0.0)) for m in range(degree+1)]
                    fp.write(" {"+", ".join(values)+"},\n")
                fp.write("};\n")


def main():
    cli = ArgumentParser(description=__doc__)
    for name in ("deps", "bin", "work", "out"):
        cli.add_argument("--" + name, type=lambda s: Path(s).resolve(), required=True)
    cli.add_argument("--igrf", type=Path, help="Use igrf14coeffs.txt instead of a previously generated header")
    args = cli.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=args.work, prefix="native-"))
    print("Build directory", tmp, flush=True)
    env = os.environ.copy()
    env.update(TMP=".", TEMP=".", TMPDIR=".", PATH=str(args.bin)+os.pathsep+env.get("PATH", ""))
    inputs = []
    products = []

    def stage(folder, owned, external=""):
        nonlocal cwd
        cwd = tmp / folder
        cwd.mkdir()
        for root, names in [(HERE, owned), (args.deps, external)]:
            for name in names.split():
                src = root / folder / name
                dst = cwd / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
                inputs.append((dst.relative_to(tmp).as_posix(), hashlib.sha256(dst.read_bytes()).hexdigest()))

    def compile_object(compiler, flags):
        subprocess.run([str(args.bin / (compiler+".exe")), "-save-temps=obj", *flags.split()],
                       cwd=cwd, env=env, check=True)

    def link(compiler, flags, name):
        compile_object(compiler, f"{flags} {LINK} -o {name}")
        target = Path("KSP-RO") / name if name.endswith(".dll") else Path("工具/IRI2020") / name
        products.append((cwd / name, args.out / target))

    cwd = tmp
    stage("nrlmsise00", "vleo_msis.c vleo_vleo.c vleo_exchange.c vleo_wave12.h vleo_geometry12.h",
          MSIS + " nrlmsise-00.h" + ("" if args.igrf else " igrf14.h"))
    if args.igrf:
        prepare_igrf(args.igrf, cwd/"igrf14.h")
        inputs.append(("igrf14coeffs.txt",hashlib.sha256(args.igrf.read_bytes()).hexdigest()))
    c = "-shared -std=c99 -O2 -Wall -static-libgcc " + MSIS
    link("gcc", c + " vleo_msis.c -lm", "VLEOAtmosphere_x64.dll")
    link("gcc", c + " vleo_vleo.c vleo_exchange.c -lm", "VLEOVleo_x64.dll")

    stage("earth12", "harmonics.c")
    link("gcc", "-shared -std=c99 -O3 -Wall -Wextra -static-libgcc harmonics.c -lm", "VLEOEarth_x64.dll")

    sources = " ".join(f"src/{n}.f90" for n in WIND.split())
    stage("HWM14", "wind.f90", sources)
    compile_object("gfortran", f"{F} -c {sources} wind.f90")
    objects = " ".join(n+".o" for n in WIND.split())
    link("gfortran", f"{F} -shared {objects} wind.o", "VLEOWind_x64.dll")

    upstream = args.deps / "NASA42/upstream"
    headers = sorted(p.relative_to(upstream.parent).as_posix() for p in upstream.rglob("*.h")
                     if p.parent.relative_to(upstream).as_posix() in ("Include", "Kit/Include", "Kit/Source"))
    sources = " ".join([f"upstream/Source/{n}.c" for n in SAT.split()] +
                       [f"upstream/Kit/Source/{n}.c" for n in KIT.split()])
    stage("NASA42", "bridge.c", sources+" "+" ".join(headers))
    opt = "-O2 -flto -fwhole-program"
    compile_object("gcc", f"{opt} -std=gnu11 -ffunction-sections -fdata-sections -Iupstream/Include "
                   f"-Iupstream/Kit/Include -Iupstream/Kit/Source -c bridge.c {sources}")
    objects = " ".join(n+".o" for n in (SAT+" "+KIT).split())
    # Keep the linker plug-in's intermediates relative as well, even for a non-ASCII workspace.
    link("gcc", f"{opt} -static-libgcc -shared -Wl,--gc-sections,-plugin-opt=-save-temps "
         f"bridge.o {objects} -lm", "VLEO42_x64.dll")

    stage("IRI2020", "vleo_iri.f90", IRI)
    link("gfortran", f"{F} -std=legacy -fno-automatic -w {IRI} vleo_iri.f90", "VLEOIRI.exe")

    (tmp/"inputs.sha256").write_text("".join(f"{h}  {p}\n" for p,h in sorted(inputs)), encoding="utf-8")
    for src, dst in products:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        print(hashlib.sha256(dst.read_bytes()).hexdigest(), dst.name)


if __name__ == "__main__":
    main()
