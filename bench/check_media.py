"""FFmpeg adapter and independent SRT/PCM referee for Protocol 1."""

import io
from pathlib import Path
import re
import struct
import wave

if __package__:
    from . import media_cases
else:
    import media_cases


_PCM = {8: "pcm_u8", 16: "pcm_s16le", 24: "pcm_s24le", 32: "pcm_s32le"}
_STAMP = re.compile(r"([0-9]{2,}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})")


def ffmpeg_args(ffmpeg, task, src, dst) -> list[str]:
    """Build a direct process invocation. The output path must be unused."""
    args = [str(ffmpeg), "-nostdin", "-v", "error", "-n"]
    ticks = task["ticks"]
    if task["op"] == "srt":
        seconds, ms = divmod(abs(ticks), 1000)
        offset = ("-" if ticks < 0 else "") + f"{seconds}.{ms:03}"
        return args + [
            "-copyts", "-f", "srt", "-itsoffset", offset, "-i", str(src),
            "-map", "0:s:0", "-c:s", "copy", "-f", "srt", str(dst),
        ]
    if task["op"] != "wav" or task["mode"] not in ("resize", "fixed"):
        raise ValueError("Unknown media operation or length mode")
    if ticks >= 0:
        filters = [f"adelay={ticks}S:all=1"]
        if task["mode"] == "fixed":
            filters.append(f"atrim=end_sample={task['frames']}")
    else:
        filters = [f"atrim=start_sample={-ticks}", "asetpts=PTS-STARTPTS"]
        if task["mode"] == "fixed":
            filters.append(f"apad=whole_len={task['frames']}")
    return args + [
        "-f", "wav", "-i", str(src), "-map", "0:a:0", "-af", ",".join(filters),
        "-c:a", _PCM[task["bits"]], "-bitexact", "-f", "wav", str(dst),
    ]


def _milliseconds(stamp):
    match = _STAMP.fullmatch(stamp)
    if not match:
        raise ValueError("Malformed SRT timestamp")
    h, m, s, ms = map(int, match.groups())
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def _captions(raw, offset=0):
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    cues = []
    lines = []
    for line in (text + "\n").split("\n"):
        if line.strip(" \t"):
            lines.append(line)
        elif lines:
            number, timing, *body = lines
            start, stop = timing.split(" --> ")
            cues.append((number, _milliseconds(start) + offset,
                         _milliseconds(stop) + offset, body))
            lines = []
    return cues


def _pcm_lengths(path, bits, size):
    # wave rounds bit widths up to bytes and frame counts down to integers.
    # Verify the original declarations without comparing container metadata.
    with path.open("rb") as stream:
        stream.seek(12)
        while True:
            tag, length = struct.unpack("<4sI", stream.read(8))
            if tag == b"data":
                return length == size
            end = stream.tell() + length + (length & 1)
            if tag == b"fmt ":
                fmt = stream.read(min(length, 20))
                if struct.unpack_from("<H", fmt, 14)[0] != bits:
                    return False
                if fmt[:2] == b"\xfe\xff" and struct.unpack_from("<H", fmt, 18)[0] != bits:
                    return False
            stream.seek(end)


def _check_wave(task, path):
    frames = task["frames"]
    channels = task["channels"]
    width = task["bits"] // 8
    stride = channels * width
    shift = task["ticks"]
    size = frames if task["mode"] == "fixed" else frames + shift
    skipped = max(0, -shift)
    lead = max(0, shift)
    copied = min(frames - skipped, size - lead)
    silence = (b"\x80" if width == 1 else b"\x00") * stride

    with wave.open(str(path), "rb") as result:
        if result.getparams()[:5] != (channels, width, task["hz"], size, "NONE"):
            return False
        if not _pcm_lengths(path, task["bits"], size * stride):
            return False
        with wave.open(io.BytesIO(media_cases.impulses(task)), "rb") as source:
            source.setpos(skipped)
            # Check the entire prefix, retained interleaved frames and suffix.
            for count, keep in ((lead, False), (copied, True), (size - lead - copied, False)):
                while count > 0:
                    n = min(count, 65536)
                    expected = source.readframes(n) if keep else silence * n
                    if len(expected) != n * stride or result.readframes(n) != expected:
                        return False
                    count -= n
        return True


def check(task, output_path) -> bool:
    """Verify all cues or PCM frames from the generated input and its shift."""
    try:
        path = Path(output_path)
        if task["op"] == "srt":
            expected = _captions(media_cases.subtitle(task), task["ticks"])
            return _captions(path.read_bytes()) == expected
        return task["op"] == "wav" and _check_wave(task, path)
    except (OSError, ValueError, EOFError, wave.Error, struct.error, RuntimeError):
        return False
