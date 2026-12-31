"""Exact two-anchor timing. Work on cumulative shifts, never a 2-D grid."""
from math import ceil, floor, lcm

from timeline import Scene, Failure, copy_scene, require


def _clock_text(sc, value, name):
    """Keep the existing fraction encoding if it fits the scene grammar.

    Finite decimals and alternative units can be shorter. Never round.
    """
    if len(str(value))<=48:
        return str(value)
    for scale,suffix in ((1,""),(sc.fps,"f"),(sc.hz,"samples"),(1000,"ms")):
        q=value*scale
        if len(str(q))<=48:
            return str(q)+suffix
        den=q.denominator
        twos=(den & -den).bit_length()-1
        den >>= twos
        fives=0
        while den%5==0:
            fives+=1
            den//=5
        k=max(twos,fives)
        if den!=1 or not 0<k<=46:
            continue
        digits=str(abs(q.numerator)*(10**k//q.denominator)).zfill(k+1)
        token=("-" if q<0 else "")+digits[:-k]+"."+digits[-k:]
        if len(token)<=48:
            return token+suffix
    raise Failure("OUTPUT_TIME_TOO_LONG",id=name,max_characters=48)


def _up(x, step):
    return -((-x)//step)*step


def _ramp(start, step, n):
    """Sum max(0, start + i * step) for 0 <= i < n."""
    first = min(n, max(0, (-start)//step + 1))
    k = n - first
    return k * (start + first*step) + step*k*(k-1)//2


def search(u, v, diff, nested, target):
    """Count all pairs and minimize the squared local error, then local x, then y.

    Each coordinate interval has inclusive integer ends and a positive
    divisibility step. diff bounds v-u. The local edits are u and v-u for
    nested anchors, otherwise u and v. Swapping the outer loop is internal.
    """
    a, b = target
    dl, dh = diff
    if dl > dh:
        return 0, None, 0, 0
    ul, uh, m = u
    vl, vh, n = v
    ul, uh = _up(max(ul,vl-dh),m), min(uh,vh-dl)//m*m
    vl, vh = _up(max(vl,ul+dl),n), min(vh,uh+dh)//n*n
    if ul>uh or vl>vh:
        return 0, None, 0, 0
    stride = lcm(m,n)
    # For a fixed child displacement, the preferred parent is (a+v-b)/2.
    # An even multiple of its grid preserves the rounding residue.
    other = lcm(2*m,n) if nested else stride
    size = min((uh-ul)//m+1, stride//m)
    alt = min((vh-vl)//n+1, other//n)
    swap = alt < size
    if swap:
        ul,uh,vl,vh,m,n = vl,vh,ul,uh,n,m
        dl,dh,size,stride = -dh,-dl,alt,other
    require(size<=65536, "GRID_COMPLEXITY", classes=size)
    total, probes, best = 0, 0, None

    for j in range(size):
        origin = ul + j*m
        # Freeze the outer remainder. Both sloping edges now lie exactly
        # on the inner clock and advance by an integral number of ticks.
        low = _up(origin+dl,n)-origin
        high = (origin+dh)//n*n-origin
        if low > high:
            continue
        start = origin + max(0,_up(vl-high-origin,stride))
        last = min(uh, vh-low)
        if start>last:
            continue
        count = (last-start)//stride+1
        upper = count*(start+high)+stride*count*(count-1)//2
        upper -= _ramp(start+high-vh,stride,count)
        lower = count*vl+_ramp(start+low-vl,stride,count)
        total += count+(upper-lower)//n

        def at(i):
            nonlocal probes
            probes += 1
            w = start+i*stride
            left,right = max(vl,w+low),min(vh,w+high)
            if swap:
                p,q = (a+w-b,2) if nested else (a,1)
            else:
                p,q = (b+w,1) if nested else (b,1)
            # Nearest inner grid position. At exact halves choose the
            # smaller local edit, even for negative targets.
            z = min(right,max(left,((2*p+n*q-1)//(2*n*q))*n))
            x,y = (z,w) if swap else (w,z)
            if nested:
                y -= x
            return (x-a)**2+(y-b)**2, x, y

        # The squared distance to the preferred inner point is the
        # square of max(constant rounding error, two convex excesses).
        # Adding the strictly convex outer quadratic gives one valley.
        lo,hi=0,count-1
        while lo<hi:
            mid=(lo+hi)//2
            if at(mid)<=at(mid+1):
                hi=mid
            else:
                lo=mid+1
        point=at(lo)
        if best is None or point<best:
            best=point
    return total,best,size,probes


class Range:
    """A bounded progression of steps, with provenance for both extremes."""
    def __init__(self, lo, hi):
        self.lo,self.hi,self.grid=lo,hi,1
        self.left=self.right=["request"]

    def limit(self, lo, hi, why):
        if lo is not None and lo>self.lo:
            self.lo,self.left=lo,why
        if hi is not None and hi<self.hi:
            self.hi,self.right=hi,why

    def data(self):
        return self.lo,self.hi,self.grid

    def explain(self):
        return dict(min=self.lo,max=self.hi,multiple=self.grid,
                    lower_cause=self.left,upper_cause=self.right)


def solve(sc, axes, step, fixed):
    """Compile a forest into two independent world clocks and one difference."""
    require(type(axes) is list and len(axes)==2, "AXES")
    for ax in axes:
        require(type(ax) is dict and set(ax)=={"id","min","max","prefer"} and
                isinstance(ax["id"],str) and ax["id"] in sc.events and
                all(type(ax[k]) is int and abs(ax[k])<=10**9
                    for k in ("min","max","prefer")) and ax["min"]<=ax["max"], "AXIS")
        require(not sc.events[ax["id"]].get("locked"), "LOCKED", id=ax["id"])
    x,y=axes
    require(x["id"]!=y["id"],"DUPLICATE_MOVE")
    if y["id"] in sc.path(x["id"]):
        x,y=y,x
    a,b=x["id"],y["id"]
    nested=a in sc.path(b)
    unit=sc.time(step)
    require(unit>0,"STEP")
    u=Range(x["min"],x["max"])
    if nested:
        v=Range(x["min"]+y["min"],x["max"]+y["max"])
        d=Range(y["min"],y["max"])
    else:
        v=Range(y["min"],y["max"])
        d=Range(y["min"]-x["max"],y["max"]-x["min"])
    owner={k:1 for k in sc.descendants(a)}
    owner.update((k,2) for k in sc.descendants(b))
    rows=(None,u,v)
    rules=set()
    frame=unit*sc.fps
    sample=unit*sc.hz
    last_tick=ceil(sc.hi*sc.hz)-ceil(sc.tail*sc.hz)
    for name,group in owner.items():
        row=rows[group]
        e=sc.events[name]
        start,end=sc.at[name],sc.end[name]
        if e.get("locked") or name in fixed:
            row.limit(0,0,["protected",name])
        upper=floor((sc.hi-end)/unit) if end>start else ceil((sc.hi-start)/unit)-1
        row.limit(ceil((sc.lo-start)/unit),upper,["window",name])
        rules.update(sc._rules.get(name,()))
        if e["kind"] in ("picture","sound"):
            sound=e["kind"]=="sound"
            rate=sc.hz if sound else sc.fps
            row.grid=lcm(row.grid,(sample if sound else frame).denominator)
            if ceil(start*rate)==ceil(end*rate):
                row.limit(0,0,["unsampled",name])
            if sound:
                room=last_tick-ceil(end*rate)
                if room<0:
                    row.limit(0,0,["mix_tail",name])
                else:
                    row.limit(None,floor(room/sample),["mix_tail",name])
    # If both endpoints move together the original rule remains satisfied.
    for i in sorted(rules):
        r=sc.doc["limits"][i]
        left,right=r["left"],r["right"]
        g,h=owner.get(left,0),owner.get(right,0)
        if g==h:
            continue
        row=d if g and h else rows[g+h]
        delta=sc.at[right]-sc.at[left]
        lo=ceil((sc.time(r["min"])-delta)/unit) if "min" in r else None
        hi=floor((sc.time(r["max"])-delta)/unit) if "max" in r else None
        if h<g:
            lo,hi=None if hi is None else -hi,None if lo is None else -lo
        row.limit(lo,hi,["limit",left,right])
    bounds={a:u.explain(),b:v.explain()}
    number,ans,groups,probes=search(u.data(),v.data(),(d.lo,d.hi),nested,
                                   (x["prefer"],y["prefer"]))
    require(ans is not None,"NO_SOLUTION",feasible=0,world_bounds=bounds,
            difference_bounds=d.explain(),order=[a,b])
    cost,dx,dy=ans
    shifts={a:dx,b:dy}
    world={a:dx,b:dy+dx if nested else dy}
    doc=copy_scene(sc.doc)
    for name,steps in shifts.items():
        if steps:
            field="offset" if name in sc.parent else "at"
            e=doc["events"][name]
            e[field]=_clock_text(sc,sc.time(e[field])+steps*unit,name)
    # Re-parse the actual result, including locks, media ticks and mix tails.
    target=Scene(doc)
    causes={}
    for name,e in sc.events.items():
        delta=target.at[name]-sc.at[name]
        group=owner.get(name)
        anchor=a if group==1 else b
        require(delta==(world[anchor]*unit if group else 0),"SOLUTION_MISMATCH",id=name)
        if delta:
            require(name not in fixed and not e.get("locked"),"KEEP_VIOLATION",id=name)
            causes[name]=a if nested and group==2 and not dy else anchor
    plan=sc.impact(target,causes)
    for change in plan["changed"]:
        name=change["id"]
        change["from_exact_s"]=str(sc.at[name])
        change["to_exact_s"]=str(target.at[name])
        if nested and owner[name]==2 and dx and dy:
            change["contributors"]=[a,b]
    plan["locked"]+=sorted(fixed-set(plan["locked"]))
    info=dict(step_s=str(unit),order=[a,b],nested=nested,local_steps=shifts,
              world_steps=world,feasible=number,preferred_ok=cost==0,error_squared=cost,
              combinations=(x["max"]-x["min"]+1)*(y["max"]-y["min"]+1),
              search_classes=groups,probes=probes)
    for key in ("feasible","combinations","error_squared"):
        if info[key]>2**53-1:
            info[key+"_exact"]=str(info[key])
    return target,plan,info,dict(world_bounds=bounds,difference_bounds=d.explain())
