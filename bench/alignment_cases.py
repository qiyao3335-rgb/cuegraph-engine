"""Deterministic nonmusical test signals for two mono PCM capture paths.

Both recordings have N samples on one clock at the stated rate in Hz. There
is no drift, resampling or fractional delay. A positive d means the observed
path arrives later, so compare reference[i] with observed[i+d]. Take the
same reference interval [L, N-L) at every integer d in [-L, L], L=max_lag.

Use absolute Pearson correlation, subtracting each window's own mean.
Discard zero-variance windows. A match needs a score of at least 0.55 and
a lead of at least 0.10 over every other shift, including adjacent samples.
This deliberately declines broad peaks even with a known injected delay.
An accepted lag must be exact. A refusal has ok=false and lag_samples=null.

The harness alone calls fixture(task). Give each runner the same pair of
mono PCM16 files under neutral names and the four numeric task parameters.
Keep fixture_id, names, generation settings and the answer out of requests.
The answers below follow the capture design, independent of either runner.
"""

from array import array
from itertools import accumulate
from random import Random
from typing import NamedTuple


class _Capture(NamedTuple):
    name: str
    rate: int
    samples: int
    limit: int
    delay: int | None   # Injected direct path, if any. May be unreportable.
    report: bool
    shape: str = "noise"
    gain: float = 1.0
    dc: tuple[int, int] = (0, 0)
    noise: tuple[int, int] = (0, 0)  # Independent uniform noise bounds in PCM units
    echo: tuple[int, float] = (0, 0.0)  # Extra samples and gain relative to direct
    smooth: int = 1


_CAPTURES = {
    "S01": _Capture("Isolated sync clicks", 8000, 1600, 160, 37, True, "clicks"),
    "S02": _Capture("Early clap pickup", 16000, 9631, 736, -219, True, "burst",
                    gain=0.4, noise=(80, 150)),
    "S03": _Capture("Simultaneous feeds", 44100, 22050, 882, 0, True,
                    gain=0.72, noise=(650, 400)),
    "S04": _Capture("Muted second recorder", 48000, 24000, 1200, None, False, "muted"),
    "S05": _Capture("Quiet one-sample lead", 48000, 4913, 96, -1, True,
                    gain=0.05, dc=(0, 15000), noise=(0, 30)),
    "S06": _Capture("Reversed polarity with DC", 22050, 15247, 1111, 638, True,
                    gain=-0.69, dc=(9300, -8800), noise=(70, 150)),
    "S07": _Capture("Overloaded preamp", 44100, 46233, 2205, -1074, True,
                    gain=8.0, noise=(400, 1000)),
    "S08": _Capture("Buried shared signal", 16000, 32000, 2000, -853, False,
                    gain=0.5, noise=(2200, 9400)),
    "S09": _Capture("Noisy field pair", 16000, 32000, 2000, 931, True,
                    noise=(2200, 9400)),
    "S10": _Capture("Weaker wall reflection", 32000, 34789, 1024, 173, True,
                    echo=(517, 0.64), noise=(0, 300)),
    "S11": _Capture("Two equal arrivals", 32000, 34789, 1024, -231, False,
                    echo=(701, 1.0)),
    "S12": _Capture("Partial recorder dropout", 48000, 72000, 4800, -1119, True,
                    "dropout", noise=(600, 750)),
    "S13": _Capture("Filtered early boundary", 48000, 19044, 4800, -4800, True,
                    smooth=5),
    "S14": _Capture("Late search boundary", 8000, 8351, 800, 800, True,
                    noise=(250, 400)),
    "S15": _Capture("Unrelated rooms", 44100, 44100, 4410, None, False, "unrelated"),
    "S16": _Capture("Broad low-pass peak", 48000, 19044, 4800, -67, False,
                    smooth=32),
    "S17": _Capture("Flat reference between edits", 22050, 15247, 1111, None,
                    False, "flat"),
    "S18": _Capture("Repeating machine cycle", 16000, 20479, 832, 131, False, "cycle"),
    "S19": _Capture("Outside search interval", 8000, 8351, 800, 801, False),
    "S20": _Capture("Eight-second preroll", 48000, 384000, 48000, 30673, True,
                    gain=0.8, noise=(1000, 1300)),
}


def _task(key, spec):
    return dict(fixture_id=key, rate=spec.rate, max_lag=spec.limit,
                min_score=0.55, min_margin=0.10)


def cases() -> list[dict]:
    """Return fresh JSON-compatible descriptors, in stable S01..S20 order."""
    return [dict(id=key, name=spec.name, task=_task(key, spec))
            for key, spec in _CAPTURES.items()]


def _source(spec, count, start, rng):
    """Generate a shared physical source with enough pre-roll and tail."""
    if spec.shape in ("clicks", "burst"):
        data = [0] * count
        if spec.shape == "clicks":
            for at, peak in ((283, 13700), (714, -23100), (1081, 8400)):
                data[start + at:start + at + 3] = [peak, -peak // 3, peak // 8]
        else:
            # A brief random impact with a diminishing tail.
            for i in range(1400):
                data[start + 3100 + i] = rng.randint(-14, 14) * (1400 - i)
        return data
    if spec.shape == "cycle":
        period = [rng.randint(-8000, 8000) for _ in range(137)]
        return (period * (count // len(period) + 1))[:count]
    width = spec.smooth
    data = [rng.randint(-8000, 8000) for _ in range(count + width - 1)]
    if width == 1:
        return data
    sums = list(accumulate(data, initial=0))
    return [(sums[i + width] - sums[i]) // width for i in range(count)]


def _record(values, dc, noise, rng):
    return array("h", (max(-32768, min(32767, round(x) + dc +
                                        (rng.randint(-noise, noise) if noise else 0)))
                       for x in values))


def fixture(task: dict) -> tuple[array, array, dict]:
    """Return native int16 reference, observed and a private scoring record."""
    key = task["fixture_id"]
    spec = _CAPTURES[key]
    if task != _task(key, spec):
        raise ValueError("Changed fixture parameters invalidate its answer")
    source_rng, ref_rng, obs_rng = (Random(f"{key}/{s}") for s in ("src", "ref", "obs"))
    n, limit = spec.samples, spec.limit
    delay = spec.delay or 0
    extra, strength = spec.echo
    # Sample the extended source at independent path positions. No cyclic
    # roll or artificial padding edge can reveal the delay.
    start = max(0, delay + extra)
    source = _source(spec, n + start + max(0, -delay), start, source_rng)
    ref = _record(source[start:start+n], spec.dc[0], spec.noise[0], ref_rng)
    if spec.shape == "muted":
        obs = array("h", [0]) * n
    elif spec.shape in ("unrelated", "flat"):
        obs = array("h", (obs_rng.randint(-8000, 8000) for _ in range(n)))
        if spec.shape == "flat":
            # Both full files vary, but the allowed reference has no timing cue.
            ref[limit:n-limit] = array("h", [6200]) * (n - 2 * limit)
    else:
        first = start - delay
        pickup = (spec.gain * (source[j] + strength * source[j - extra])
                  for j in range(first, first + n))
        obs = _record(pickup, spec.dc[1], spec.noise[1], obs_rng)
        if spec.shape == "dropout":
            obs[n//3:2*n//3] = array("h", [0]) * (2*n//3 - n//3)

    answer = dict(ok=spec.report, lag_samples=spec.delay if spec.report else None,
                  tolerance_samples=0)
    return ref, obs, answer
