"""Independent referee for the closed-interval collision benchmark."""

from fractions import Fraction
from math import isfinite


def _rational(number):
    # Interpret the serialized decimal, including at the tolerance boundary.
    return Fraction(str(number)) if isinstance(number, float) else Fraction(number)


def _first_contact(task):
    """Check each face-crossing instant in world coordinates."""
    duration = _rational(task["duration"])
    best = None
    for order, box in enumerate(task["boxes"]):
        axes = [
            tuple(map(_rational, row))
            for row in zip(task["p"], task["v"], box["min"], box["max"],
                           box["v"], strict=True)
        ]
        # A first touch must be present initially or lie on a moving face.
        # Parallel faces need no roots. The other axes can still reach them.
        times = {Fraction(0), duration}
        for start, speed, lo, hi, drift in axes:
            if speed != drift:
                for edge in (lo, hi):
                    times.add((edge - start) / (speed - drift))
        for t in times:
            if 0 <= t <= duration and all(
                lo + drift*t <= start + speed*t <= hi + drift*t
                for start, speed, lo, hi, drift in axes
            ):
                candidate = (t, order, box["id"])
                if best is None or candidate < best:
                    best = candidate
    return best


def oracle(task) -> dict:
    """Return a JSON-compatible expected result for one sealed task."""
    hit = _first_contact(task)
    if hit is None:
        return {"collider": None, "time": None}
    return {"collider": hit[2], "time": float(hit[0])}


def check(task, answer) -> bool:
    """Compare the two required fields. Ignore timing and diagnostic fields."""
    if not isinstance(answer, dict) or not {"collider", "time"} <= answer.keys():
        return False
    if answer.get("ok", True) is not True:
        return False
    hit = _first_contact(task)
    label, time = answer["collider"], answer["time"]
    if hit is None:
        return label is None and time is None
    if type(label) is not str or label != hit[2] or type(time) not in (int, float):
        return False
    if isinstance(time, float) and not isfinite(time):
        return False
    return abs(_rational(time) - hit[0]) <= Fraction(1, 100_000)
