"""Recalculate both Protocol 1 counts from the raw rows. No engine required."""
import argparse
import csv
import hashlib
import json
from math import isfinite
from pathlib import Path
from statistics import median

ROOT=Path(__file__).resolve().parents[1]
PIN="49399cd68e44d53663988407b4ba3015f60fd717eba8e997739f53feed13b162"
GROUPS="TDCSP"
METRICS=("elapsed_ms","cpu_cycles","peak_working_set_bytes")


def pair(a,b,need,saving):
    if not a or len(a)!=len(b) or not all(isfinite(t) and t>0 for t in a+b):
        raise ValueError("Missing or invalid pair")
    ma,mb=median(a),median(b)
    lower=sum(x<y for x,y in zip(a,b))
    return dict(cg=ma,ref=mb,ratio=ma/mb,lower=lower,cg_slowest=max(a),ref_slowest=max(b),
                win=lower>=need and (10*ma<=9*mb if saving else ma<mb))


def evaluate(name,rows):
    result=dict(id=name,valid=False,one=False,warm_valid=False,warm_win=False,joint=False)
    expected=[str(i) for i in range(1,7)]
    if name[0]!="T":
        expected.append("warm")
    if any(r["trial"] not in expected or r["side"] not in ("cg","ref")
           or r["case"]!=name for r in rows):
        raise ValueError("Unknown measurement for "+name)
    table={(r["trial"],r["side"]):r for r in rows}
    if len(table)!=len(rows):
        raise ValueError("Duplicate measurement for "+name)

    def valid(trials):
        for trial in trials:
            first="cg" if (int(name[1:])-1+expected.index(trial))%2==0 else "ref"
            for side in ("cg","ref"):
                r=table.get((trial,side))
                if (not r or r["valid"]!="1" or r["returncode"]!="0" or
                    not r["answer"] or r["order"]!=("1" if side==first else "2")):
                    return False
        return True

    if valid(expected[:6]):
        result["valid"]=True
        for k in METRICS+("peak_commit_bytes",):
            a,b=([float(table[t,side][k]) for t in expected[:6]] for side in ("cg","ref"))
            result[k]=pair(a,b,5,k in METRICS[:2])
        result["one"]=all(result[k]["win"] for k in METRICS)
    if name[0]!="T" and valid(["warm"]):
        warm=[table["warm",s] for s in ("cg","ref")]
        a,b=([float(t) for t in r["warm_ns"].split()] for r in warm)
        if len(a)==len(b)==9 and all(int(r["loops"])>0 for r in warm):
            result["warm_ns"]=pair(a,b,7,True)
            result["warm_valid"]=True
            result["warm_win"]=result["warm_ns"]["win"]
            result["joint"]=result["one"] and result["warm_win"]
    return result


def read_group(folder,g):
    path=folder/("raw-"+g+".csv")
    rows={f"{g}{i:02}":[] for i in range(1,21)}
    if path.exists():
        meta=json.loads(path.with_suffix(".json").read_text("utf-8"))
        if meta["group"]!=g or meta["protocol"]!=PIN:
            raise ValueError("Unrecognized contract for "+g)
        if g in "SP" and "bench/python_host.py" not in meta["scripts"]:
            raise ValueError("Unverified Python child counters. Use bench/python_host.py for S and P.")
        for p,h in meta["scripts"].items():
            f=(ROOT/p).resolve()
            if not f.is_relative_to(ROOT) or f.suffix not in (".py",".gd"):
                raise ValueError("Expected a referee script in the repository")
            if hashlib.sha256(f.read_text("utf-8").encode()).hexdigest()!=h:
                raise ValueError("Check measured version of "+p)
        with path.open(encoding="utf-8",newline="") as f:
            for r in csv.DictReader(f):
                rows[r["case"]].append(r)
    return [evaluate(k,v) for k,v in rows.items()]


def summary(cases):
    s={k:sum(t[k] for t in cases) for k in ("valid","one","warm_valid","warm_win","joint")}
    for k in METRICS+("peak_commit_bytes","warm_ns"):
        ratios=[t[k]["ratio"] for t in cases if k in t]
        if ratios:
            s[k+"_median_ratio"]=round(median(ratios),6)
    s["one_misses"]=[t["id"] for t in cases if t["valid"] and not t["one"]]
    s["warm_misses"]=[t["id"] for t in cases if t["warm_valid"] and not t["warm_win"]]
    return s


def results(folder):
    manifest=json.loads((ROOT/"bench/manifest.json").read_text("utf-8"))
    blob=json.dumps(manifest,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    if hashlib.sha256(blob).hexdigest()!=PIN:
        raise ValueError("Unrecognized manifest")
    groups={g:read_group(folder,g) for g in GROUPS}
    cases=[row for v in groups.values() for row in v]
    total=summary(cases)
    return {"target":50,"denominator":100,"joint_target_met":total["joint"]>=50,
            "groups":{g:summary(v) for g,v in groups.items()},"total":total,"cases":cases}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path,nargs="?",default=ROOT/"evidence")
    p.add_argument("--detail",action="store_true")
    args=p.parse_args()
    report=results(args.folder)
    if not args.detail:
        report.pop("cases")
    print(json.dumps(report,indent=2,allow_nan=False))
