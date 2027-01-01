"""Build a Python-only agent bundle with both read-only host bridges."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT),str(ROOT/"src")]
from build import build
from files import local,create
from timeline import Failure,require

FILES = {
    "LICENSE":"LICENSE",
    "SKILL.md":"docs/portable.md",
    "references/commands.md":"skill/cuegraph/references/commands.md",
    "references/review.md":"skill/cuegraph/references/review.md",
    "scripts/cuegraph.pyz":"bin/cuegraph.pyz",
    "scripts/review.py":"skill/cuegraph/scripts/review.py",
    "integrations/blender/README.md":"integrations/blender/README.md",
    "integrations/blender/cuegraph_blender.py":"integrations/blender/cuegraph_blender.py",
    "integrations/unreal/README.md":"integrations/unreal/README.md",
    "integrations/unreal/cuegraph_ue.py":"integrations/unreal/cuegraph_ue.py",
}


def portable():
    package = build()
    content = {}
    for name,relative in FILES.items():
        source = local(ROOT,relative)
        if name.endswith(".pyz"):
            data = source.read_bytes()
            require(sha256(data).hexdigest()==package["sha256"],"BUILD_CHANGED")
        else:
            data = source.read_text(encoding="utf8").encode("utf8")
        content[name] = data
    checks = "".join(sha256(content[n]).hexdigest()+"  "+n+"\n" for n in sorted(content))
    content["SHA256SUMS.txt"] = checks.encode("utf8")
    buf = BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        for n in sorted(content):
            entry = zipfile.ZipInfo("cuegraph/"+n,date_time=(2027,1,1,0,0,0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry,content[n],zipfile.ZIP_DEFLATED,compresslevel=9)
    with zipfile.ZipFile(buf) as z:
        require(z.testzip() is None and len(z.namelist())==len(content)
                and all(z.read("cuegraph/"+n)==data for n,data in content.items()),
                "BUNDLE_VERIFY")
    return buf.getvalue(),sum(map(len,content.values())),package["bytes"]


def main():
    cli = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    cli.add_argument("out",nargs="?",default="cuegraph-portable.zip",
                     help="Unused .zip name relative to the working directory")
    args = cli.parse_args()
    try:
        target = local(Path.cwd().resolve(),args.out)
        require(target.suffix.lower()==".zip","BUNDLE_EXTENSION")
        require(target.parent.is_dir(),"MISSING_PARENT_DIR")
        require(not target.exists(),"OUTPUT_EXISTS")
        raw,unpacked,worker = portable()
        create(target,raw)
        result = dict(ok=True,file=args.out,bytes=len(raw),worker_bytes=worker,
                      unpacked_bytes=unpacked,sha256=sha256(raw).hexdigest())
    except Failure as exc:
        result = exc.record
    except OSError as exc:
        result = dict(ok=False,code="IO",errno=exc.errno)
    print(json.dumps(result,sort_keys=True))
    return 0 if result["ok"] else 2


if __name__=="__main__":
    raise SystemExit(main())
