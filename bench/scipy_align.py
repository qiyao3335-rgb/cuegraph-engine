"""SciPy baseline for two raw little-endian mono PCM16 streams.

Run scipy_align.py REF OBS RATE MAX_LAG MIN_SCORE MIN_MARGIN [--warm].
Positive lag means OBS arrived late. The only prepared inputs are decoded
float64 arrays and scalars. Every solve recomputes the full score curve.
"""

import json
import sys
from time import perf_counter_ns

import numpy as np
from scipy.signal import correlate


def _read_pcm(path):
    with open(path, "rb") as stream:
        return np.frombuffer(stream.read(), dtype="<i2").astype(np.float64)


def _window_sums(values, width):
    prefix = np.empty(values.size + 1, dtype=np.float64)
    prefix[0] = 0
    np.cumsum(values, out=prefix[1:])
    return prefix[width:] - prefix[:-width]


def _flat():
    return dict(ok=False, lag_samples=None, score=0.0, margin=0.0)


def solve(reference, observed, max_lag, min_score=.55, min_margin=.1):
    """Compute absolute normalized correlations of all complete windows."""
    length = reference.size - 2 * max_lag
    x = reference[max_lag:max_lag + length]
    # Shift by an integer before removing the remaining fractional mean.
    # This keeps the large terms exact for PCM16 at the benchmark lengths.
    x = x - np.rint(x.mean())
    residual = x.sum()
    xx = np.einsum("i,i->", x, x) - residual * residual / length
    if xx <= 0 or observed.min() == observed.max():
        return _flat()

    sy = _window_sums(observed, length)
    syy = _window_sums(observed * observed, length)
    # For each window choose integer k nearest its mean. Subtract the
    # integral part of the DC energy first, then the small residual term.
    # Directly computing syy - sy**2 / length loses weak variation at high DC.
    k = np.rint(sy / length)
    rem = sy - length * k
    yy = (syy - k * (sy + rem)) - rem * rem / length
    valid = yy > 0
    if not valid.any():
        return _flat()

    # 'valid' starts at observed[0], which is lag -max_lag relative to x.
    xy = correlate(observed, x, mode="valid", method="auto")
    xy -= (residual / length) * sy
    scores = np.zeros_like(xy)
    np.divide(np.abs(xy), np.sqrt(xx * yy), where=valid, out=scores)
    np.minimum(scores, 1.0, out=scores)
    peak = int(scores.argmax())
    if not valid[peak]:  # All valid correlations happened to be zero.
        peak = int(valid.argmax())
    best = float(scores[peak])
    scores[peak] = 0.0
    margin = best - float(scores.max())
    eps = 1e-14
    ok = (best > 0 and min_score-best <= eps and min_margin-margin <= eps
          and (margin > eps or np.count_nonzero(valid) == 1))
    return dict(ok=ok, lag_samples=peak - max_lag if ok else None,
                score=best, margin=margin)


def _block(args, loops):
    consumed = 0
    t0 = perf_counter_ns()
    for _ in range(loops):
        result = solve(*args)
        consumed += result["lag_samples"] if result["ok"] else args[2] + 1
    elapsed = perf_counter_ns() - t0
    value = result["lag_samples"] if result["ok"] else args[2] + 1
    if consumed != loops * value:
        raise RuntimeError("Inconsistent alignment within a block")
    return elapsed, result


def _warm(args):
    # Exercise imports and the chosen SciPy method before calibration.
    _block(args, 1)
    loops = 1
    while True:
        elapsed, _ = _block(args, loops)
        if elapsed >= 12_000_000:
            break
        estimate = 16_000_000 * loops // max(1, elapsed)
        loops = max(loops + 1, min(32 * loops, estimate))
    means = []
    previous = None
    for _ in range(9):
        elapsed, result = _block(args, loops)
        if previous is not None and previous != result:
            raise RuntimeError("Inconsistent alignment across blocks")
        previous = result
        means.append(elapsed / loops)
    return dict(result, warm_ns=means, loops=loops)


def main(argv):
    warm = argv[-1:] == ["--warm"]
    if warm:
        argv = argv[:-1]
    if len(argv) != 6:
        raise SystemExit("Expected REF OBS RATE MAX_LAG MIN_SCORE MIN_MARGIN [--warm]")
    ref_path, obs_path, rate, limit, score, margin = argv
    rate, limit, score, margin = int(rate), int(limit), float(score), float(margin)
    if rate <= 0 or limit < 0 or not (0 <= score <= 1 and 0 <= margin <= 1):
        raise ValueError("Invalid sampling or scoring parameters")
    ref, obs = _read_pcm(ref_path), _read_pcm(obs_path)
    if ref.size != obs.size or ref.size - 2 * limit < 2:
        raise ValueError("Expected equal lengths and at least two usable samples")
    args = (ref, obs, limit, score, margin)
    result = _warm(args) if warm else solve(*args)
    print("CG_RESULT " + json.dumps(result, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    main(sys.argv[1:])
