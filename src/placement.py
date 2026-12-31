"""Nearest feasible integer top-left corner, without allocating an image."""
from math import sqrt
from timeline import require, Failure, merge


def _ints(values, n):
    require(isinstance(values, (tuple, list)) and len(values) == n and
            all(type(x) is int and abs(x) <= 10000000 for x in values), "PIXEL_COORDINATES")
    return values


def _clamp(p, lo, hi):
    return min(hi, max(p, lo))


def run(job):
    """Rectangles are [x, y, width, height]. Borders and the requested gap may touch."""
    require({"op", "viewport", "size", "prefer", "avoid"} <= set(job) <=
            {"op", "viewport", "size", "prefer", "avoid", "gap", "insets"}, "PLACE_FIELDS")
    width, height = _ints(job["viewport"], 2)
    w, h = _ints(job["size"], 2)
    x0, y0 = _ints(job["prefer"], 2)
    left, top, right, bottom = _ints(job.get("insets", [0, 0, 0, 0]), 4)
    gap, = _ints([job.get("gap", 0)], 1)
    require(min(width,height,w,h) > 0 and min(gap,left,top,right,bottom) >= 0, "PLACE_RANGE")
    right, bottom = width - right - w, height - bottom - h
    require(left <= right and top <= bottom, "ITEM_TOO_LARGE")
    obstacles = job["avoid"]
    require(isinstance(obstacles,list) and len(obstacles) <= 512, "OBSTACLES")
    xs = {_clamp(x0,left,right)}
    forbidden = []
    for rect in obstacles:
        x, y, a, b = _ints(rect, 4)
        require(a > 0 and b > 0, "OBSTACLE_SIZE")
        # Subtract each padded obstacle expanded by the box dimensions.
        # Integral top-lefts inside [lx,rx) x [ly,ry) violate the gap.
        lx, rx = x - w - gap + 1, x + a + gap
        ly, ry = max(top, y - h - gap + 1), min(bottom + 1, y + b + gap)
        if ly >= ry or rx <= left or lx > right:
            continue
        forbidden.append((lx,rx,ly,ry))
        xs.update(p for p in (lx-1, rx) if left <= p <= right)
    # For any fixed feasible y, the closest x is either the requested x
    # clamped to the canvas, or the first free x beside an obstacle.
    best = None
    examined = 0
    for x in sorted(xs, key=lambda n: (abs(x0-n), n)):
        dx2 = (x-x0)**2
        if best and dx2 > best[0]:
            break
        examined += 1
        blocks = merge((ly,ry) for lx,rx,ly,ry in forbidden if lx <= x < rx)
        begin = top
        for lo,hi in blocks + [[bottom+1,bottom+1]]:
            if begin < lo:
                y = _clamp(y0,begin,lo-1)
                rank = (dx2+(y-y0)**2, abs(y-y0), y, x)
                if best is None or rank < best:
                    best = rank
            begin = hi
    if best is None:
        raise Failure("NO_FREE_SLOT", obstacles=len(obstacles))
    d2, _, y, x = best
    return {"ok":True, "op":"place", "rect":[x,y,w,h], "delta":[x-x0,y-y0],
            "distance_px":sqrt(d2), "columns_checked":examined, "avoided":len(obstacles)}
