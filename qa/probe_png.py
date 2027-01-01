"""Optional independent PNG check. Run python -I -B qa/probe_png.py with Pillow and NumPy."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import zlib

import numpy as np
import PIL
from PIL import Image, PngImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from engine import run


SEED = 27182818
SHOTS = [(1, 1, 2), (9, 1, 3), (2, 11, 5), (17, 13, 16), (31, 19, 9),
         (64, 47, 3), (67, 83, 6), (103, 43, 5), (257, 177, 7),
         (383, 273, 3), (512, 337, 4)]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _decode(codes):
    x = codes / 255.0
    return np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)


# Quantize by searching decoded half-code thresholds. The application instead
# applies the forward transfer function to every output component.
RGB = _decode(np.arange(256, dtype=np.float64))
EDGES = _decode(np.arange(255, dtype=np.float64) + .5)


def _nearest(num, den):
    q, r = np.divmod(num, den)
    return q + (2 * r >= den)


def _references(planes):
    base = planes[0][0]
    h, w, _ = base.shape
    stored = base.astype(np.int64)
    alpha = base[:, :, 3:] / 255.0
    light = RGB[base[:, :, :3]] * alpha
    for pixels, x, y, opacity in planes[1:]:
        sh, sw, _ = pixels.shape
        # Clip in source coordinates and place only surviving samples.
        l, t, r, b = max(0, -x), max(0, -y), min(sw, w-x), min(sh, h-y)
        if l >= r or t >= b:
            continue
        src = pixels[t:b, l:r].astype(np.int64)
        where = np.s_[t+y:b+y, l+x:r+x]
        dst = stored[where]
        a = _nearest(src[:, :, 3:] * opacity, 255)
        weight = 65025 - (255 - dst[:, :, 3:]) * (255 - a)
        dest_rgb = dst[:, :, :3]
        num = dest_rgb * weight + (src[:, :, :3] - dest_rgb) * a * 255
        dest_rgb[:] = np.where(weight > 0, _nearest(num, np.maximum(1, weight)), dest_rgb)
        dst[:, :, 3:] = _nearest(weight, 255)

        # Bottom-to-top premultiplied accumulation at float64 precision.
        # No per-layer quantization of opacity or premultiplied light.
        sa = (src[:, :, 3:] / 255.0) * (opacity / 255.0)
        light[where] = RGB[src[:, :, :3]] * sa + light[where] * (1.0 - sa)
        alpha[where] = sa + alpha[where] * (1.0 - sa)
    straight = np.divide(light, alpha, out=np.zeros_like(light), where=alpha > 0)
    codes = np.searchsorted(EDGES, straight, side="right")
    linear = base.copy()
    linear[:, :, :3] = np.where(alpha > 0, codes, base[:, :, :3])
    linear[:, :, 3:] = np.floor(255 * alpha + .5)
    return {"stored": stored.astype(np.uint8), "linear-srgb": linear}


def _stack(rng, index, w, h, count):
    def pixels(width, height, channels):
        return rng.integers(0, 256, (height, width, channels), dtype=np.uint8)

    if index == 0:
        yield np.zeros((1, 1, 3), dtype=np.uint8), 0, 0, 255
        yield np.array([[[255, 255, 255, 128]]], dtype=np.uint8), 0, 0, 255
        return
    if index == 1:
        base, top = pixels(w, h, 4), pixels(w, h, 4)
        base[0, :3] = [[0, 255, 98, 34], [5, 6, 7, 0], [21, 22, 23, 0]]
        top[0, :3] = [[1, 254, 101, 30], [10, 20, 30, 0], [70, 80, 90, 0]]
        yield base, 0, 0, 255
        yield top, 0, 0, 255
        yield np.array([[[240, 40, 120, 1]]], dtype=np.uint8), 1, 0, 1
        return
    yield pixels(w, h, 3 if index % 3 == 0 else 4), 0, 0, 255
    for i in range(1, count):
        sw = int(rng.integers(1, 2*w + 1))
        sh = int(rng.integers(1, 2*h + 1))
        x = int(rng.integers(1-sw, w))
        y = int(rng.integers(1-sh, h))
        opacity = int(rng.integers(1, 255))
        if i == 1:
            sw, sh, x, y = w+3, h+5, -2, -3
        elif i == 2:
            x, y, opacity = w//2, h//2, 255
        elif i == 3:
            opacity = 128
        elif i == 4:
            x = -sw
        elif i == 5:
            opacity = 0
        yield pixels(sw, sh, 3 if i % 3 == 2 else 4), x, y, opacity


def _chunks(raw):
    require(raw[:8] == b"\x89PNG\r\n\x1a\n", "Invalid PNG signature")
    start, tag = 8, None
    while start < len(raw):
        length, tag = struct.unpack_from(">I4s", raw, start)
        end = start + length + 8
        require(zlib.crc32(raw[start+4:end]) == struct.unpack_from(">I", raw, end)[0],
                "PNG chunk checksum mismatch")
        yield tag, end
        start = end + 4
    require(start == len(raw) and tag == b"IEND", "Invalid PNG ending")


def _sources(folder, stack, counts):
    planes, layers = [], []
    for i, (pixels, x, y, opacity) in enumerate(stack):
        path = folder / f"layer {i}.png"
        info = PngImagePlugin.PngInfo()
        info.add_text("synthetic", "test")
        if i % 2:
            info.add(b"sRGB", b"\x00")
        with path.open("xb") as f:
            Image.fromarray(pixels).save(f, format="PNG", pnginfo=info,
                                         compress_level=(0, 6, 9)[i % 3])
        with Image.open(path) as image:
            counts[image.mode] += 1
            require(image.info.get("srgb") == (0 if i % 2 else None), "Source colour tag mismatch")
            require(image.size == (pixels.shape[1], pixels.shape[0]) and
                    np.array_equal(np.asarray(image), pixels), "Source round-trip mismatch")
            rgba = np.array(image.convert("RGBA"))
        planes.append((rgba, x, y, opacity))
        layers.append(path.name if i == 0 else dict(src=path.name, at=[x, y], opacity8=opacity))
        counts["negative_offsets"] += int(x < 0 or y < 0)
        counts["partial_opacity"] += int(0 < opacity < 255)
        counts["zero_opacity"] += int(opacity == 0)
        counts["srgb_tagged"] += i % 2
    return planes, layers


def _check_output(folder, job, expected, stats):
    mode = job["mode"]
    path = folder / job["out"]
    result = run(job, folder, write=True)
    require(result.get("ok") is True and result.get("written") is True, result)
    raw = path.read_bytes()
    tags = [tag for tag, _ in _chunks(raw)]
    require(tags[0] == b"IHDR" and tags.count(b"sRGB") == 1 and b"IDAT" in tags,
            "Unexpected output chunks")
    height, width = expected.shape[:2]
    with Image.open(path) as image:
        require(image.mode == "RGBA" and image.size == (width, height) and
                image.info.get("srgb") == 0, "Output format or sRGB tag mismatch")
        actual = np.array(image)
    require(result["width"] == width and result["height"] == height and
            result["mode"] == mode and result["layers"] == len(job["layers"]) and
            result["bytes"] == len(raw) and result["png_sha256"] == sha256(raw).hexdigest() and
            result["rgba_sha256"] == sha256(actual.tobytes()).hexdigest(), "Receipt mismatch")
    probes = [actual[y, x].tolist() for x, y in job["probe"]]
    require(probes == result["probe_rgba"], "Probe order or values differ from the written PNG")
    delta = np.abs(actual.astype(np.int16) - expected)
    stats["images"] += 1
    stats["pixels"] += height * width
    stats["probes"] += len(probes)
    stats["max_rgb"] = max(stats["max_rgb"], int(delta[:, :, :3].max()))
    stats["max_alpha"] = max(stats["max_alpha"], int(delta[:, :, 3].max()))
    stats["different_pixels"] += int(np.count_nonzero(np.any(delta, axis=2)))
    if np.any(delta) and "first_difference" not in stats:
        y, x = map(int, np.argwhere(np.any(delta, axis=2))[0])
        stats["first_difference"] = dict(shot=folder.name, xy=[x, y],
                                         expected=expected[y, x].tolist(), actual=actual[y, x].tolist())
    return actual


def _rejections(root):
    source = (root / "0" / "layer 0.png").read_bytes()
    crc_offset = next(i for tag, i in _chunks(source) if tag == b"IDAT")
    damaged = bytearray(source)
    damaged[crc_offset] ^= 1
    with (root / "crc.png").open("xb") as f:
        f.write(damaged)
    gamma = PngImagePlugin.PngInfo()
    gamma.add(b"gAMA", struct.pack(">I", 100000))
    rejected = {"crc": "PNG_CRC"}
    for name, size, options, code in [
        ("wide", (16385, 1), {}, "PNG_SIZE"),
        ("gamma", (3, 2), {"pnginfo": gamma}, "PNG_COLOUR"),
        ("key", (3, 2), {"transparency": (1, 2, 3)}, "PNG_FEATURE"),
    ]:
        with (root / f"{name}.png").open("xb") as f:
            Image.new("RGB", size, (1, 2, 3)).save(f, format="PNG", **options)
        rejected[name] = code
    for key, code in rejected.items():
        job = dict(op="over", out="rejected.png", layers=[
            "0/layer 0.png", dict(src=f"{key}.png", at=[-10, 50], opacity8=0)])
        result = run(job, root, write=True)
        require(result.get("ok") is False and result.get("code") == code
                and not (root / job["out"]).exists(), (key, result))
    return rejected


def main():
    rng = np.random.default_rng(SEED)
    sources = Counter()
    modes = {mode: dict(images=0, pixels=0, probes=0, max_rgb=0, max_alpha=0, different_pixels=0)
             for mode in ("stored", "linear-srgb")}
    sentinels = {}
    with TemporaryDirectory(prefix="cg-png-probe-") as temp:
        root = Path(temp).resolve()
        for i, (w, h, count) in enumerate(SHOTS):
            folder = root / str(i)
            folder.mkdir()
            planes, layers = _sources(folder, _stack(rng, i, w, h, count), sources)
            probes = [[w-1, h-1], [0, 0], [0, h-1], [w-1, 0], [w-1, h-1]]
            probes += rng.integers([0, 0], [w, h], size=(11, 2)).tolist()
            for mode, expected in _references(planes).items():
                job = dict(op="over", mode=mode, layers=layers, probe=probes, out=mode + ".png")
                actual = _check_output(folder, job, expected, modes[mode])
                if i == 0:
                    sentinels[mode] = dict(white_over_black=actual[0, 0].tolist())
                elif i == 1:
                    sentinels[mode].update(half_tie=actual[0, 0].tolist(),
                                           sub_byte_alpha=actual[0, 1].tolist(),
                                           hidden_rgb=actual[0, 2].tolist())
        rejected = _rejections(root)
    return dict(ok=all(m["different_pixels"] == 0 for m in modes.values()), seed=SEED,
                python=sys.version.split()[0], pillow=PIL.__version__, numpy=np.__version__,
                sources=dict(sources), modes=modes, sentinels=sentinels, rejected=rejected,
                max_canvas=list(SHOTS[-1][:2]), max_layers=max(n for _, _, n in SHOTS))


if __name__ == "__main__":
    try:
        report = main()
    except Exception as exc:
        report = dict(ok=False, error=type(exc).__name__, detail=str(exc))
    print(json.dumps(report, allow_nan=False, separators=(",", ":")))
    raise SystemExit(0 if report["ok"] else 1)
