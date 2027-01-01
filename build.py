"""Reproducible Python 3.12 zipapp, built only from allowlisted source inputs."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
FILES = ("__main__", "engine", "timeline", "advice", "duet", "files", "history",
         "media", "signals", "alignment", "placement", "spatial", "sweep", "framing", "footage",
         "png8", "plates")


def build():
    package = ROOT / "bin" / "cuegraph.pyz"
    package.parent.mkdir(exist_ok=True)
    inputs = {n+".py":ROOT/"src"/(n+".py") for n in FILES}
    inputs["LICENSE"] = ROOT/"LICENSE"
    for n in ["scene","edit","observed","solve","sweep","frame","shutter"]:
        path = "example/"+n+".json"
        inputs[path] = ROOT/path
    with tempfile.NamedTemporaryFile(dir=package.parent, delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        with zipfile.ZipFile(pending, "w") as archive:
            for name,path in sorted(inputs.items()):
                data = path.read_bytes().replace(b"\r\n",b"\n")
                if name.endswith(".py"):
                    compile(data,name,"exec")
                entry = zipfile.ZipInfo(name,date_time=(2026,12,29,0,0,0))
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry,data,zipfile.ZIP_DEFLATED,compresslevel=9)
        with zipfile.ZipFile(pending) as z:
            if z.testzip() is not None or set(z.namelist()) != set(inputs):
                raise ValueError("Incomplete build")
        if not package.exists() or pending.read_bytes()!=package.read_bytes():
            os.replace(pending,package)
    finally:
        pending.unlink(missing_ok=True)
    skill = ROOT/"skill"/"cuegraph"/"scripts"/"cuegraph.pyz"
    skill.parent.mkdir(parents=True, exist_ok=True)
    if not skill.exists() or skill.read_bytes() != package.read_bytes():
        with tempfile.NamedTemporaryFile(dir=skill.parent,delete=False) as f:
            f.write(package.read_bytes())
            path = Path(f.name)
        try:
            os.replace(path,skill)
        finally:
            path.unlink(missing_ok=True)
    return {"ok":True,"file":"bin/cuegraph.pyz","bytes":package.stat().st_size,
            "sha256":hashlib.sha256(package.read_bytes()).hexdigest()}


if __name__ == "__main__":
    print(json.dumps(build()))
