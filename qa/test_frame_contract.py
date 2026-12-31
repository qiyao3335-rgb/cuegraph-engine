"""Public frame API, frozen distance referee and unscored geometry checks."""

from copy import deepcopy
import json
from math import hypot, radians, tan
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "bench")]
from engine import run
from camera_cases import cases
from check_frame import check, oracle


def _shot(*points):
    # Omitting up and insets exercises both public defaults.
    return dict(op="frame", viewport=[800, 800],
                camera=dict(eye=[0, 0, 0], target=[0, 0, -1], near=.25,
                            far=12, fov_y=90),
                points=[dict(id=name, xyz=list(xyz)) for name, xyz in points])


def _corner():
    # At 90 degrees the focal length is 400 px. Both axes must stay in
    # [500,700]. The sign needs 400*3/(2+d) <= 300, the post needs
    # 400*1.5/(2+d) >= 100. Their common retreat interval is [2,4].
    return dict(_shot(("sign", (3, -2, -2)), ("post", (2, -1.5, -2))),
                insets=[500, 500, 100, 100])


def _full(task):
    job = deepcopy(task)
    job.setdefault("insets", [0, 0, 0, 0])
    job["camera"].setdefault("up", [0, 1, 0])
    return job


def _view(job, distance):
    """Reproject from the shifted eye, orthogonalizing up by subtraction."""
    def unit(a):
        return [x / hypot(*a) for x in a]

    def dot(a, b):
        return sum(x*y for x, y in zip(a, b))

    cam = job["camera"]
    f = unit([t-e for t, e in zip(cam["target"], cam["eye"])])
    k = dot(cam["up"], f)
    up = unit([u - k*a for u, a in zip(cam["up"], f)])
    right = [f[i-2]*up[i-1] - f[i-1]*up[i-2] for i in range(3)]
    eye = [e - distance*a for e, a in zip(cam["eye"], f)]
    w, h = job["viewport"]
    focal = h / (2 * tan(radians(cam["fov_y"])/2))
    rows = {}
    for p in job["points"]:
        rel = [x-e for x, e in zip(p["xyz"], eye)]
        z = dot(rel, f)
        rows[p["id"]] = (w/2 + focal*dot(rel, right)/z,
                         h/2 - focal*dot(rel, up)/z, z)
    return eye, rows


class FrameContract(unittest.TestCase):
    def number(self, actual, expected, tolerance):
        self.assertIn(type(actual), (int, float))
        self.assertAlmostEqual(actual, expected, delta=tolerance)

    def vector(self, actual, expected, tolerance):
        self.assertIsInstance(actual, list)
        self.assertEqual(len(actual), len(expected))
        for a, e in zip(actual, expected):
            self.number(a, e, tolerance)

    def source(self, actual, identifier, edge):
        self.assertIsInstance(actual, dict)
        self.assertEqual((actual["id"], actual["edge"]), (identifier, edge))

    def endpoint(self, job, distance, source, lower):
        """Every point must fit. The named edge must prevent further travel."""
        eye, rows = _view(job, distance)
        w, h = job["viewport"]
        l, t, r, b = job["insets"]
        cam = job["camera"]
        eps = 3e-6 * max(1, distance)
        for name, (x, y, z) in rows.items():
            self.assertTrue(l-.01 <= x <= w-r+.01, (name, x))
            self.assertTrue(t-.01 <= y <= h-b+.01, (name, y))
            self.assertTrue(0 < z and cam["near"]-eps <= z <= cam["far"]+eps,
                            (name, z))
        if not lower or distance > 0:
            x, y, z = rows[source["id"]]
            edge = source["edge"]
            # The sign of the homogeneous margin's slope distinguishes
            # lower from upper contacts, including a one-position shot.
            margin, slope = {
                "left": (x-l, w/2-l), "right": (w-r-x, w/2-r),
                "top": (y-t, h/2-t), "bottom": (h-b-y, h/2-b),
                "near": (z-cam["near"], 1), "far": (cam["far"]-z, -1),
            }[edge]
            self.assertGreater(slope if lower else -slope, 0)
            self.number(margin, 0, eps if edge in ("near", "far") else .01)
        return eye, rows

    def response(self, task):
        job = _full(task)
        saved = deepcopy(task)
        result = run(task)
        self.assertEqual(task, saved)
        self.assertIs(result["ok"], True, result)
        self.assertEqual(result["op"], "frame")
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertTrue(check(job, result), (result, oracle(job)))
        for key in ("limiting", "blocking"):
            src = result[key]
            if src is not None:
                self.assertIn(src["id"], [p["id"] for p in job["points"]])
                self.assertIn(src["edge"], ("left", "right", "top", "bottom", "near", "far"))
        first, last = result["distance"], result["max_distance"]
        if first is None:
            self.assertIsNone(last)
            self.assertIsNone(result["eye"])
            return result

        self.assertIn(type(last), (float, int))
        self.assertGreaterEqual(last, first)
        eye, rows = self.endpoint(job, first, result["limiting"], True)
        self.endpoint(job, last, result["blocking"], False)
        eps = 3e-6 * max(1, first)
        self.vector(result["eye"], eye, eps)
        if task.get("explain"):
            projections = result["projections"]
            self.assertEqual([p["id"] for p in projections], list(rows))
            for p in projections:
                x, y, z = rows[p["id"]]
                self.vector(p["uv"], [x, y], .01)
                self.number(p["depth"], z, eps)
        return result

    def test_frozen_distances_and_endpoint_contacts(self):
        frozen = cases()
        self.assertEqual([row["id"] for row in frozen], [f"C{i:02}" for i in range(1, 21)])
        for row in frozen:
            with self.subTest(case=row["id"]):
                task = row["task"]
                plain = self.response(task)
                detail = self.response(dict(task, explain=True))
                for field in ("distance", "max_distance", "eye", "limiting", "blocking"):
                    self.assertEqual(plain[field], detail[field])

    def test_defaults_and_eye_plane(self):
        task = _shot(("flag", (-3, 1, -2)), ("wall", (0, 0, -5)))
        got = self.response(dict(task, explain=True))
        self.number(got["distance"], 1, 1e-6)
        self.number(got["max_distance"], 7, 1e-6)
        self.vector(got["projections"][0]["uv"], [0, 800/3], .01)
        self.source(got["limiting"], "flag", "left")
        self.source(got["blocking"], "wall", "far")
        task = _shot(("behind", (0, 0, .5)), ("lens", (.375, 0, 0)))
        got = self.response(dict(task, explain=True))
        self.number(got["distance"], .75, 1e-6)
        self.source(got["limiting"], "behind", "near")
        self.vector(got["projections"][1]["uv"], [600, 400], .01)

    def test_off_axis_crop_and_excess_retreat(self):
        task = _corner()
        got = self.response(dict(task, explain=True))
        self.number(got["distance"], 2, 1e-6)
        self.number(got["max_distance"], 4, 1e-6)
        self.source(got["limiting"], "sign", "right")
        self.source(got["blocking"], "post", "top")
        self.vector(got["projections"][0]["uv"], [700, 600], .01)
        self.vector(got["projections"][1]["uv"], [600, 550], .01)
        task["camera"]["eye"][2] = 4
        got = self.response(task)
        self.number(got["distance"], 0, 1e-6)
        self.number(got["max_distance"], 0, 1e-6)
        task["camera"]["eye"][2] = 4.01
        got = self.response(task)
        self.assertIsNone(got["distance"])
        self.source(got["blocking"], "post", "top")

    def test_fixed_side_incompatible_limits_and_singleton(self):
        jobs = {row["id"]: row["task"] for row in cases()}
        fixed = self.response(jobs["C15"])
        self.source(fixed["blocking"], "letter_l", "left")
        split = self.response(jobs["C17"])
        self.source(split["limiting"], "pennant_high", "top")
        self.source(split["blocking"], "pennant_low", "bottom")
        arch = self.response(jobs["C18"])
        self.source(arch["blocking"], "mural", "far")
        gate = self.response(jobs["C19"])
        self.number(gate["distance"], 3, 1e-6)
        self.number(gate["max_distance"], 3, 1e-6)
        self.source(gate["blocking"], "beacon", "far")

    def test_world_translation_and_units(self):
        for row in cases():
            if row["id"] not in {"C02", "C09", "C11", "C14", "C16", "C17", "C19"}:
                continue
            base = self.response(dict(row["task"], explain=True))
            for scale, delta in ((1, [11, -4.5, 32]), (8, [0, 0, 0])):
                with self.subTest(case=row["id"], scale=scale, shift=delta):
                    job = deepcopy(row["task"])
                    cam = job["camera"]
                    for xyz in [cam["eye"], cam["target"], *(p["xyz"] for p in job["points"])]:
                        xyz[:] = [v*scale + d for v, d in zip(xyz, delta)]
                    cam["near"] *= scale
                    cam["far"] *= scale
                    other = self.response(dict(job, explain=True))
                    if base["distance"] is None:
                        self.assertIsNone(other["distance"])
                        continue
                    for key in ("distance", "max_distance"):
                        expected = base[key] * scale
                        self.number(other[key], expected, 3e-6 * max(1, expected))
                    for a, b in zip(base["projections"], other["projections"], strict=True):
                        self.vector(b["uv"], a["uv"], .01)

    def test_reject_invalid_inputs_even_after_an_impossible_point(self):
        job = _shot(("miss", (-1, 0, -1)))
        job["insets"] = [400, 0, 0, 0]
        bad = [dict(job, explain=1), dict(job, viewport=[False, 800]),
               dict(job, insets=[0, -1, 0, 0]), dict(job, insets=[600, 0, 300, 0]),
               dict(job, insets=[1, 2, 3]), dict(job, points=job["points"] * 2)]
        for change in (dict(up=[0, 0, 1]), dict(target=[0, 0, 0]),
                       dict(fov_y=180), dict(fov_y=False), dict(near=0), dict(far=.25)):
            bad.append(dict(job, camera={**job["camera"], **change}))
        for xyz in ([0, True, -1], [0, 1], [0, float("inf"), -1], [float("nan"), 1, 2]):
            bad.append(dict(job, points=job["points"] + [dict(id="later", xyz=xyz)]))
        for task in bad:
            with self.subTest(task=task):
                self.assertIs(run(task)["ok"], False)


if __name__ == "__main__":
    unittest.main()
