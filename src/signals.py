"""Time alignment from measured samples, independent of the proposed edit.

Keep the reference interval fixed for all candidate shifts, so a candidate
can never win by hiding difficult frames beyond the end of the signal.
"""
from math import isfinite
from timeline import require


def _rows(sequence):
    require(isinstance(sequence, (tuple, list)) and 0 < len(sequence) <= 100000,
            "SIGNAL_LENGTH")
    rows = []
    for row in sequence:
        if type(row) in (int, float):
            row = (row,)
        require(isinstance(row, (tuple, list, bytes)) and 0 < len(row) <= 4096,
                "SIGNAL_SHAPE")
        require(not rows or len(row) == len(rows[0]), "SIGNAL_SHAPE")
        require(not rows or isinstance(row,bytes) == isinstance(rows[0],bytes), "SIGNAL_SHAPE")
        if not isinstance(row, bytes):
            require(all(type(x) in (int, float) and abs(x) <= 1e15 and isfinite(x)
                        for x in row), "SIGNAL_VALUE")
            row = tuple(row)
        rows.append(row)
    return rows


def _pair(pair):
    require(isinstance(pair, (list, tuple)) and len(pair) == 2
            and all(type(x) is int for x in pair), "SIGNAL_RANGE")
    return pair


def lag(reference, observed, search, window=None, expected=None, max_mae=None,
        min_margin=0):
    a, b = _rows(reference), _rows(observed)
    width = len(a[0])
    require(width == len(b[0]), "SIGNAL_SHAPE")
    lo, hi = _pair(search)
    require(lo < hi and hi - lo <= 4096, "SIGNAL_SEARCH")
    start, end = _pair(window) if window is not None else (
        max(0, -lo), min(len(a), len(b) - hi))
    require(0 <= start < end <= len(a) and end - start >= 3
            and 0 <= start + lo and end + hi <= len(b), "SIGNAL_WINDOW")
    require(expected is None or type(expected) is int, "EXPECTED_TICKS")
    require(type(min_margin) in (int, float) and isfinite(min_margin) and min_margin >= 0,
            "INVALID_MARGIN")
    if max_mae is not None:
        require(type(max_mae) in (int, float) and isfinite(max_mae) and max_mae >= 0,
                "INVALID_TOLERANCE")
    count = width * (end - start)
    require(count * (hi - lo + 1) <= 50000000, "SIGNAL_WORK_LIMIT")
    require(any(a[i] != a[start] for i in range(start + 1, end)), "STATIC_REFERENCE")
    require(any(b[i] != b[start+lo] for i in range(start + lo + 1, end + hi)),
            "STATIC_OBSERVATION")
    scores = {}
    for k in range(lo, hi + 1):
        scores[k] = sum(abs(x - y) for i in range(start, end)
                        for x, y in zip(a[i], b[i + k])) / count
    best, runner_up = sorted(scores, key=scores.get)[:2]
    # Variation outside the winning window is not evidence inside that window.
    require(any(b[i] != b[start+best] for i in range(start+best+1, end+best)),
            "STATIC_OBSERVATION")
    margin = scores[runner_up] - scores[best]
    result = dict(ok=True, op="lag", measured_ticks=best, mae=scores[best],
                  runner_up=runner_up, margin=margin, unshifted_mae=scores.get(0),
                  frames=end-start, features=width, candidates=len(scores))
    if margin <= min_margin:
        result.update(ok=False, code="AMBIGUOUS_LAG", measured_ticks=None)
    elif max_mae is not None and scores[best] > max_mae:
        result.update(ok=False, code="SIGNAL_MISMATCH")
    elif expected is not None and best != expected:
        result.update(ok=False, code="WRONG_DELAY", expected_ticks=expected)
    return result


def run(job):
    require(set(job) <= {"op", "reference", "observed", "window", "search", "expected",
                         "max_mae", "min_margin"} and
            {"reference","observed","search"} <= set(job), "LAG_FIELDS")
    return lag(**{k: v for k, v in job.items() if k != "op"})
