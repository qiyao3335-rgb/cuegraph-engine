"""First contact of a moving point or axis-aligned extent with moving boxes.

All slab times, endpoint and tie tests use rational arithmetic. Positions
are in one world frame, speeds in world units per second. Inputs are inert.
"""
from fractions import Fraction as F
from math import ceil, floor, sqrt
from timeline import Failure, require, exact

ZERO=(F(0),)*3
NAMES=("-x","+x","-y","+y","-z","+z")
MAX_OBJECTS=4096


def scalar(x):
    if type(x) is float:
        require(abs(x)<=10**9,"SPATIAL_NUMBER")
        q=F(str(x))
    else:
        try:
            q=exact(x)
        except Failure:
            raise Failure("SPATIAL_NUMBER") from None
    require(abs(q)<=10**9,"SPATIAL_NUMBER")
    return q


def vec(x):
    require(type(x) is list and len(x)==3,"SPATIAL_VECTOR")
    return tuple(map(scalar,x))


def identifier(item,seen):
    k=item.get("id")
    require(type(k) is str and 0<len(k)<=128 and k.isprintable() and k.strip()
            and k not in seen,"SPATIAL_ID")
    seen.add(k)
    return k


def inputs(job):
    p,v=vec(job["p"]),vec(job["v"])
    half=vec(job["half"]) if "half" in job else ZERO
    require(min(half)>=0,"SPATIAL_SIZE")
    end=scalar(job["duration"])
    require(end>=0,"DURATION")
    boxes=job["boxes"]
    require(type(boxes) is list and 0<len(boxes)<=MAX_OBJECTS,"SPATIAL_COUNT")
    seen=set()
    prepared=[]
    for box in boxes:
        require(type(box) is dict and {"id","min","max"}<=set(box)<={"id","min","max","v"},
                "SPATIAL_FIELDS")
        name=identifier(box,seen)
        low,high=vec(box["min"]),vec(box["max"])
        require(all(a<=b for a,b in zip(low,high)),"SPATIAL_SIZE",id=name)
        drift=vec(box["v"]) if "v" in box else ZERO
        # In the target's frame the moving centre starts at zero.
        axes=tuple((low[i]-half[i]-p[i],high[i]+half[i]-p[i],v[i]-drift[i])
                   for i in range(3))
        prepared.append((name,axes))
    return p,v,end,prepared


def contact(axes,end):
    first,last=F(0),end
    for left,right,speed in axes:
        if not speed:
            if not left<=0<=right:
                return None
            continue
        a,b=left/speed,right/speed
        if a>b:
            a,b=b,a
        first=max(first,a)
        last=min(last,b)
        if first>last:
            return None
    return first,last


def surface(axes,t):
    faces=[NAMES[2*i+j] for i,(a,b,speed) in enumerate(axes)
           for j,edge in enumerate((a,b)) if speed*t==edge]
    normal=None
    if len(faces)==1:
        k=NAMES.index(faces[0])
        normal=[0,0,0]
        normal[k//2]=1 if k%2 else -1
    return faces,normal


def closest(axes,end):
    """Minimize squared separation exactly between consecutive face crossings."""
    cuts={F(0),end}
    for low,high,speed in axes:
        if speed:
            cuts.update(t for t in (low/speed,high/speed) if 0<t<end)
    edges=sorted(cuts)
    for a,b in zip(edges,edges[1:]):
        mid=(a+b)/2
        top=bottom=F(0)
        for low,high,speed in axes:
            sample=speed*mid
            if not low<=sample<=high:
                bound=low if sample<low else high
                top+=bound*speed
                bottom+=speed*speed
        if bottom and a<top/bottom<b:
            cuts.add(top/bottom)
    def measure(t):
        sep=tuple(speed*t-min(max(speed*t,lo),hi) for lo,hi,speed in axes)
        return sum(v*v for v in sep),t,sep
    return min(map(measure,cuts))


def exposure(x,y,lo,hi,rate,angle,phase):
    """Intersect a closed contact with a half-open edit and global shutters.

    Work in frame units. An aperture in frame k is [k+p, k+p+a).
    The integral needs only a period count and one partial period.
    """
    a,p=angle/360,phase/360
    left,right=max(x,lo)*rate,min(y,hi)*rate
    end_closed=y<hi
    included=left<right or (left==right and end_closed)
    start=floor(left-p-a)+1
    stop=floor(right-p) if end_closed else ceil(right-p)-1
    count=max(0,stop-start+1) if included else 0

    def integral(t):
        k=floor(t-p)
        return k*a+min(a,t-p-k)

    span=right-left
    seen=integral(right)-integral(left) if included else F(0)
    # Only offer a phase for a complete, unclipped contact. Do not silently
    # move the animation or put a closed instant on an excluded boundary.
    proposed=None
    if lo<=x and y<hi:
        k=floor(left)
        centre=(left+right-2*k-a)/2
        fit=min(1-a,max(F(0),centre))
        if k+fit<=left and right<k+fit+a:
            proposed=str(360*fit)
    return dict(angle_degrees=str(angle),phase_degrees=str(phase),
                frames=count,first=start if count else None,last=stop if count else None,
                exposed_s=str(seen/rate),contact_in_window_s=str(max(F(0),span)/rate),
                fraction=str(seen/span) if span>0 else None,
                fit_one_frame_phase_degrees=proposed)


def clock_info(clock,first,last,duration):
    """Media windows are half-open. Physical intersections are closed."""
    require(type(clock) is dict and {"fps","hz"}<=set(clock)<={"fps","hz","origin","window",
            "shutter_degrees","phase_degrees"},
            "CLOCK_FIELDS")
    fps,hz=exact(clock["fps"]),exact(clock["hz"])
    require(0<fps<=10**9 and 0<hz<=10**9 and hz.denominator==1,"RATE")
    origin=exact(clock.get("origin",0))
    require("phase_degrees" not in clock or "shutter_degrees" in clock,"SHUTTER_REQUIRED")
    if "shutter_degrees" in clock:
        angle=exact(clock["shutter_degrees"])
        phase=exact(clock.get("phase_degrees",0))
        require(0<angle<=360 and 0<=phase<=360-angle,"SHUTTER_INTERVAL")
    if "window" in clock:
        w=clock["window"]
        require(type(w) is list and len(w)==2,"WINDOW")
        lo,hi=map(exact,w)
        require(lo<hi,"WINDOW")
    else:
        lo,hi=origin,origin+duration
    if first is None:
        return None
    t=origin+first
    in_window=lo<=t<hi
    def ticks(rate):
        proposed=ceil(t*rate)
        first_tick=ceil(max(t,lo)*rate)
        last_tick=min(floor((origin+last)*rate),ceil(hi*rate)-1)
        count=max(0,last_tick-first_tick+1)
        return dict(containing=floor(t*rate),next=proposed,delay_s=str(proposed/rate-t),
                    next_in_window=lo<=proposed/rate<hi,first_inside=first_tick if count else None,
                    last_inside=last_tick if count else None,count_inside=count)
    result=dict(at_s=str(t),in_window=in_window,frame=ticks(fps),sample=ticks(hz))
    if "shutter_degrees" in clock:
        result["exposure"]=exposure(t,origin+last,lo,hi,fps,angle,phase)
    return result


def run(job):
    p,v,end,boxes=inputs(job)
    explain=job.get("explain",False)
    require(type(explain) is bool,"SPATIAL_FIELDS")
    winner=first=last=None
    for name,axes in boxes:
        hit=contact(axes,end)
        if hit is not None and (first is None or hit[0]<first):
            first,last=hit
            winner,winning=name,axes
            if first==0:
                break
    result=dict(ok=True,op="sweep",collider=winner,time=None,exit_time=None,
                time_exact=None,exit_exact=None,position=None,faces=[],normal=None,initial=False)
    if first is not None:
        faces,normal=surface(winning,first)
        position=tuple(x+u*first for x,u in zip(p,v))
        result.update(time=float(first),exit_time=float(last),time_exact=str(first),
                      exit_exact=str(last),position=list(map(float,position)),
                      faces=faces,normal=normal,initial=first==0)
        if explain:
            result.update(position_exact=list(map(str,position)),
                          contact_duration_s=str(last-first),instant=first==last)
    elif explain:
        distance,i,t,sep=min((sq,i,t,sep) for i,(_,axes) in enumerate(boxes)
                             for sq,t,sep in (closest(axes,end),))
        result["nearest"]=dict(collider=boxes[i][0],time=float(t),time_exact=str(t),
                               distance=sqrt(distance),distance_squared_exact=str(distance),
                               separation=list(map(float,sep)))
    if "clock" in job:
        result["clock"]=clock_info(job["clock"],first,last,end)
    return result
