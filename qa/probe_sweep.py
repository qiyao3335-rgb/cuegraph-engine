"""Feed a compiled, independent C/C++ caller large and tiny coordinates."""
import argparse
from fractions import Fraction as F
from math import isclose
from pathlib import Path
from random import Random
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from check_sweep import oracle


def generate(rng,i):
    scale=(1,1000,1000000000,48000,10**9)[i%5]
    master=10**9*scale
    bound=master//8
    p=[rng.randint(-bound,bound) for _ in range(3)]
    v=[rng.randint(-bound,bound) for _ in range(3)]
    half=[rng.randint(0,scale) if i%4 else 0 for _ in range(3)]
    stop=rng.randint(0,3*scale)
    boxes=[]
    for j in range(rng.randint(1,4)):
        time=rng.randint(0,3*scale)
        speed=[rng.randint(-bound,bound) if rng.randrange(4) else v[k] for k in range(3)]
        at=[a+(b-c)*time//scale for a,b,c in zip(p,v,speed)]
        if i%7==0:
            # Exact co-motion and zero-volume contact.
            at=p[:]
            speed=v[:]
            half=[0,0,0]
        low=[x-rng.randint(0,2*scale) for x in at]
        high=[x+rng.randint(0,2*scale) for x in at]
        if i%7==0:
            low,high=at[:],at[:]
        if i%3==0:
            low[0]=high[0]=at[0]+rng.randint(-2,2)
        if i%11==0 and j and boxes:
            low,high,speed=boxes[0]
        boxes.append((low,high,speed))
    return scale,stop,p,v,half,boxes


def encode(case):
    scale,stop,p,v,half,boxes=case
    data=[scale,stop,*p,*v,*half,len(boxes)]
    for lo,hi,drift in boxes:
        data.extend([*lo,*hi,*drift])
    return " ".join(map(str,data))+"\n"


def check(case,result):
    scale,stop,p,v,half,boxes=case
    # Enumerate every possible face crossing from both time directions.
    def task(reverse):
        shift=F(stop,scale) if reverse else F(0)
        sign=-1 if reverse else 1
        t=dict(p=[a+b*shift for a,b in zip(p,v)],v=[sign*x for x in v],
               duration=F(stop,scale),boxes=[])
        for j,(lo,hi,u) in enumerate(boxes):
            t["boxes"].append(dict(id=str(j),
                min=[a-h+d*shift for a,h,d in zip(lo,half,u)],
                max=[a+h+d*shift for a,h,d in zip(hi,half,u)],
                v=[d*sign for d in u]))
        return t
    first=oracle(task(False))
    if first["collider"] is None:
        if result!="-1":
            raise AssertionError(("unexpected contact",result))
        return "miss"
    label,entry,leave,mask,*coords=result.split()
    if label!=first["collider"] or not isclose(float(F(entry)),first["time"],rel_tol=1e-15):
        raise AssertionError(("entry",first,result))
    reverse=task(True)
    reverse["boxes"]=[reverse["boxes"][int(label)]]
    final=oracle(reverse)["time"]
    if not isclose(float(F(stop,scale)-F(leave)),final,rel_tol=1e-15):
        raise AssertionError(("exit",final,result))
    lo,hi,u=boxes[int(label)]
    for moment in (F(entry),F(leave)):
        touched=0
        for k in range(3):
            pos=p[k]+(v[k]-u[k])*moment
            edges=(lo[k]-half[k],hi[k]+half[k])
            if not edges[0]<=pos<=edges[1]:
                raise AssertionError(("outside",k,moment,pos,edges))
            for side,x in enumerate(edges):
                if pos==x:
                    touched|=1<<(2*k+side)
            expected=float((p[k]+v[k]*F(entry))/scale)
            if not isclose(expected,float(coords[k]),rel_tol=3e-15,abs_tol=2e-15):
                raise AssertionError(("world centre",expected,coords[k]))
        if moment not in (0,F(stop,scale)) and not touched:
            raise AssertionError(("no contacting face",moment))
        if moment==F(entry) and touched!=int(mask):
            raise AssertionError(("wrong faces",touched,mask))
    return "initial" if F(entry)==0 else "later"


def verify(program,count):
    rng=Random(20270101)
    trials=[generate(rng,i) for i in range(count)]
    data="".join(map(encode,trials)).encode()
    result=subprocess.run([str(program.resolve())],input=data,check=True,
                          capture_output=True,timeout=90)
    lines=result.stdout.decode("ascii").splitlines()
    totals=dict(initial=0,later=0,miss=0)
    for i,(case,row) in enumerate(zip(trials,lines,strict=True)):
        try:
            totals[check(case,row)]+=1
        except Exception:
            print("case",i,encode(case),row,file=sys.stderr)
            raise
    return totals


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("program",type=Path)
    p.add_argument("--count",type=int,default=2000)
    args=p.parse_args()
    if not 1<=args.count<=100000:
        p.error("count out of range")
    print(verify(args.program,args.count))
