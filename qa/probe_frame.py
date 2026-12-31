"""Check a standalone C or C++ caller by reconstructing plane clearance at three times."""
import argparse
from math import fsum,isclose,radians,tan
from pathlib import Path
from random import Random
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from camera_cases import cases
from check_frame import _basis,check

ZERO=[0,0,0]


def encode(job):
    c=job["camera"]
    data=[len(job["points"]),*job["viewport"],*c["eye"],*c["target"],*c["up"],
          c["fov_y"],c["near"],c["far"],job.get("duration",0),*job["insets"]]
    for p in job["points"]:
        data.extend([*p["xyz"],*p.get("v",ZERO),*p.get("a",ZERO)])
    return " ".join(map(str,data))+"\n"


def generate(rng,i):
    def vec(n):
        return [rng.randint(-n,n)/8 for _ in range(3)]
    eye=vec(32)
    target=[eye[0]+rng.randint(-16,16)/8,eye[1]+rng.randint(-16,16)/8,eye[2]-2]
    camera=dict(eye=eye,target=target,up=[rng.randrange(-3,4),10,0],fov_y=rng.randint(8,129),
                near=.02,far=rng.randrange(5,300))
    w,h=rng.choice([(1280,720),(1080,1920),(613,511)])
    l,r=rng.randint(0,w//3),rng.randint(0,w//3)
    u,b=rng.randint(0,h//3),rng.randint(0,h//3)
    if i%5==0:
        l=w//2+11
    if i%11==0:
        b=h//2+1
    if i%17==0:
        l=w/2
    job=dict(op="frame",viewport=[w,h],insets=[l,u,r,b],camera=camera,points=[])
    if i%4:
        job["duration"]=rng.randint(1,48)/12
    for j in range(rng.randint(1,6)):
        p=dict(id=f"pin{j}",xyz=vec(56))
        if i%4:
            p.update(v=vec(40),a=vec(36))
        job["points"].append(p)
    return job


def clearance(job,point,basis,d,t):
    """Reproject one position, returning homogeneous viewport inequalities."""
    cam=job["camera"]
    w,h=job["viewport"]
    l,u,r,b=job["insets"]
    rel=[fsum((x,-o,s*t,a*t*t/2)) for x,o,s,a in
         zip(point["xyz"],cam["eye"],point.get("v",ZERO),point.get("a",ZERO))]
    z,x,y=(fsum(a*b for a,b in zip(rel,vector)) for vector in basis)
    z+=d
    focal=h*.5 if cam["fov_y"]==90 else h*.5/tan(radians(cam["fov_y"])/2)
    return [z-cam["near"],cam["far"]-z,(w*.5-l)*z+focal*x,(h*.5-u)*z-focal*y,
            (w*.5-r)*z-focal*x,(h*.5-b)*z+focal*y]


def minimum(a,b,c):
    # Fit a quadratic in normalized time to the first, middle and last residual.
    quad=2*(a-2*b+c)
    linear=c-a-quad
    if quad>0 and -2*quad<linear<0:
        return a-linear*linear/(4*quad)
    return min(a,c)


def interval(job,basis):
    lo,hi=0,float("inf")
    bad=False
    for p in job["points"]:
        rows=[clearance(job,p,basis,0,t*job.get("duration",0)) for t in (0,.5,1)]
        shifted=clearance(job,p,basis,1,0)
        for triplet,ref in zip(zip(*rows),shifted):
            margin=minimum(*triplet)
            slope=ref-triplet[0]
            if slope>1e-9:
                lo=max(lo,-margin/slope)
            elif slope<-1e-9:
                hi=min(hi,-margin/slope)
            elif margin<-1e-8:
                bad=True
    return lo,hi,bad


def validate(job,line):
    fields=line.split()
    status=int(fields[0])
    low,high,*eye=map(float,fields[1:6])
    basis=_basis(job["camera"])
    a,b,fixed=interval(job,basis)
    expected=2 if fixed else int(a>b+1e-9)
    if status!=expected or not all(isclose(x,y,abs_tol=1e-7,rel_tol=1e-8)
                                   for x,y in ((low,a),(high,b))):
        raise AssertionError((line,a,b,fixed,job))
    if "duration" not in job and not check(job,dict(distance=None if status else low)):
        raise AssertionError(("static frame",line,job))
    if status==0:
        target=[o-low*f for o,f in zip(job["camera"]["eye"],basis[0])]
        if any(abs(x-y)>1e-8 for x,y in zip(eye,target)):
            raise AssertionError(("wrong eye",line,job))
        for start,d in ((6,low),(9,high)):
            i,edge,t=int(fields[start]),int(fields[start+1]),float(fields[start+2])
            if i<0 and d==0 and start==6:
                continue
            if not (0<=i<len(job["points"]) and 0<=edge<6 and 0<=t<=job.get("duration",0)):
                raise AssertionError(("invalid witness",line,job))
            if abs(clearance(job,job["points"][i],basis,d,t)[edge])>1e-6:
                raise AssertionError(("incorrect witness",line,job))
    return status


def verify(program,count):
    rng=Random(240101)
    jobs=[row["task"] for row in cases()]+[generate(rng,i) for i in range(count)]
    out=subprocess.run([str(program.resolve())],input="".join(map(encode,jobs)).encode(),
                       capture_output=True,check=True,timeout=120)
    rows=out.stdout.decode("ascii").splitlines()
    counts=[0,0,0]
    for job,line in zip(jobs,rows,strict=True):
        counts[validate(job,line)]+=1
    return dict(fits=counts[0],disjoint=counts[1],fixed=counts[2])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("program",type=Path)
    p.add_argument("--count",type=int,default=1000)
    args=p.parse_args()
    if not 1<=args.count<=100000:
        p.error("count out of range")
    print(verify(args.program,args.count))
