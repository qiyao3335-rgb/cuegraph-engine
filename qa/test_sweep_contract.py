"""Public sweep API tests, with an exact discrete referee for bounded inputs."""

from copy import deepcopy
from fractions import Fraction as F
import json
from pathlib import Path
from random import Random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "bench")]
from engine import run
from collision_cases import cases
from check_sweep import check, oracle


ZERO = (0, 0, 0)


def _jobs():
    return {row["id"]: row["task"] for row in cases()}


def _fractional_jobs():
    rng = Random(46901)
    for _ in range(96):
        p = [rng.randint(-8, 8) / 4 for _ in range(3)]
        v = [rng.randint(-2, 2) / 2 for _ in range(3)]
        job = dict(op="sweep", p=p, v=v, duration=rng.randint(0, 12) / 4, boxes=[])
        if rng.randrange(3):
            job["half"] = [rng.randint(0, 2) / 4 for _ in range(3)]
        for i in range(rng.randint(1, 4)):
            box = {"id": f"box{i}"}
            if rng.randrange(3):
                box["v"] = [rng.randint(-2, 2) / 2 for _ in range(3)]
            aim = rng.randrange(6) / 2
            low = [x + (speed - drift) * aim + rng.randint(-6, 3) / 4
                   for x, speed, drift in zip(p, v, box.get("v", ZERO))]
            box["min"] = low
            box["max"] = [a + rng.randint(0, 8) / 4 for a in low]
            job["boxes"].append(box)
        yield job


def _grid_contact(job):
    """Exact only for _fractional_jobs. No continuous intersection formulas."""
    # Separations are multiples of 1/4. Nonzero relative speeds have
    # magnitude k/2 for k in 1..4. Every contact boundary is therefore
    # a multiple of 1/(2*k), which always lies on the 1/24 second grid.
    # At those instants all world coordinates are multiples of 1/48.
    def at(values, speeds, tick):
        return [int(48 * x) + tick * int(2 * u) for x, u in zip(values, speeds)]

    half = at(job.get("half", ZERO), ZERO, 0)
    winner = None
    for tick in range(int(24 * job["duration"]) + 1):
        center = at(job["p"], job["v"], tick)
        for box in job["boxes"]:
            if winner is not None and box["id"] != winner:
                continue
            lo = at(box["min"], box.get("v", ZERO), tick)
            hi = at(box["max"], box.get("v", ZERO), tick)
            spans = [(p - h, p + h, a, b) for p, h, a, b in zip(center, half, lo, hi)]
            if any(right < a or left > b for left, right, a, b in spans):
                continue
            if winner is None:
                winner = box["id"]
                start = F(tick, 24)
                position = [F(x, 48) for x in center]
                faces = []
                for axis, (left, right, a, b) in zip("xyz", spans):
                    if right == a:
                        faces.append("-" + axis)
                    if left == b:
                        faces.append("+" + axis)
            end = F(tick, 24)
            break
    if winner is None:
        return (None, None, None, None, [])
    return winner, start, end, position, faces


class SweepContract(unittest.TestCase):
    def response(self, task):
        saved = deepcopy(task)
        got = run(task)
        self.assertIs(got["ok"], True, got)
        self.assertEqual(got["op"], "sweep")
        self.assertEqual(task, saved)
        self.assertEqual(json.loads(json.dumps(got, allow_nan=False)), got)
        self.assertIsInstance(got["faces"], list)
        self.assertIs(type(got["initial"]), bool)
        return got

    def number(self, actual, expected):
        self.assertIn(type(actual), (int, float))
        self.assertAlmostEqual(actual, float(expected), delta=1e-5)

    def expect(self, task, label=None, start=None, end=None, position=None, faces=()):
        got = self.response(task)
        self.assertEqual(got["collider"], label)
        self.assertIs(got["initial"], start == 0)
        self.assertCountEqual(got["faces"], faces)
        if label is None:
            for key in ("time", "exit_time", "position"):
                self.assertIsNone(got[key])
        else:
            self.number(got["time"], start)
            self.number(got["exit_time"], end)
            self.assertIsInstance(got["position"], list)
            self.assertEqual(len(got["position"]), 3)
            for value, target in zip(got["position"], position, strict=True):
                self.number(value, target)

    def test_frozen_first_contacts(self):
        for row in cases():
            with self.subTest(case=row["id"]):
                task = row["task"]
                got = self.response(task)
                self.assertTrue(check(task, got), (got, oracle(task)))

    def test_crossing_grazing_and_near_misses(self):
        jobs = _jobs()
        self.expect(jobs["D01"], "pane", F(1, 48), F(801, 38400), [13, 1, 3], ["-x"])
        self.expect(jobs["D02"], "ledge", 1, 2, [1, 5, 2], ["-x", "+y"])
        self.expect(jobs["D05"])
        self.expect(jobs["D06"], "backdrop", 1.25, 1.25, [.5, 4, 3.5], ["+z"])
        self.expect(jobs["D08"], "cube", 1, 1, [1, 3, 2], ["-x", "-y", "-z"])
        self.expect(jobs["D16"])  # Each axis overlaps, but at different times.

    def test_initial_interior_leaving_and_matching_velocities(self):
        jobs = _jobs()
        self.expect(jobs["D03"], "curtain", 0, F(2, 7), [-4, 2, 6])
        self.expect(jobs["D07"], "plate", 0, 0, [1, -2, 4], ["-y"])
        self.expect(jobs["D11"], "lift", 1.5, 1.75, [0, 6, 1], ["+y"])
        self.expect(jobs["D13"])
        self.expect(jobs["D14"], "carriage", 0, 1.5, [2, 2, 3])

    def test_tie_uses_first_input_including_its_exit_and_faces(self):
        job = _jobs()["D17"]
        self.expect(job, "wing", 2, F(8, 3), [3, 2, 0], ["-x", "-z"])
        job["boxes"].reverse()
        self.expect(job, "arch", 2, F(7, 3), [3, 2, 0], ["-x"])

    def test_half_extents_and_world_center(self):
        box = dict(id="rig", min=[3, 0, 11], max=[5, 3, 12], v=[2, 0, 0])
        job = dict(op="sweep", p=[-4, 2, 9], v=[5, -1, 0], duration=4, boxes=[box])
        self.expect(job)
        self.expect(dict(job, half=[1, .5, 2]), "rig", 2, 2.5, [6, 0, 9], ["-x", "-z"])

    def test_zero_duration_zero_volume_and_default_velocity(self):
        point = dict(id="pin", min=[1, 0, 2], max=[1, 0, 2])
        job = dict(op="sweep", p=[0, 0, 2], v=[2, 0, 0], duration=1, boxes=[point])
        faces = ["-x", "+x", "-y", "+y", "-z", "+z"]
        self.expect(job, "pin", .5, .5, [1, 0, 2], faces)
        self.expect(dict(job, duration=0))
        self.expect(dict(job, p=[1, 0, 2], duration=0), "pin", 0, 0, [1, 0, 2], faces)

    def test_common_translation_and_velocity_preserve_contact(self):
        def add(a, b):
            return [x + y for x, y in zip(a, b)]

        for name, job in _jobs().items():
            base = self.response(job)
            for delta, boost in (([13, -8, 3], ZERO), (ZERO, [-3, 4, 5])):
                with self.subTest(case=name, translation=delta, velocity=boost):
                    other = deepcopy(job)
                    other["p"] = add(job["p"], delta)
                    other["v"] = add(job["v"], boost)
                    for box in other["boxes"]:
                        box["min"] = add(box["min"], delta)
                        box["max"] = add(box["max"], delta)
                        box["v"] = add(box["v"], boost)
                    position = None
                    if base["collider"] is not None:
                        position = add(other["p"], [u * base["time"] for u in other["v"]])
                    self.expect(other, base["collider"], base["time"], base["exit_time"],
                                position, base["faces"])

    def test_seeded_fractional_scenes_on_exact_grid(self):
        outcomes = set()
        for i, job in enumerate(_fractional_jobs()):
            expected = _grid_contact(job)
            outcomes.add("miss" if expected[0] is None else "initial" if expected[1] == 0 else "later")
            with self.subTest(index=i, task=job):
                self.expect(job, *expected)
        self.assertEqual(outcomes, {"initial", "later", "miss"})

    def test_reject_invalid_fields_even_after_an_initial_hit(self):
        task = _jobs()["D03"]
        box = task["boxes"][0]
        invalid = [
            dict(task, boxes=[box, deepcopy(box)]),
            dict(task, extra=0), dict(task, duration=True), dict(task, duration=-1),
            dict(task, p=[False, 0, 0]), dict(task, v=[0, True, 0]),
            dict(task, half=[0, 0, False]), dict(task, half=[0, -.25, 0]),
        ]
        for change in (dict(extra=0), dict(min=[False, 0, 0]), dict(max=[2, True, 1]),
                       dict(v=[0, 0, False]), dict(id=True)):
            later = dict(id="later", min=[0, 0, 0], max=[2, 2, 2])
            invalid.append(dict(task, boxes=[box, {**later, **change}]))
        for job in invalid:
            with self.subTest(task=job):
                self.assertIs(run(job)["ok"], False)


if __name__ == "__main__":
    unittest.main()
