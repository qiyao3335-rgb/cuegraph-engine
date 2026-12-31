"""Two small integration cases plus independent checks for spatial.run.

The grid reference samples cell centers. It is exact for fixtures whose
boundaries are aligned to the given grid. The project fixture deliberately
uses the canonical -Z camera with a 90 degree field of view. Tests with a
tilted camera use the optional Godot reference, never a runtime dependency.
"""
from pathlib import Path
from random import Random
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))


def cases():
    """Return fresh jobs, in layers then project order."""
    return [
        {"op": "layers", "viewport": [8, 6], "layers": [
            {"id": "back", "rect": [0, 0, 8, 6]},
            {"id": "label", "rect": [2, 2, 2, 2]},
            {"id": "veil", "rect": [0, 0, 4, 6], "opacity": 0.5},
            {"id": "wall", "rect": [2, 1, 4, 4]},
            {"id": "ribbon", "rect": [5, 3, 5, 4], "mask": [6, 3, 2, 2], "opacity": 0.5}
        ]},
        {"op": "project", "viewport": [8, 6],
         "camera": {"eye": [0, 0, 0], "target": [0, 0, -1], "up": [0, 1, 0],
                    "fov_y": 90, "near": 1, "far": 20},
         "objects": [
            {"id": "near", "center": [0, 0, -3], "size": [2, 2]},
            {"id": "far", "center": [0, 0, -6], "size": [4, 4]},
            {"id": "edge", "center": [4, 0, -3], "size": [2, 2]},
            {"id": "outside", "center": [6, 0, -3], "size": [2, 2]},
            {"id": "behind", "center": [0, 0, 2], "size": [2, 2]},
            {"id": "clipped", "center": [0, 0, -0.5], "size": [2, 2]},
         ]},
    ]


def _contains(box, u, v):
    x, y, w, h = box
    return x <= u < x+w and y <= v < y+h


def raster_areas(job, grid=1):
    """Cast one ray per grid cell, or test screen-space layer membership."""
    w, h = job["viewport"]
    project = job["op"] == "project"
    if project:
        camera = job["camera"]
        assert camera["eye"] == [0, 0, 0] and camera["target"] == [0, 0, -1]
        assert camera.get("up", [0, 1, 0]) == [0, 1, 0] and camera["fov_y"] == 90
        # Stable sort with the later input at the front for tied z.
        items = sorted(reversed(job["objects"]), key=lambda o: -o["center"][2])
    else:
        items = list(reversed(job["layers"]))
    areas = {obj["id"]: 0.0 for obj in items}
    for j in range(h*grid):
        for i in range(w*grid):
            u, v = (i+0.5)/grid, (j+0.5)/grid
            weight = 1/(grid*grid)
            for obj in items:
                if "mask" in obj and not _contains(obj["mask"], u, v):
                    continue
                if project:
                    x, y, z = obj["center"]
                    if not camera["near"] <= -z <= camera["far"]:
                        continue
                    # Camera ray through the sample, intersected with plane z.
                    rx = (u - w/2) * (-2*z/h)
                    ry = (h/2 - v) * (-2*z/h)
                    a, b = obj["size"]
                    if not (x-a/2 <= rx < x+a/2 and y-b/2 < ry <= y+b/2):
                        continue
                elif not _contains(obj["rect"], u, v):
                    continue
                opacity = obj.get("opacity", 1)
                areas[obj["id"]] += opacity * weight
                weight *= 1-opacity
                if weight == 0:
                    break
    return areas


def tilted():
    """Non-square viewport, translated eye, rolled frame and non-right angle FOV."""
    return {
        "op": "project", "viewport": [319, 181],
        "camera": {"eye": [3, 4, 5], "target": [-2, 1, -4], "up": [0.2, 1, -0.1],
                   "fov_y": 67, "near": 0.1, "far": 80},
        "objects": [{"id": name, "center": center, "size": size} for name, center, size in [
            ("anchor", [-2, 1, -4], [3, 1]), ("side", [1, -1.5, -1], [1.5, 4]),
            ("distant", [-12, 4, -15], [4, 2]), ("high", [-5, 7, -1], [4, 1]),
            ("offscreen", [6, 1, 2], [0.5, 0.75]), ("behind", [5, 5, 8], [1, 1]),
        ]],
    }


def godot_projection(executable, jobs):
    """Optional QA only. Query Camera3D directly without rendering a frame."""
    script = Path(__file__).with_suffix(".gd").resolve()
    args = [str(executable), "--headless", "--no-header", "--script", str(script),
            "--", json.dumps(jobs, separators=(",", ":"))]
    result = subprocess.run(args, cwd=script.parent, timeout=25, capture_output=True,
                            check=True, encoding="utf-8")
    rows = [s for s in result.stdout.splitlines() if s.startswith("PROJECTIONS ")]
    if len(rows) != 1:
        raise RuntimeError((result.stdout + result.stderr)[-800:])
    return json.loads(rows[0].split(" ", 1)[1])


def _grid_examples():
    """Seeded, quarter-pixel-aligned probes. All inputs are dyadic."""
    rng = Random(31057)
    for op in ("layers", "project"):
        for _ in range(48):
            job = {"op": op, "viewport": [8, 6]}
            items = []
            if op == "layers":
                job["layers"] = items
            else:
                job["camera"] = cases()[1]["camera"]
                job["objects"] = items
            for index in range(rng.randrange(1, 9)):
                obj = {"id": str(index), "opacity": rng.choice([0, 0.25, 0.5, 0.75, 1, 1])}
                x, y = rng.randrange(-8, 37)/4, rng.randrange(-8, 29)/4
                w, h = rng.randrange(1, 17)/2, rng.randrange(1, 13)/2
                if op == "layers":
                    obj["rect"] = [x, y, w, h]
                else:
                    k = rng.choice([1, 1, 2, 4, 5, 6])
                    obj["center"] = [x*k, y*k, -3*k]
                    obj["size"] = [w*k, h*k]
                if rng.random() < 0.3:
                    obj["mask"] = [rng.randrange(4), rng.randrange(3), 5, 3]
                items.append(obj)
            yield job


def grid_checks():
    """Compare exact continuous areas to independently sampled aligned grids."""
    from spatial import run

    samples, totals = [], {"layers": 0, "project": 0}
    for i, job in enumerate([*cases(), *_grid_examples()]):
        grid = 1 if i < 2 else 4
        expected = raster_areas(job, grid)
        result = run(job)
        actual = {r["id"]: r["visible_area"] for r in result["items"]}
        if expected != actual or sum(expected.values()) != result["occupied_area"]:
            raise AssertionError((job, expected, result))
        totals[job["op"]] += len(expected)
        if i < 2:
            samples.append({"op": job["op"], "expected": expected, "actual": actual})
    return {"jobs": i+1, "items_checked": totals, "max_abs_area_error": 0.0,
            "seed": 31057, "grid": "1x for the two examples, 4x per axis for 96 probes",
            "examples": samples}


def camera_checks(executable):
    """Compare screen centers, card corners and axial depth with Godot."""
    from spatial import run

    jobs = [cases()[1], tilted()]
    reference = godot_projection(executable, jobs)
    tests, pixel_errors, depth_errors = [], [], []
    for job, expected in zip(jobs, reference["rows"], strict=True):
        rows = run(job)["items"]
        item_results = []
        for row, target in zip(rows, expected, strict=True):
            if row["id"] != target["id"]:
                raise AssertionError((row, target))
            depth_errors.append(abs(row["depth"] - target["depth"]))
            for key in ("screen", "rect"):
                a, b = row[key], target[key]
                if a is None or b is None:
                    if a != b:
                        raise AssertionError((row, target))
                    continue
                pixel_errors.extend(abs(x-y) for x, y in zip(a, b, strict=True))
            item_results.append({"reference": target, "actual": {
                k: row[k] for k in ("id", "depth", "screen", "rect")}})
        tests.append({"viewport": job["viewport"], "camera": job["camera"],
                      "objects": job["objects"], "observations": item_results})
    if max(pixel_errors) > 0.0003 or max(depth_errors) > 0.00001:
        raise AssertionError((max(pixel_errors), max(depth_errors)))
    return {"reference": "Godot Camera3D.unproject_position", "version": reference["version"],
            "pixel_values_checked": len(pixel_errors), "depths_checked": len(depth_errors),
            "max_abs_pixel_error": max(pixel_errors), "max_abs_depth_error": max(depth_errors),
            "pixel_tolerance": 0.0003, "depth_tolerance": 0.00001, "cases": tests}
