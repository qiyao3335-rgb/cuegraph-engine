"""Feasible translations on exact picture, audio and optional delivery clocks."""
from fractions import Fraction
from math import ceil, floor, gcd, lcm
from timeline import require, exact


def lattice(rates):
    # For reduced a/b periods a common multiple is lcm(a_i) / gcd(b_i).
    periods = [1 / Fraction(rate) for rate in rates]
    if not periods:
        return None
    return Fraction(lcm(*(p.numerator for p in periods)),
                    gcd(*(p.denominator for p in periods)))


def advise(sc, root, requested=None, extra_rates=()):
    """Intersect every window, time-difference and sampling constraint for one root."""
    moved = sc.affected({root: None})
    lower, upper = [], []   # (bound, inclusive, reason)
    clocks = set()
    rules = set()
    require(isinstance(extra_rates, (tuple, list)) and len(extra_rates) <= 16, "RATE_LIST")
    for r in extra_rates:
        rate = exact(r)
        require(rate > 0, "RATE")
        clocks.add(rate)
    last_sound = (ceil(sc.hi * sc.hz) - ceil(sc.tail * sc.hz)) / sc.hz
    for name in moved:
        lower.append((sc.lo - sc.at[name], True, ["window", name]))
        # An anchor with no duration may not be placed at the exclusive end.
        upper.append((sc.hi - sc.end[name], sc.end[name] > sc.at[name], ["window", name]))
        rules.update(sc._rules.get(name, ()))
        kind = sc.events[name]["kind"]
        if kind == "picture":
            clocks.add(sc.fps)
        elif kind == "sound":
            clocks.add(sc.hz)
            require(last_sound >= sc.end[name], "MIX_TAIL_TRUNCATED", id=name)
            upper.append((last_sound - sc.end[name], True, ["mix_tail", name]))
    for i in sorted(rules):
        rule = sc.doc["limits"][i]
        left, right = rule["left"], rule["right"]
        coeff = int(right in moved) - int(left in moved)
        if not coeff:
            continue
        gap = sc.at[right] - sc.at[left]
        for field in ("min", "max"):
            if field in rule:
                side = lower if (field == "min") == (coeff > 0) else upper
                side.append(((sc.time(rule[field]) - gap) / coeff, True,
                             ["limit", left, right, field]))
    lo, _, why_lo = max(lower, key=lambda x: x[0])
    hi, inclusive, why_hi = min(upper, key=lambda x: (x[0], x[1]))
    step = lattice(clocks)
    result = {
        "ok": True, "base": sc.revision, "id": root, "affected": len(moved),
        "min_s": str(lo), "max_s": str(hi), "max_inclusive": inclusive,
        "lower_cause": why_lo, "upper_cause": why_hi,
        "step_s": str(step) if step else None, "zero_excluded": True,
    }
    if step:
        first = ceil(lo / step)
        last = floor(hi / step) if inclusive else ceil(hi / step) - 1
        # Zero is a valid initial position but never a meaningful edit.
        result.update(
            step_frames=str(step * sc.fps), step_samples=str(step * sc.hz),
            legal_moves=max(0, last - first + 1 - int(first <= 0 <= last)),
        )
    if requested is None:
        return result
    goal = sc.time(requested)
    in_range = lo <= goal and (goal < hi or (inclusive and goal == hi))
    fits = not step or (goal / step).denominator == 1
    result.update(requested_s=str(goal), requested_ok=bool(goal and in_range and fits))
    if not result["requested_ok"]:
        result["reason"] = "ZERO_MOVE" if not goal else ("BOUNDS" if not in_range else "OFF_GRID")
    if step:
        point = min(max(floor(goal / step), first), last)
        # Do not suggest moving earlier when asked to move later, or vice versa.
        candidates = (i * step for i in range(point - 2, point + 3)
                      if first <= i <= last and i != 0 and (not goal or i*goal > 0))
        choices = sorted(candidates, key=lambda x: (abs(x - goal), x < 0, x))[:2]
        result["choices"] = [
            {"seconds": str(x), "frames": str(x * sc.fps), "samples": str(x * sc.hz),
             "error_s": str(x - goal)} for x in choices]
        if not choices and goal:
            result["no_move_in_requested_direction"] = True
    # Suggestions never authorize an actual edit. Recheck the selected edit in Scene.apply.
    return result
