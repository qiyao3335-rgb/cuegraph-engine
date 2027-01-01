"""Read-only alignment of equal-length, same-clock mono PCM16 recordings.

For lag d compare reference[i] with observed[i+d]. Positive means late.
Search every complete placement of one fixed central reference window.
"""

from array import array
from cmath import rect
from math import pi, sqrt
from operator import mul
import sys

from files import local
from timeline import Failure, require


_MAX_SAMPLES = 1 << 20
_DIRECT_PRODUCTS = 1_000_000
# Scores live in [0, 1]. A decimal cutoff can land just above the computed
# difference between two binary64 scores, for example 0.1 versus 1 - 0.9.
_SCORE_TOLERANCE = 1e-14


def _read(root, name, rate, field):
    path = local(root, name)
    require(path.is_file(), "INPUT_MISSING", field=field)
    suffix = path.suffix.lower()
    with path.open("rb") as stream:
        if suffix in (".wav", ".wave"):
            from media import _parse
            pcm = _parse(stream)
            require(pcm.channels == 1 and pcm.bits == 16, "ALIGN_PCM16_MONO", field=field)
            require(pcm.hz == rate, "SOURCE_RATE_MISMATCH", field=field,
                    expected=rate, actual=pcm.hz)
            stream.seek(pcm.offset)
            size = pcm.size
        else:
            require(suffix in (".pcm", ".raw", ".s16le"), "ALIGN_FORMAT", field=field)
            size = stream.seek(0, 2)
            stream.seek(0)
        require(0 < size <= 2 * _MAX_SAMPLES and size % 2 == 0,
                "ALIGN_LENGTH", field=field, max_samples=_MAX_SAMPLES)
        data = stream.read(size)
        require(len(data) == size, "ALIGN_TRUNCATED", field=field)
    samples = array("h", data)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def _fft(data, inverse=False):
    """In-place radix-2 transform. The caller divides inverse results by N."""
    n = len(data)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            data[i], data[j] = data[j], data[i]
    half = 1
    while half < n:
        angle = (pi if inverse else -pi) / half
        # Evaluate each distinct angle once per stage, avoiding accumulated
        # phase error from multiplying by the same rotation many times.
        roots = [rect(1, angle * k) for k in range(half)]
        for base in range(0, n, half * 2):
            i, j = base, base + half
            for root in roots:
                a, b = data[i], data[j] * root
                data[i], data[j] = a + b, a - b
                i += 1
                j += 1
        del roots
        half *= 2


def _fft_dots(x, y, cx, cy):
    """Dot products of integer-centred x with each complete window of y."""
    width = len(x)
    size = 1 << (len(y) - 1).bit_length()
    # Just over a power of two, use the smaller transform and repair the
    # short wrap. Bound the extra work by four products per transform bin.
    half = size // 2
    tail = len(y) - half
    if width <= half and tail < width and tail * (tail + 1) <= 8 * half:
        size = half
    data = [complex(a - cx, b - cy) for a, b in zip(x, y)]
    data.extend(complex(0, b - cy) for b in y[width:size])
    data.extend([0j] * (size - len(y)))
    _fft(data)
    for k in range(size // 2 + 1):
        a, b = data[k], data[-k].conjugate()
        # X=(a+b)/2, Y=(a-b)/(2i). Correlation uses conjugate(X) * Y.
        product = (a + b).conjugate() * (a - b) * (-0.25j)
        data[k], data[-k] = product, product.conjugate()
    _fft(data, inverse=True)
    for j in range(len(y) - width + 1):
        dot = round(data[j].real / size)
        wrapped = j + width - size
        if wrapped > 0:
            dot += sum((x[width-wrapped+i] - cx) * (y[size+i] - y[i])
                       for i in range(wrapped))
        yield dot


def _energy(samples, total):
    return len(samples) * sum(map(mul, samples, samples)) - total * total


def _candidate(j, cross, xx, yy):
    score = min(1.0, abs(cross) / sqrt(xx * yy))
    return score, j, 1 if cross >= 0 else -1


def _peaks(x, y):
    """Rank all valid windows and recheck FFT finalists with exact PCM sums."""
    m = len(x)
    count = len(y) - m + 1
    sx = sum(x)
    xx = _energy(x, sx)
    if not xx or min(y) == max(y):
        return []
    fast = m * count > _DIRECT_PRODUCTS
    if fast:
        cx, cy = round(sx / m), round(sum(y) / len(y))
        dots = _fft_dots(x, y, cx, cy)
    else:
        cx = cy = 0
        dots = (sum(map(mul, x, y[j:j+m])) for j in range(count))
    first = y[:m]
    sy, syy = sum(first), sum(map(mul, first, first))
    del first
    best = second = None
    for j, dot in enumerate(dots):
        if j:
            old, new = y[j-1], y[j+m-1]
            sy += new - old
            syy += (new - old) * (new + old)
        yy = m * syy - sy * sy
        if not yy:
            continue
        cross = m * dot - (sx - m * cx) * (sy - m * cy)
        row = _candidate(j, cross, xx, yy)
        if best is None or row[0] > best[0]:
            second, best = best, row
        elif second is None or row[0] > second[0]:
            second = row
    finalists = [row for row in (best, second) if row is not None]
    if fast:
        for k, (_, j, _) in enumerate(finalists):
            window = y[j:j+m]
            sy = sum(window)
            cross = m * sum(map(mul, x, window)) - sx * sy
            finalists[k] = _candidate(j, cross, xx, _energy(window, sy))
        finalists.sort(key=lambda row: -row[0])
    return finalists


def _match(reference, observed, rate, limit, min_score, min_margin):
    n = len(reference)
    require(len(observed) == n, "ALIGN_LENGTH_MISMATCH",
            reference=n, observed=len(observed))
    require(n - 2 * limit >= 2, "ALIGN_WINDOW", samples=n, max_lag=limit)
    peaks = _peaks(reference[limit:n-limit], observed)
    score = peaks[0][0] if peaks else 0.0
    second = peaks[1][0] if len(peaks) > 1 else 0.0
    margin = score - second
    result = dict(ok=False, op="align", rate=rate, lag_samples=None,
                  score=score, margin=margin)
    if not peaks:
        result["code"] = "NO_VARIATION"
    elif score == 0 or min_score - score > _SCORE_TOLERANCE:
        result["code"] = "WEAK_MATCH"
    elif ((len(peaks) > 1 and margin <= _SCORE_TOLERANCE)
          or min_margin - margin > _SCORE_TOLERANCE):
        result["code"] = "AMBIGUOUS_LAG"
    else:
        _, start, polarity = peaks[0]
        lag = start - limit
        result.update(ok=True, lag_samples=lag, polarity=polarity,
                      shift_observed_samples=-lag)
    return result


def run(job, root):
    """Measure two local files. No edit or signal correction is performed."""
    required = {"op", "reference", "observed", "rate", "max_lag"}
    require(isinstance(job, dict) and job.get("op") == "align" and
            required <= set(job) <= required | {"min_score", "min_margin"}, "JOB_FIELDS")
    rate, limit = job["rate"], job["max_lag"]
    require(type(rate) is int and 1 <= rate <= 10**9, "RATE")
    require(type(limit) is int and limit >= 0, "ALIGN_WINDOW")
    minimum, margin = job.get("min_score", .55), job.get("min_margin", .10)
    for field, value in (("min_score", minimum), ("min_margin", margin)):
        require(type(value) in (float, int) and 0 <= value <= 1,
                "ALIGN_THRESHOLD", field=field)
    try:
        ref = _read(root, job["reference"], rate, "reference")
        obs = _read(root, job["observed"], rate, "observed")
    except OSError as exc:
        raise Failure("IO", errno=exc.errno) from exc
    return _match(ref, obs, rate, limit, minimum, margin)
