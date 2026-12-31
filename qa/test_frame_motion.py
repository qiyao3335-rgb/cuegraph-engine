"""Continuous framing checks outside the frozen camera benchmark."""

from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from engine import run


def _shot(seconds, *points, near=.25, far=20, left=0):
    return dict(op="frame", duration=seconds, viewport=[1000, 1000],
                insets=[left, 0, 0, 0], points=list(points),
                camera=dict(eye=[0, 0, 0], target=[0, 0, -1], up=[0, 1, 0],
                            fov_y=90, near=near, far=far))


def _examples():
    # Each bound lists the required retreat, the witness and its time.
    # y = 10t - 7t^2 stays below 2 at both ends and reaches 25/7 at 5/7.
    arc = _shot(1.25, dict(id="ball", xyz=[0, 0, -2], v=[0, 10, 0], a=[0, -14, 0]),
                dict(id="rail", xyz=[0, 0, -8], v=[0, 0, -1]))
    yield "arc", arc, (11/7, "ball", "top", 5/7), (10.75, "rail", "far", 1.25)

    # Only the right quarter is safe. With x = 2 + k(t - 1)^2 the
    # right edge requires d >= k at t=0 and the left requires d <= 2 at t=1.
    # For k=2.25 each instant fits separately but no one eye works throughout.
    for k in (1, 2.25):
        sign = dict(id="sign", xyz=[2 + k, 0, -2], v=[-2*k, 0, 0], a=[2*k, 0, 0])
        sidebar = _shot(1.5, sign, left=750)
        yield f"sidebar-{k}", sidebar, (k, "sign", "right", 0), (2, "sign", "left", 1)

    # The tip passes behind the original eye. Its minimum depth is -0.25.
    # The wall reaches depth 5.25 half a second later. Only d=0.75 works.
    clips = _shot(2, dict(id="tip", xyz=[0, 0, -.25], v=[0, 0, 1], a=[0, 0, -1]),
                  dict(id="wall", xyz=[0, 0, -4.125], v=[0, 0, -1.5], a=[0, 0, 1]),
                  near=.5, far=6)
    yield "clip-contact", clips, (.75, "tip", "near", 1), (.75, "wall", "far", 1.5)

    # Face +X with screen right along +Z. The lateral extreme is at 1.25,
    # but the retreat needed for the left edge peaks at t=1 as depth grows.
    pan = _shot(2, dict(id="kite", xyz=[3, 2, -4], v=[1, 0, -5], a=[0, 0, 4]))
    pan["camera"].update(eye=[1, 2, -3], target=[2, 2, -3])
    pan.update(viewport=[1200, 800], insets=[200, 0, 200, 0])
    yield "side-view", pan, (1, "kite", "left", 1), (16, "kite", "far", 2)

    drop = _shot(1, dict(id="weight", xyz=[0, -1, -2], a=[0, -4, 1]))
    yield "acceleration-only", drop, (1.5, "weight", "bottom", 1), (18, "weight", "far", 0)


def _samples(job, steps=2100):
    """Reproject in the two axis-aligned views above, without solving bounds."""
    camera = job["camera"]
    ex, ey, ez = camera["eye"]
    side = camera["target"][0] > ex
    for point in job["points"]:
        v = point.get("v", (0, 0, 0))
        a = point.get("a", (0, 0, 0))
        for index in range(steps + 1):
            t = job["duration"] * index / steps
            x, y, z = (x + speed*t + accel*t*t/2 for x, speed, accel
                       in zip(point["xyz"], v, a))
            if side:
                yield z - ez, y - ey, x - ex
            else:
                yield x - ex, y - ey, ez - z


def _fits(job, samples, distance):
    camera = job["camera"]
    w, h = job["viewport"]
    l, t, r, b = job["insets"]
    focal = h / 2  # All examples have a 90 degree vertical field of view.
    eps = 1e-8
    for x, y, depth in samples:
        z = depth + distance
        if not camera["near"] - eps <= z <= camera["far"] + eps:
            return False
        u, v = w/2 + focal*x/z, h/2 - focal*y/z
        if not (l - eps <= u <= w - r + eps and t - eps <= v <= h - b + eps):
            return False
    return True


class FrameMotion(unittest.TestCase):
    def number(self, value, expected):
        self.assertIn(type(value), (int, float))
        self.assertAlmostEqual(value, expected, delta=1e-7)

    def witness(self, actual, expected):
        self.assertIsInstance(actual, dict)
        self.assertEqual(actual["id"], expected[1])
        self.assertEqual(actual["edge"], expected[2])
        self.number(actual["t"], expected[3])

    def test_hand_bounds_and_witnesses(self):
        for name, job, low, high in _examples():
            with self.subTest(shot=name):
                original = deepcopy(job)
                result = run(job)
                self.assertEqual(job, original)
                self.assertIs(result["ok"], True, result)
                self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
                self.witness(result["limiting"], low)
                self.witness(result["blocking"], high)
                if low[0] > high[0]:
                    for field in ("distance", "max_distance", "eye"):
                        self.assertIsNone(result[field])
                    continue
                self.number(result["distance"], low[0])
                self.number(result["max_distance"], high[0])
                expected_eye = [0, 2, -3] if name == "side-view" else [0, 0, low[0]]
                for value, expected in zip(result["eye"], expected_eye, strict=True):
                    self.number(value, expected)
                samples = list(_samples(job))
                for field in ("distance", "max_distance"):
                    self.assertTrue(_fits(job, samples, result[field]))

    def test_dense_projection_checks_hand_bounds(self):
        for name, job, low, high in _examples():
            with self.subTest(shot=name):
                samples = list(_samples(job))
                feasible = low[0] <= high[0]
                for d in (low[0], high[0]):
                    self.assertEqual(_fits(job, samples, d), feasible)
                self.assertFalse(_fits(job, samples, low[0] - .0001))
                self.assertFalse(_fits(job, samples, high[0] + .0001))
                if name == "arc":
                    self.assertTrue(_fits(job, _samples(job, 1), 0))
                    self.assertFalse(_fits(job, samples, 0))
                if name == "sidebar-2.25":
                    self.assertTrue(_fits(job, _samples(job, 1), low[0]))

    def test_explicit_motion_requires_positive_duration(self):
        for field in ("v", "a"):
            for seconds in (None, 0, -.5, True):
                with self.subTest(field=field, seconds=seconds):
                    job = _shot(seconds, {"id": "pin", "xyz": [0, 0, -2], field: [0, 0, 0]})
                    if seconds is None:
                        del job["duration"]
                    self.assertIs(run(job)["ok"], False)


if __name__ == "__main__":
    unittest.main()
