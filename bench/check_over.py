"""Harness-only integer RGBA8 oracle. No renderer or Pillow dependency."""

import numpy as np

if __package__:
    from . import plate_cases
else:
    import plate_cases


_BLOCK = 32_768  # Pixels. Only the current block needs wider arithmetic.


def _overlay(dst, src):
    """Apply one straight-alpha overlay and round before the next layer."""
    a = src[:, 3].astype(np.uint32)
    top = 255 * a
    bottom = (255 - a) * dst[:, 3]
    weight = top + bottom
    covered = weight != 0
    dst[:, 3] = (weight + 127) // 255
    # The largest numerator is 255**3 + 32512, safely inside uint32.
    # A masked-out division leaves the original destination colour intact.
    for c in range(3):
        numerator = top * src[:, c] + bottom * dst[:, c] + weight // 2
        np.floor_divide(numerator, weight, where=covered, out=dst[:, c],
                        casting="unsafe")  # The rounded quotient is in 0..255.


def oracle(task) -> bytes:
    """Generate the fixed bottom layer, then consume one raw overlay at a time."""
    count = task["width"] * task["height"]
    raw = iter(plate_cases.layers(task))
    dest = np.frombuffer(next(raw), dtype=np.uint8).reshape(count, 4).copy()
    for layer in raw:
        source = np.frombuffer(layer, dtype=np.uint8).reshape(count, 4)
        for i in range(0, count, _BLOCK):
            _overlay(dest[i:i + _BLOCK], source[i:i + _BLOCK])
        del source, layer
    return dest.tobytes()


def max_errors(expected: bytes, actual: bytes) -> tuple[int, int]:
    """Return maximum absolute stored RGB error and alpha error, in that order."""
    if not expected or len(expected) % 4 or len(expected) != len(actual):
        raise ValueError("Expected equal nonempty RGBA8 buffers")
    e = np.frombuffer(expected, dtype=np.uint8).reshape(-1, 4)
    a = np.frombuffer(actual, dtype=np.uint8).reshape(-1, 4)
    rgb = alpha = 0
    for i in range(0, len(e), _BLOCK):
        diff = np.subtract(e[i:i + _BLOCK], a[i:i + _BLOCK], dtype=np.int16)
        np.abs(diff, out=diff)
        rgb = max(rgb, int(diff[:, :3].max()))
        alpha = max(alpha, int(diff[:, 3].max()))
    return rgb, alpha


def compare(expected: bytes, actual: bytes, overlay_count: int) -> bool:
    """Allow one final RGB code value per overlay. Alpha must match exactly."""
    if type(overlay_count) is not int or overlay_count < 0:
        return False
    if not expected or len(expected) % 4 or len(expected) != len(actual):
        return False
    if expected == actual:
        return True
    rgb, alpha = max_errors(expected, actual)
    return alpha == 0 and rgb <= overlay_count


def check(task, output_path) -> bool:
    """Reject truncated files, trailing data and missing output."""
    size = task["width"] * task["height"] * 4
    try:
        with open(output_path, "rb") as stream:
            actual = stream.read(size + 1)
    except OSError:
        return False
    return len(actual) == size and compare(oracle(task), actual, len(task["layers"]) - 1)
