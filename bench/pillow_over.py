"""Pillow baseline for equal-size raw RGBA8 layers, bottom first.

Run pillow_over.py WIDTH HEIGHT OUTPUT BASE OVERLAY [OVERLAY ...] [--warm].
The command exclusively creates OUTPUT and emits one CG_RESULT record.
"""

import json
import sys
from time import perf_counter_ns

from PIL import Image


def _read_layer(path, size):
    expected = size[0] * size[1] * 4
    with open(path, "rb") as stream:
        raw = stream.read(expected + 1)
    if len(raw) != expected:
        raise ValueError("Wrong RGBA8 layer length")
    # Read-only image backed by the original bytes, with no colour conversion.
    return Image.frombuffer("RGBA", size, raw, "raw", "RGBA", 0, 1)


def solve(base, overlays):
    image = base
    for layer in overlays:
        image = Image.alpha_composite(image, layer)
    return image


def _block(base, overlays, loops):
    consumed = 0
    t0 = perf_counter_ns()
    for _ in range(loops):
        image = solve(base, overlays)
        consumed += image.getpixel((0, 0))[0]
    elapsed = perf_counter_ns() - t0
    if consumed != loops * image.getpixel((0, 0))[0]:
        raise RuntimeError("Inconsistent pixel within a block")
    return elapsed, image


def _warm(base, overlays):
    _block(base, overlays, 1)
    loops = 1
    while True:
        elapsed = _block(base, overlays, loops)[0]
        if elapsed >= 12_000_000:
            break
        estimate = 16_000_000 * loops // max(1, elapsed)
        loops = max(loops + 1, min(32 * loops, estimate))
    means = []
    for _ in range(9):
        elapsed, image = _block(base, overlays, loops)
        means.append(elapsed / loops)
    return image, dict(warm_ns=means, loops=loops)


def main(argv):
    warm = argv[-1:] == ["--warm"]
    if warm:
        argv = argv[:-1]
    if len(argv) < 5:
        raise SystemExit("Expected WIDTH HEIGHT OUTPUT BASE OVERLAY ... [--warm]")
    width, height, output, base_path, *paths = argv
    size = int(width), int(height)
    if min(size) <= 0:
        raise ValueError("Image dimensions must be positive")
    base = _read_layer(base_path, size)
    overlays = tuple(_read_layer(path, size) for path in paths)
    if warm:
        image, stats = _warm(base, overlays)
    else:
        image, stats = solve(base, overlays), {}
    # Serialize only the last complete result, outside resident measurements.
    with open(output, "xb") as stream:
        stream.write(image.tobytes())
    print("CG_RESULT " + json.dumps(dict(ok=True, **stats), separators=(",", ":"),
                                    allow_nan=False))


if __name__ == "__main__":
    main(sys.argv[1:])
