"""Unscored frame checks against explicit world corners and hand calculations."""

from copy import deepcopy
from fractions import Fraction
from itertools import product
import json
from pathlib import Path
from random import Random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from engine import run


def _shot(*points, duration=0, left=0):
    return dict(op="frame", points=list(points), duration=duration, viewport=[1000, 1000],
                insets=[left, 0, 0, 0], camera=dict(eye=[0, 0, 0], target=[0, 0, -1],
                                                  fov_y=90, near=.25, far=20))


def _expand(job):
    """An exact input for the original point API, without evaluating any planes."""
    rows = []
    for item in job["points"]:
        if "half" not in item:
            rows.append(item)
            continue
        point = item.copy()
        half = point.pop("half")
        for signs in product("-+", repeat=3):
            xyz = [str(Fraction(str(x)) + (1 if s == "+" else -1)*Fraction(str(h)))
                   for x, h, s in zip(point["xyz"], half, signs)]
            rows.append(dict(point, id=item["id"] + ":" + "".join(signs), xyz=xyz))
    return dict(job, points=rows)


def _shots():
    rng = Random(12771)
    def triple(n):
        return [rng.randint(-n, n)/4 for _ in range(3)]

    for i in range(72):
        duration = rng.choice([.5, 1, 2]) if i % 3 else 0
        points = []
        for j in range(1 + i % 4):
            item = dict(id=f"box{j}", xyz=triple(22),
                        half=[abs(x) for x in triple(7)])
            if duration:
                item.update(v=triple(8), a=triple(16))
            points.append(item)
        if i % 5 == 0:
            points.append(dict(id="pin", xyz=triple(10)))
        job = _shot(*points, duration=duration)
        f, up = rng.choice([([0, 0, -1], [0, 1, 0]), ([0, 1, 0], [1, 0, 0]),
                            ([1, -2, -3], [0, 0, 1]), ([-2, 1, -1], [3, 2, 1])])
        eye = triple(6)
        job["camera"].update(eye=eye, target=[x+y for x, y in zip(eye, f)], up=up,
                             fov_y=rng.choice([35, 64, 90, 115]), far=rng.choice([8, 30, 100]))
        job["insets"] = rng.choice([[0, 0, 0, 0], [50, 120, 120, 60],
                                     [500, 0, 0, 0], [0, 0, 640, 0], [0, 700, 0, 0]])
        yield job


class FrameBoxes(unittest.TestCase):
    def equivalent(self, job):
        saved = deepcopy(job)
        result = run(job)
        self.assertIs(result["ok"], True, result)
        self.assertEqual(job, saved)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        expanded = _expand(job)
        full = run(expanded)
        self.assertIs(full["ok"], True, full)
        for key in ("distance", "max_distance", "eye", "reason",
                    "minimum_needed", "maximum_allowed"):
            self.assertEqual(result.get(key), full.get(key), key)
        # A tie can name a different corner. Check the reported corner itself
        # against the original point operation, including the time of contact.
        corners = {p["id"]: p for p in expanded["points"]}
        for key in ("limiting", "blocking"):
            source = result[key]
            if source is None:
                self.assertIsNone(full[key])
                continue
            name = source["id"]
            if "corner" in source:
                name += ":" + source["corner"]
            alone = run(dict(expanded, points=[corners[name]]))
            self.assertEqual(alone[key], dict(id=name, edge=source["edge"], t=source["t"]))
            bound = "distance" if key == "limiting" else "max_distance"
            diagnostic = "minimum_needed" if key == "limiting" else "maximum_allowed"
            if key == "limiting" or full.get("reason") != "FIXED_EDGE":
                self.assertEqual(alone.get(diagnostic, alone[bound]), full.get(diagnostic, full[bound]))
        return result

    def test_72_static_and_accelerating_box_scenes(self):
        outcomes = set()
        for i, job in enumerate(_shots()):
            with self.subTest(index=i):
                outcomes.add(self.equivalent(job).get("reason", "fits"))
        self.assertEqual(outcomes, {"fits", "FIXED_EDGE", "BOUNDS_DISJOINT"})

    def test_projection_is_of_center_but_witness_is_on_surface(self):
        job = _shot(dict(id="crate", xyz=[4, 2, -2], half=[1, 1, "1/2"]))
        result = self.equivalent(dict(job, explain=True))
        self.assertEqual((result["distance"], result["max_distance"]), (3.5, 17.5))
        self.assertEqual(result["limiting"], dict(id="crate", edge="right", t=0, corner="+-+"))
        self.assertEqual(result["blocking"], dict(id="crate", edge="far", t=0, corner="---"))
        center = result["projections"][0]
        self.assertEqual((center["kind"], center["depth"]), ("center", 5.5))
        self.assertAlmostEqual(center["uv"][0], 500 + 2000/5.5)
        self.assertAlmostEqual(center["uv"][1], 500 - 1000/5.5)

    def test_acceleration_peak_is_inside_shot(self):
        box = dict(id="ball", xyz=[0, 0, -2], half=[.5, 1, .25], v=[0, 8, 0], a=[0, -16, 0])
        result = self.equivalent(dict(_shot(box, duration=1), explain=True))
        self.assertEqual(result["distance"], 1.25)
        self.assertEqual(result["limiting"], dict(id="ball", edge="top", t=.5, corner="-++"))
        self.assertEqual(result["projections"], result["end_projections"])
        self.assertEqual(result["end_projections"][0]["kind"], "center")

    def test_sidebar_constrains_both_ends_and_can_leave_one_position(self):
        # The right and left edges give 5/4 + width <= d <= 15/4 - 2*width.
        for width, low, high in ((.5, 1.75, 2.75), (.75, 2, 2.25),
                                 ("5/6", 25/12, 25/12), (1, 2.25, 1.75)):
            box = dict(id="sign", xyz=[3, 0, -2], half=[width, .25, .25])
            result = self.equivalent(_shot(box, left=750))
            self.assertEqual(result["limiting"]["corner"], "+-+")
            self.assertEqual(result["blocking"]["corner"], "---")
            if low <= high:
                self.assertEqual((result["distance"], result["max_distance"]), (low, high))
            else:
                self.assertIsNone(result["distance"])
                self.assertEqual((result["minimum_needed"], result["maximum_allowed"]), (low, high))
        fixed = self.equivalent(_shot(dict(id="bar", xyz=[.5, 0, -2], half=[1, 0, 0]), left=500))
        self.assertEqual(fixed["reason"], "FIXED_EDGE")
        self.assertEqual(fixed["blocking"], dict(id="bar", edge="left", t=0, corner="---"))

    def test_zero_extent_and_legacy_point_schema(self):
        point = dict(id="pin", xyz=[4, 0, -2])
        result = self.equivalent(dict(_shot(point), explain=True))
        self.assertEqual(result["limiting"], dict(id="pin", edge="right", t=0))
        self.assertEqual(result["projections"], [dict(id="pin", uv=[1000, 500], depth=4)])
        zero = self.equivalent(_shot(dict(point, half=[0, 0, 0])))
        self.assertEqual(zero["distance"], result["distance"])
        self.assertEqual(zero["max_distance"], result["max_distance"])

    def test_bad_half_even_after_impossible_point(self):
        miss = dict(id="miss", xyz=[-1, 0, -2])
        for half in ([1, 0, -1], [True, 1, 1], [0, 0], [1, 2, 3, 4],
                     [0, 1, float("nan")], [0, float("inf"), 0], None, "1"):
            with self.subTest(half=half):
                job = _shot(miss, dict(id="bad", xyz=[0, 0, 0], half=half), left=500)
                self.assertIs(run(job)["ok"], False)


if __name__ == "__main__":
    unittest.main()
