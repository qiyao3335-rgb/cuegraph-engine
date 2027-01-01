"""Build only the optional Windows x64 native tools. No download or shell script."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
UNITS = {"fast": ["fast.c", "subtitle.c", "wave.c"], "view": ["view.c"], "gain": ["gain.c"],
         "space": ["space.c"], "align": ["align.c"], "over": ["over.c"]}
NUMERIC = {"align","over"}


def build(compiler, unit, check=False, gcc=None):
    compiler = Path(compiler).resolve(strict=True)
    if os.name != "nt" or not compiler.is_file():
        raise RuntimeError("Supply your trusted Windows x64 tcc.exe path")
    inputs = ["native/" + file for file in UNITS[unit]]
    options = ["-O2"]
    if unit in NUMERIC and gcc is not None:
        compiler = Path(gcc).resolve(strict=True)
        if not compiler.is_file():
            raise RuntimeError("Supply your trusted Windows x64 gcc.exe path")
        options = ["-std=gnu11","-O3","-s","-municode","-D__USE_MINGW_ANSI_STDIO=0",
                   "-fno-math-errno","-ffp-contract=off","-ffunction-sections",
                   "-fdata-sections","-Wl,--no-insert-timestamp","-Wl,--gc-sections"]
    package = ROOT / "bin"
    skill = ROOT / "skill" / "cuegraph" / "scripts"
    package.mkdir(exist_ok=True, parents=True)
    name = "cuegraph-" + unit + ".exe"
    with tempfile.TemporaryDirectory(dir=package, prefix="build-") as tmp:
        created = Path(tmp) / name
        subprocess.run([str(compiler), *options, "-o", str(created.relative_to(ROOT)), *inputs],
                       cwd=ROOT, check=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        data = created.read_bytes()
        if data[:2] != b"MZ" or len(data) < 512:
            raise RuntimeError("Build did not return a Windows executable")
        for folder in (package, skill):
            dest = folder / name
            if dest.is_file() and data == dest.read_bytes():
                continue
            if check:
                raise RuntimeError("Rebuild differs from " + str(dest.relative_to(ROOT)))
            folder.mkdir(exist_ok=True, parents=True)
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
                stage = Path(f.name)
            try:
                shutil.copyfile(created, stage)
                os.replace(stage, dest)
            finally:
                stage.unlink(missing_ok=True)
        return {"file": "bin/"+name, "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest()}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("compiler", help="Trusted local path to Windows x64 TinyCC 0.9.27")
    p.add_argument("--gcc", help="Optional trusted MinGW-w64 GCC for align and over")
    p.add_argument("--unit", action="append", choices=list(UNITS))
    p.add_argument("--check", action="store_true", help="Recompile and compare without replacing")
    args = p.parse_args()
    print(json.dumps([build(args.compiler, name, args.check, args.gcc)
                      for name in args.unit or UNITS], indent=2))
