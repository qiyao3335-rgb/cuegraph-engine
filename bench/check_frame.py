"""Independent scalar oracle and image-space checks for the frozen camera jobs."""

from math import fsum, hypot, isfinite, radians, tan, ulp


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _unit(a):
    length = hypot(*a)
    return tuple(x / length for x in a)


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return (y*w - z*v, z*u - x*w, x*v - y*u)


def _dot(a, b):
    return fsum(x*y for x, y in zip(a, b))


def _basis(camera):
    fwd = _unit(_sub(camera["target"], camera["eye"]))
    right = _unit(_cross(fwd, camera["up"]))
    return fwd, right, _cross(right, fwd)


def oracle(task):
    """Intersect the depth interval from each point with its four side limits."""
    camera = task["camera"]
    fwd, right, up = _basis(camera)
    w, h = task["viewport"]
    left, top, right_pad, bottom = task["insets"]
    # Safe edges as signed ray slopes, measured in camera units per metre.
    pitch = (1.0 if camera["fov_y"] == 90 else
             tan(radians(camera["fov_y"]) / 2)) / (h / 2)
    limits = ((w/2 - left) * pitch, (h/2 - top) * pitch,
              (w/2 - right_pad) * pitch, (h/2 - bottom) * pitch)
    first, last = 0.0, float("inf")
    for point in task["points"]:
        q = _sub(point["xyz"], camera["eye"])
        x, y, z = _dot(q, right), _dot(q, up), _dot(q, fwd)
        lo, hi = camera["near"], camera["far"]
        # Each constraint is slope * (z + distance) >= offset. A safe
        # rectangle entirely to one side of the axis also limits retreat.
        for slope, offset in zip(limits, (-x, y, x, -y)):
            if slope > 0:
                lo = max(lo, offset / slope)
            elif slope < 0:
                hi = min(hi, offset / slope)
            elif offset > 0:
                return {"distance": None}
        first, last = max(first, lo - z), min(last, hi - z)

    # Allow binary64 roundoff at an isolated contact, independent of the
    # much larger public comparison tolerance for a binary32 camera.
    if first > last and first - last > 16 * ulp(max(1.0, first, abs(last))):
        return {"distance": None}
    return {"distance": first}


def check(task, answer):
    """Require minimal retreat, then project every point from the returned eye."""
    if not isinstance(answer, dict) or "distance" not in answer:
        return False
    distance = answer["distance"]
    expected = oracle(task)["distance"]
    if expected is None:
        return distance is None
    if type(distance) not in (int, float) or distance < 0:
        return False
    try:
        distance = float(distance)
    except OverflowError:
        return False
    tolerance = 3e-6 * max(1.0, abs(expected))
    if not isfinite(distance) or abs(distance - expected) > tolerance:
        return False

    camera = task["camera"]
    fwd, right, up = _basis(camera)
    eye = [e - distance * f for e, f in zip(camera["eye"], fwd)]
    w, h = task["viewport"]
    l, t, r, b = task["insets"]
    focal = h / (2 * tan(radians(camera["fov_y"]) / 2))
    for point in task["points"]:
        rel = _sub(point["xyz"], eye)
        depth = _dot(rel, fwd)
        if depth <= 0 or not camera["near"] - tolerance <= depth <= camera["far"] + tolerance:
            return False
        u = w/2 + focal * _dot(rel, right) / depth
        v = h/2 - focal * _dot(rel, up) / depth
        if not (l - 0.01 <= u <= w - r + 0.01 and t - 0.01 <= v <= h - b + 0.01):
            return False
    return True
