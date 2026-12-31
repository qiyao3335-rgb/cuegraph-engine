"""Verify the published contract and logical inputs independently of the engine."""
import hashlib
import json
from pathlib import Path
import struct
import sys

import alignment_cases
import camera_cases
import collision_cases
import media_cases
import plate_cases

ROOT=Path(__file__).resolve().parents[1]
HERE=ROOT/"bench"
MANIFEST=HERE/"manifest.json"
GROUPS={"T":media_cases,"D":collision_cases,"C":camera_cases,
        "S":alignment_cases,"P":plate_cases}


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def pcm16(channel):
    if sys.byteorder!="little":
        channel=channel[:]
        channel.byteswap()
    return channel.tobytes()


def logical(row):
    """Length-delimited parameter and media blocks. No labels or expected answers."""
    t=row["task"]
    group=row["id"][0]
    if group=="T":
        if t["op"]=="wav":
            yield canonical(dict(op="wav",mode=t["mode"],ticks=t["ticks"]))
            yield media_cases.impulses(t)
        else:
            yield canonical(dict(op="srt",ticks=t["ticks"]))
            yield media_cases.subtitle(t)
    elif group=="P":
        yield canonical(dict(op="over",width=t["width"],height=t["height"],count=len(t["layers"])))
        yield from plate_cases.layers(t)
    elif group=="S":
        ref,obs,_=alignment_cases.fixture(t)
        yield canonical({k:v for k,v in t.items() if k!="fixture_id"})
        yield pcm16(ref)
        yield pcm16(obs)
    else:
        yield canonical(t)


def digest_input(row):
    h=hashlib.sha256()
    for b in logical(row):
        h.update(struct.pack(">Q",len(b)))
        h.update(b)
    return h.hexdigest()


def manifest():
    sources=[ROOT/"docs"/"benchmark.md",HERE/"freeze.py"]+[
        Path(mod.__file__).resolve() for mod in GROUPS.values()]
    pins={p.relative_to(ROOT).as_posix():hashlib.sha256(
        p.read_text(encoding="utf-8").encode("utf-8")).hexdigest() for p in sources}
    items=[]
    for group,module in GROUPS.items():
        batch=module.cases()
        if [r["id"] for r in batch]!=[f"{group}{j:02}" for j in range(1,21)]:
            raise ValueError("Unexpected case sequence in "+group)
        for row in batch:
            items.append({"id":row["id"],"name":row["name"],
                          "descriptor":hashlib.sha256(canonical(row["task"])).hexdigest(),
                          "input":digest_input(row)})
    if len({i["input"] for i in items})!=100:
        raise ValueError("Non-unique inputs")
    return {"version":1,"hash":"sha256","files":pins,"cases":items}


def verify():
    expected=json.loads(MANIFEST.read_text("utf-8"))
    doc=manifest()
    if expected!=doc:
        raise ValueError("Benchmark contract changed")
    return hashlib.sha256(canonical(doc)).hexdigest()


if __name__=="__main__":
    if sys.argv[1:]==["--initialize"]:
        with MANIFEST.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(manifest(),f,indent=2,ensure_ascii=False)
            f.write("\n")
    elif len(sys.argv)>1:
        raise SystemExit("Usage: python -B bench/freeze.py [--initialize]")
    print("Verified 100 logical inputs and the protocol.",verify())
