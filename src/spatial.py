"""Declarative visibility for screen rectangles and camera-facing 3D cards.

run(job) only computes. Input is JSON with a positive integer [width, height]
viewport. Rectangles are [left, top, width, height], y down, half-open. Areas
integrate continuous geometry in square pixels, including subpixel coverage.
A positive area need not contain a pixel center.

layers: back to front. A mask is one rectangular clip in screen coordinates.
project: right-handed perspective camera, vertical FOV in degrees, square
pixels, no lens shift. Center and size are in world units. A card is parallel
to the image plane, so depth is constant over it. Near and far are inclusive.
Sort by depth, then put later input in front at equal depth. No mesh tests.
A card clipped by depth has null screen and rect and zero area fields.

Each item has a constant opacity in [0,1]. Under ordinary source-over
compositing its visible_area integrates opacity times the transmittance of
all nearer items over the clipped footprint. occluded_area is the reduction
from that item's own opacity-weighted footprint. visible_fraction divides
visible_area by the full uncut rect area. These are potential contributions,
independent of color, contrast, texture, sampling and a viewer's perception.
"""
from fractions import Fraction as F
from itertools import pairwise
from math import isfinite, radians, sqrt, tan


# At most (2n+1)^2 disjoint cells, independent of raster resolution. Exact
# rational source-over products can be expensive on deeply overlapping inputs.
MAX_ITEMS = 32


class _Invalid(ValueError):
    pass


def _require(condition, code, field):
    if not condition:
        raise _Invalid(code, field)


def _fields(data, required, optional, path):
    _require(isinstance(data, dict) and required <= data.keys()
             and data.keys() <= required | optional, "SPATIAL_FIELDS", path)


def _number(x, field):
    _require(type(x) in (int, float) and abs(x) <= 1_000_000_000
             and (x == 0 or abs(x) >= 1e-9), "SPATIAL_NUMBER", field)
    return F(str(x))


def _vector(values, size, field):
    _require(isinstance(values, list) and len(values) == size, "SPATIAL_VECTOR", field)
    return tuple(_number(x, field) for x in values)


def _rect(values, field):
    box = _vector(values, 4, field)
    _require(min(box[2:]) > 0, "SPATIAL_SIZE", field)
    return box


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return y*w - z*v, z*u - x*w, x*v - y*u


def _delta(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _camera(data, width, height):
    _fields(data, {"eye", "target", "near", "far", "fov_y"}, {"up"}, "camera")
    eye = _vector(data["eye"], 3, "camera.eye")
    target = _vector(data["target"], 3, "camera.target")
    up = _vector(data.get("up", [0, 1, 0]), 3, "camera.up")
    near = _number(data["near"], "camera.near")
    far = _number(data["far"], "camera.far")
    angle = _number(data["fov_y"], "camera.fov_y")
    _require(0 < near < far, "SPATIAL_CLIP", "camera")
    _require(0 < angle < 180, "SPATIAL_FOV", "camera.fov_y")

    forward = _delta(target, eye)
    right = _cross(forward, up)
    vertical = _cross(right, forward)
    ff, rr = _dot(forward, forward), _dot(right, right)
    _require(ff > 0 and rr > 0, "SPATIAL_BASIS", "camera")

    # Keep all clipping comparisons and depth order exact. Only the two
    # normalizations and lens trigonometry introduce binary floating error.
    nf, nr = F(str(sqrt(ff))), F(str(sqrt(rr)))
    half = F(height, 2)
    focal = half if angle == 90 else half / F(str(tan(radians(angle) / 2)))

    def project(obj, path):
        rel = _delta(_vector(obj["center"], 3, path+".center"), eye)
        w, h = _vector(obj["size"], 2, path+".size")
        _require(min(w, h) > 0, "SPATIAL_SIZE", path+".size")
        along = _dot(rel, forward)
        depth = along / nf
        if along <= 0:
            return depth, None, None, "behind"
        if along**2 < near**2 * ff:
            return depth, None, None, "near_clip"
        if along**2 > far**2 * ff:
            return depth, None, None, "far_clip"
        scale = focal / depth
        x = F(width, 2) + scale * _dot(rel, right) / nr
        y = half - scale * _dot(rel, vertical) / (nf * nr)
        w, h = w * scale, h * scale
        return depth, (x, y), (x - w/2, y - h/2, w, h), None

    return project


def _intersection(a, b):
    x, y, w, h = a
    u, v, s, t = b
    left, top = max(x, u), max(y, v)
    return left, top, max(F(0), min(x+w, u+s)-left), max(F(0), min(y+h, v+t)-top)


def _paint(entries):
    """Integrate from the front, retaining only residual area per cell."""
    front = sorted(entries, key=lambda i: (entries[i][0], -i))
    xs, ys = set(), set()
    for _, (x, y, w, h), _ in entries.values():
        xs.update((x, x+w))
        ys.update((y, y+h))
    xi = {v: i for i, v in enumerate(sorted(xs))}
    yi = {v: i for i, v in enumerate(sorted(ys))}
    remain = [[(b-a)*(d-c) for a, b in pairwise(xi)] for c, d in pairwise(yi)]
    blockers = [[0]*len(row) for row in remain]
    for i in front:
        _, (x, y, w, h), opacity = entries[i]
        area, covered = F(0), 0
        for row in range(yi[y], yi[y+h]):
            for col in range(xi[x], xi[x+w]):
                covered |= blockers[row][col]
                if remain[row][col]:
                    impact = remain[row][col] * opacity
                    area += impact
                    remain[row][col] -= impact
                    blockers[row][col] |= 1 << i
        yield i, area, [j for j in front if covered & (1 << j)]


def _float(x):
    y = float(x)
    _require(isfinite(y) and (y or x == 0), "SPATIAL_PRECISION", "result")
    return y


def _run(job):
    _require(isinstance(job, dict) and job.get("op") in ("layers", "project"),
             "SPATIAL_OP", "op")
    op = job["op"]
    is3d = op == "project"
    key = "objects" if is3d else "layers"
    _fields(job, {"op", "viewport", key} | ({"camera"} if is3d else set()), set(), "job")
    vp = job["viewport"]
    _require(isinstance(vp, list) and len(vp) == 2
             and all(type(v) is int and 0 < v <= 1_000_000 for v in vp),
             "SPATIAL_VIEWPORT", "viewport")
    objects = job[key]
    _require(isinstance(objects, list) and len(objects) <= MAX_ITEMS,
             "SPATIAL_COUNT", key)
    project = _camera(job["camera"], *vp) if is3d else None
    frame = (F(0), F(0), F(vp[0]), F(vp[1]))
    names, rows, entries = set(), [], {}
    for i, obj in enumerate(objects):
        path = f"{key}[{i}]"
        required = {"id", "center", "size"} if is3d else {"id", "rect"}
        _fields(obj, required, {"opacity", "mask"}, path)
        name = obj["id"]
        _require(isinstance(name, str) and 1 <= len(name) <= 128 and name.strip()
                 and name.isprintable() and name not in names, "SPATIAL_ID", path+".id")
        names.add(name)
        opacity = _number(obj.get("opacity", 1), path+".opacity")
        _require(0 <= opacity <= 1, "SPATIAL_OPACITY", path+".opacity")
        mask = _rect(obj["mask"], path+".mask") if "mask" in obj else frame
        row = dict(id=name, opacity=_float(opacity), rect=None, area=0.0,
                   in_frame_area=0.0, coverage_area=0.0, occluded_area=0.0,
                   occluded_by=[], visible_area=0.0, visible_fraction=0.0, visible=False)
        rows.append(row)
        if is3d:
            depth, center, box, clipped = project(obj, path)
            row.update(depth=_float(depth), screen=list(map(_float, center)) if center else None)
            if clipped:
                row["status"] = clipped
                continue
        else:
            depth, box = F(0), _rect(obj["rect"], path+".rect")
        inside = _intersection(box, frame)
        footprint = _intersection(inside, mask)
        row.update(rect=list(map(_float, box)), area=_float(box[2]*box[3]),
                   in_frame_area=_float(inside[2]*inside[3]),
                   coverage_area=_float(footprint[2]*footprint[3]))
        if not row["in_frame_area"]:
            row["status"] = "offscreen"
        elif not row["coverage_area"]:
            row["status"] = "masked"
        elif not opacity:
            row["status"] = "transparent"
        else:
            entries[i] = (depth, footprint, opacity)
            row["_area"] = box[2]*box[3]

    total = F(0)
    for i, visible, covered in _paint(entries):
        row = rows[i]
        _, (_, _, w, h), opacity = entries[i]
        fraction = visible / row.pop("_area")
        row.update(visible=bool(visible), visible_area=_float(visible),
                   visible_fraction=_float(fraction),
                   occluded_area=_float(w*h*opacity-visible),
                   occluded_by=[rows[j]["id"] for j in covered],
                   status="occluded" if not visible else "full" if fraction == 1 else "partial")
        total += visible
    return dict(ok=True, op=op, viewport=list(vp), items=rows, occupied_area=_float(total))


def run(job):
    """Return a JSON-compatible result or {ok: False, code, field}."""
    try:
        return _run(job)
    except _Invalid as exc:
        code, field = exc.args
        return dict(ok=False, code=code, field=field)


def _append(ranges, index):
    """Merge consecutive view indices into half-open intervals."""
    if ranges and ranges[-1][1] == index:
        ranges[-1][1] = index+1
    else:
        ranges.append([index, index+1])


def focus(job, name):
    """Answer one visibility question without returning all projected objects."""
    if not (isinstance(name, str) and 1 <= len(name) <= 128 and name.isprintable()
            and name.strip()):
        return dict(ok=False, code="SPATIAL_ID", field="id")
    if isinstance(job, dict) and job.get("op") == "batch":
        work = job.get("jobs")
        if set(job) != {"op","jobs"} or not isinstance(work,list) or not 1 <= len(work) <= 64:
            return dict(ok=False, code="BATCH_SIZE", field="jobs")
    else:
        work = [job]
    answer = dict(ok=True, op="focus", id=name, views=len(work), best=None, incomplete=[],
                  out_of_frame=[], depth_clipped=[], masked=[], faded=[], missing=[],
                  occluded_by={})
    highest = -1
    for index, task in enumerate(work):
        result = run(task)
        if not result["ok"]:
            return result
        row = next((x for x in result["items"] if x["id"] == name), None)
        if row is None or row["status"] != "full":
            _append(answer["incomplete"], index)
        if row is None:
            _append(answer["missing"], index)
            continue
        if row["status"] in ("behind", "near_clip", "far_clip"):
            _append(answer["depth_clipped"], index)
        if row["in_frame_area"] < row["area"]:
            _append(answer["out_of_frame"], index)
        if row["coverage_area"] < row["in_frame_area"]:
            _append(answer["masked"], index)
        if row["opacity"] < 1:
            _append(answer["faded"], index)
        for key in row["occluded_by"]:
            _append(answer["occluded_by"].setdefault(key, []), index)
        if row["visible"]:
            score = int(row["visible_fraction"] * 1_000_000_000 + 0.5)
            if score > highest:
                highest = score
                answer["best"] = dict(index=index, visible_fraction=score / 1_000_000_000)
    return answer
