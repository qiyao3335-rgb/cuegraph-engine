"""A single camera retreat for points and translating world boxes over a shot."""
from fractions import Fraction as F
from math import hypot, isqrt, radians, tan
from spatial import _cross, _dot, _delta
from sweep import vec, scalar, identifier, MAX_OBJECTS, ZERO
from timeline import require


def unit(axis):
    squared=_dot(axis,axis)
    require(squared>0,"SPATIAL_BASIS")
    a,b=isqrt(squared.numerator),isqrt(squared.denominator)
    if a*a==squared.numerator and b*b==squared.denominator:
        length=F(a,b)
    else:
        length=F(str(hypot(*axis)))
    require(length>0,"SPATIAL_PRECISION")
    return tuple(e/length for e in axis)


def lens(job):
    size=job["viewport"]
    require(type(size) is list and len(size)==2 and
            all(type(k) is int and 0<k<=10**6 for k in size),"SPATIAL_VIEWPORT")
    w,h=size
    insets=job.get("insets",[0,0,0,0])
    require(type(insets) is list and len(insets)==4,"FRAME_INSETS")
    l,t,r,b=map(scalar,insets)
    require(min(l,t,r,b)>=0 and l+r<w and t+b<h,"FRAME_INSETS")
    c=job["camera"]
    fields={"eye","target","fov_y","near","far"}
    require(type(c) is dict and fields<=set(c)<=fields|{"up"},"SPATIAL_FIELDS")
    eye,target=vec(c["eye"]),vec(c["target"])
    forward=unit(_delta(target,eye))
    right=unit(_cross(forward,vec(c.get("up",[0,1,0]))))
    up=_cross(right,forward)
    near,far,angle=map(scalar,(c["near"],c["far"],c["fov_y"]))
    require(0<near<far,"SPATIAL_CLIP")
    require(0<float(angle)<180,"SPATIAL_FOV")
    cx,cy=F(w,2),F(h,2)
    focal=cy if angle==90 else cy/F(str(tan(radians(float(angle))/2)))
    require(focal>0,"SPATIAL_PRECISION")
    return (eye,forward,right,up,near,far,cx,cy,focal,(cx-l,cy-t,cx-r,cy-b))


def points(job,eye):
    data=job["points"]
    require(type(data) is list and 1<=len(data)<=MAX_OBJECTS,"SPATIAL_COUNT")
    duration=scalar(job["duration"]) if "duration" in job else F(0)
    require(duration>=0,"DURATION")
    seen=set()
    rows=[]
    for item in data:
        require(type(item) is dict and {"id","xyz"}<=set(item)<={"id","xyz","v","a","half"},
                "SPATIAL_FIELDS")
        require(duration>0 or not ("v" in item or "a" in item),"MOTION_DURATION")
        name=identifier(item,seen)
        half=vec(item["half"]) if "half" in item else None
        if half is not None:
            require(min(half)>=0,"SPATIAL_SIZE",id=name)
        rows.append((name,_delta(vec(item["xyz"]),eye),
                     vec(item["v"]) if "v" in item else ZERO,
                     vec(item["a"]) if "a" in item else ZERO,half))
    return rows,duration


def minimum(normal,offset,point,duration):
    """Exact minimum of the signed plane residual once the lens is known."""
    _,p,v,a,half=point
    start=_dot(normal,p)+offset
    # The supporting corner is fixed for this plane throughout translation.
    if half is not None:
        start-=sum(abs(n)*h for n,h in zip(normal,half))
    if not duration:
        return start,F(0)
    speed,acc=_dot(normal,v),_dot(normal,a)
    # Only a convex parabola can be worse in the open interval.
    if acc>0 and -acc*duration<speed<0:
        t=-speed/acc
        return start+speed*t/2,t
    change=duration*(speed+duration*acc/2)
    if change<0:
        return start+change,duration
    return start,F(0)


def witness(point,normal,edge,t):
    row=dict(id=point[0],edge=edge,t=float(t))
    half=point[4]
    if half is not None:
        row["corner"]="".join("+" if n<0 and h else "-" for n,h in zip(normal,half))
    return row


def run(job):
    explain=job.get("explain",False)
    require(type(explain) is bool,"SPATIAL_FIELDS")
    eye,fwd,right,up,near,far,cx,cy,focal,sides=lens(job)
    rows,duration=points(job,eye)
    # Each half-space has form normal . position(t) + offset + slope*d >= 0.
    # A safe rectangle missing the principal point places an upper bound too.
    planes=[("near",fwd,-near,1),("far",tuple(-z for z in fwd),far,-1)]
    for edge,axis,k,slope in zip(("left","top","right","bottom"),(right,up,right,up),
                                 (1,-1,-1,1),sides):
        n=tuple(slope*z+k*focal*x for x,z in zip(axis,fwd))
        planes.append((edge,n,0,slope))

    lo,hi=F(0),None
    limiting=blocking=fixed=None
    for point in rows:
        for edge,n,offset,slope in planes:
            margin,t=minimum(n,offset,point,duration)
            if slope>0 and -margin>lo*slope:
                lo=-margin/slope
                limiting=witness(point,n,edge,t)
            elif slope<0 and (hi is None or -margin>hi*slope):
                hi=-margin/slope
                blocking=witness(point,n,edge,t)
            elif slope==0 and margin<0 and fixed is None:
                fixed=witness(point,n,edge,t)
    result=dict(ok=True,op="frame",distance=None,max_distance=None,eye=None,
                limiting=limiting,blocking=fixed or blocking)
    if fixed or lo>hi:
        result.update(reason="FIXED_EDGE" if fixed else "BOUNDS_DISJOINT",
                      minimum_needed=float(lo),maximum_allowed=float(hi))
        return result
    result.update(distance=float(lo),max_distance=float(hi),
                  eye=[float(x-lo*z) for x,z in zip(eye,fwd)])
    if explain:
        def projection(point,t):
            name,p,v,a,half=point
            q=tuple(x+s*t+c*t*t/2 for x,s,c in zip(p,v,a)) if t else p
            depth=_dot(q,fwd)+lo
            row=dict(id=name,depth=float(depth),
                     uv=[float(cx+focal*_dot(q,right)/depth),
                         float(cy-focal*_dot(q,up)/depth)])
            if half is not None:
                row["kind"]="center"
            return row
        result["projections"]=[projection(p,F(0)) for p in rows]
        result["basis"]=dict(forward=list(map(float,fwd)),right=list(map(float,right)),
                             up=list(map(float,up)))
        if duration:
            result["end_projections"]=[projection(p,duration) for p in rows]
            result["duration"]=float(duration)
    return result
