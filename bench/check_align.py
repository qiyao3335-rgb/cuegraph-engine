"""Harness-only checks for sample alignment. Neither runner imports this file."""

from math import sqrt
from operator import index

if __package__:
    from . import alignment_cases
else:
    import alignment_cases


def oracle(task) -> dict:
    """Read the pinned capture design without analyzing or regenerating PCM."""
    key = task["fixture_id"]
    spec = alignment_cases._CAPTURES[key]
    if task != alignment_cases._task(key, spec):
        raise ValueError("Changed fixture parameters invalidate its answer")
    return dict(ok=spec.report, lag_samples=spec.delay if spec.report else None,
                tolerance_samples=0)


def check(task, answer) -> bool:
    """Require explicit JSON booleans, exact integer lags and explicit nulls."""
    expected = oracle(task)
    if not isinstance(answer, dict) or answer.get("ok") is not expected["ok"]:
        return False
    if "lag_samples" not in answer:
        return False
    lag = answer["lag_samples"]
    if expected["ok"]:
        return type(lag) is int and lag == expected["lag_samples"]
    return lag is None


def direct(ref, obs, max_lag, min_score=.55, min_margin=.1) -> dict:
    """Exhaustively check small integer pairs using exact sums per window.

    Use this for diagnostics on new inputs. Protocol 1 is scored by oracle().
    All scores use the same reference window. Invalid windows supply no peak.
    """
    limit = index(max_lag)
    n = len(ref) - 2 * limit
    if limit < 0 or len(obs) != len(ref) or n < 2:
        raise ValueError("Expected equal lengths and at least two usable samples")
    if not (0 <= min_score <= 1 and 0 <= min_margin <= 1):
        raise ValueError("Invalid alignment thresholds")
    x = tuple(map(index, ref[limit:limit + n]))
    y = tuple(map(index, obs))
    sx = sum(x)
    xx = n * sum(a*a for a in x) - sx*sx
    best = second = 0.0
    candidates = 0
    lag = None
    if xx:
        for shift in range(-limit, limit + 1):
            start = limit + shift
            window = y[start:start + n]
            sy = sum(window)
            yy = n * sum(b*b for b in window) - sy*sy
            if not yy:
                continue
            candidates += 1
            xy = n * sum(a*b for a, b in zip(x, window)) - sx*sy
            score = min(1.0, abs(xy) / sqrt(xx * yy))
            if lag is None or score > best:
                second, best, lag = best, score, shift
            elif score > second:
                second = score
    margin = best - second
    ok = (lag is not None and best > 0 and min_score-best <= 1e-14
          and min_margin-margin <= 1e-14 and (candidates == 1 or margin > 1e-14))
    return dict(ok=ok, lag_samples=lag if ok else None, score=best, margin=margin)
