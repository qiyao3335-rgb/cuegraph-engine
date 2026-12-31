"""Blender perspective camera adapter for the frozen frame benchmark.

Run inside Blender with --python blender_frame.py -- TASK.json [--warm].
For untimed projection checks, --verify also accepts a JSON array of tasks.
"""

import argparse
import json
from math import ceil, isclose, isfinite, radians
import sys
from time import perf_counter_ns

import bpy
from mathutils import Matrix, Vector


def prepare(task):
    """Build a Blender camera and its world-to-clip matrix once per input."""
    spec = task["camera"]
    w, h = task["viewport"]
    eye = Vector(spec["eye"])
    forward = (Vector(spec["target"]) - eye).normalized()
    right = forward.cross(Vector(spec["up"])).normalized()
    up = right.cross(forward)
    pose = Matrix((right, up, -forward)).transposed().to_4x4()
    pose.translation = eye

    lens = bpy.data.cameras.new("Perspective")
    lens.type = "PERSP"
    lens.sensor_fit = "VERTICAL"
    lens.angle_y = radians(spec["fov_y"])
    lens.clip_start, lens.clip_end = spec["near"], spec["far"]
    camera = bpy.data.objects.new("Frame", lens)
    camera.matrix_world = pose
    projection = camera.calc_matrix_camera(
        bpy.context.evaluated_depsgraph_get(), x=w, y=h, scale_x=1.0, scale_y=1.0)
    clip = projection @ camera.matrix_world.inverted()
    points = tuple(Vector((*p["xyz"], 1.0)) for p in task["points"])
    l, t, r, b = task["insets"]
    sides = (1 - 2*l/w, 1 - 2*t/h, 1 - 2*r/w, 1 - 2*b/h)
    inverse = tuple(1/s for s in sides) if min(sides) > 0 else None
    return (clip, points, lens.clip_start, lens.clip_end, sides, inverse), camera


def solve(prepared):
    """Intersect in homogeneous clip space, even when a point starts at w=0."""
    clip, points, near, far, sides, inverse = prepared
    lo, hi = 0.0, float("inf")
    # With zero lens shift, retreat increases clip w by d, leaving x and y
    # unchanged. A frame straddling the optical axis has just two active edges.
    if inverse is not None:
        left, top, right, bottom = inverse
        for p in points:
            x, y, _, depth = clip @ p
            z = max(near, x*right if x >= 0 else -x*left,
                    y*top if y >= 0 else -y*bottom)
            lo = max(lo, z - depth)
            hi = min(hi, far - depth)
    else:
        for p in points:
            x, y, _, depth = clip @ p
            lo, hi = max(lo, near - depth), min(hi, far - depth)
            for s, edge in zip(sides, (-x, y, x, -y)):
                if s > 0:
                    lo = max(lo, edge / s - depth)
                elif s < 0:
                    hi = min(hi, edge / s - depth)
                elif edge > 0:
                    return {"distance": None}
    # Binary32 matrix arithmetic can separate coincident contacts by a few ulps.
    if lo > hi and lo - hi > 8 * 2**-23 * max(1.0, lo, abs(hi)):
        return {"distance": None}
    return {"distance": lo}


def _block(prepared, loops):
    total = 0.0
    start = perf_counter_ns()
    for _ in range(loops):
        result = solve(prepared)
        d = result["distance"]
        total += -1.0 if d is None else d
    elapsed = perf_counter_ns() - start
    expected_sum = (-1.0 if d is None else d) * loops
    if not isfinite(total) or not isclose(total, expected_sum, rel_tol=1e-9):
        raise ArithmeticError("inconsistent repeated camera result")
    return elapsed, result


def _warm(prepared):
    loops = 64
    while True:
        elapsed, _ = _block(prepared, loops)
        if elapsed >= 10_000_000:
            break
        loops = min(loops * 32, ceil(loops * 16_000_000 / max(1, elapsed)))
    means = []
    for _ in range(9):
        elapsed, result = _block(prepared, loops)
        means.append(elapsed / loops)
    return dict(result, warm_ns=means, loops=loops)


def _verify(task, camera, distance):
    """Report actual Blender pixel and depth violations outside measured runs."""
    from bpy_extras.object_utils import world_to_camera_view

    scene = bpy.context.scene
    w, h = task["viewport"]
    scene.render.resolution_x, scene.render.resolution_y = w, h
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1.0
    pose = camera.matrix_world.copy()
    pose.translation += distance * pose.col[2].xyz
    camera.matrix_world = pose
    l, t, r, b = task["insets"]
    near, far = task["camera"]["near"], task["camera"]["far"]
    pixel_error = depth_error = 0.0
    for point in task["points"]:
        u, v, depth = world_to_camera_view(scene, camera, Vector(point["xyz"]))
        x, y = u*w, (1-v)*h
        if not all(map(isfinite, (x, y, depth))) or depth <= 0:
            raise ArithmeticError("invalid Blender reprojection")
        pixel_error = max(pixel_error, l - x, x - (w-r), t - y, y - (h-b))
        depth_error = max(depth_error, near - depth, depth - far)
    return {"max_px_outside": pixel_error, "max_depth_outside": depth_error}


def _run(task, args):
    prepared, camera = prepare(task)
    result = _warm(prepared) if args.warm else solve(prepared)
    if args.verify and result["distance"] is not None:
        result.update(_verify(task, camera, result["distance"]))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("task")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--warm", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    with open(args.task, encoding="utf-8-sig") as source:
        job = json.load(source)
    if isinstance(job, list):
        if not args.verify:
            parser.error("batch inputs require --verify")
        result = [_run(task, args) for task in job]
    else:
        result = _run(job, args)
    print("CG_RESULT " + json.dumps(result, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    main()
