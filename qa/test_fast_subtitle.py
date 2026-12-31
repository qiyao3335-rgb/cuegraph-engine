"""Correctness checks for the compiled SRT process. No benchmark or FFmpeg run."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import random
import subprocess
import unittest

if __package__:
    from .match_ffmpeg import CUES, _subtitles
else:
    from match_ffmpeg import CUES, _subtitles


ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "bin" / "cuegraph-fast.exe"
ONE = b"1\n00:00:00,000 --> 00:00:01,000\nsample\n"


def _time(ms, width, sep):
    hours, rem = divmod(ms, 3600000)
    minutes, rem = divmod(rem, 60000)
    seconds, ms = divmod(rem, 1000)
    return f"{hours:0{width}d}:{minutes:02d}:{seconds:02d}{sep}{ms:03d}".encode("ascii")


@unittest.skipUnless(os.name == "nt" and EXE.is_file(), "Requires the compiled Windows CLI")
class FastSubtitleTests(unittest.TestCase):
    def invoke(self, source, ticks, expected=None, count=1, *, existing=False,
               same=False, code=None):
        with TemporaryDirectory(prefix="cg-srt-", dir=ROOT / "qa") as folder:
            work = Path(folder)
            src = work / "in.srt"
            out = src if same else work / "out.srt"
            src.write_bytes(source)
            if existing:
                out.write_bytes(b"keep this prior file")
            run = subprocess.run([str(EXE), "srt", src.name, out.name, str(ticks)],
                                 cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 stdin=subprocess.DEVNULL, timeout=20,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(src.read_bytes(), source)
            self.assertEqual(run.returncode, 2 if expected is None else 0,
                             (run.stdout[:512], run.stderr[:512]))
            result = json.loads(run.stdout or run.stderr)
            if expected is None:
                self.assertFalse(result["ok"])
                self.assertTrue(result["code"])
                if code:
                    self.assertEqual(result["code"], code)
                if existing:
                    self.assertEqual(out.read_bytes(), b"keep this prior file")
                elif not same:
                    self.assertFalse(out.exists())
            else:
                self.assertTrue(result["ok"])
                self.assertTrue(result["verified"])
                self.assertEqual(result["measured_ticks"], ticks)
                self.assertEqual(result["cues"], count)
                self.assertEqual(result["moved_cues"], count)
                self.assertEqual(out.read_bytes(), expected)
            self.assertTrue(set(work.iterdir()) <= {src, out}, "Unexpected staging file")
            return result

    def test_same_240_cue_input_as_ffmpeg_comparison(self):
        self.invoke(_subtitles(), 500, _subtitles(500), CUES)

    def test_bom_mixed_line_endings_and_passthrough(self):
        prefix = b"\xef\xbb\xbf  007\t\r\n\t"
        middle = (" X1:3 X2:5\r未改动 --> 保留\n1234\n"
                  "00:00:00,555 --> text\r\n \t\r").encode("utf8")
        suffix = b"\tannotation \n\xff\x80\xfc --> \tbinary-compatible text"
        source = (prefix + b"0:59:59.999-->1:00:00,200" + middle +
                  b"99:59:59,999 \t-->\t 100:00:00.999" + suffix)
        expected = (prefix + b"1:00:00.000-->1:00:00,201" + middle +
                    b"100:00:00,000 \t-->\t 100:00:01.000" + suffix)
        self.invoke(source, 1, expected, 2)

    def test_negative_shift_keeps_width_and_zero_boundary(self):
        self.invoke(b"100:00:00,001-->100:00:00.002\rA\n\n0:00:00.002-->0:00:00,003\nZ",
                    -2, b"099:59:59,999-->100:00:00.000\rA\n\n0:00:00.000-->0:00:00,001\nZ",
                    2)

    def test_hours_and_signed_limits(self):
        high = b"999999999:59:59,997 --> 999999999:59:59,998\nA"
        self.invoke(high, 1, b"999999999:59:59,998 --> 999999999:59:59,999\nA")
        self.invoke(high, 2, code="SRT_OVERFLOW")
        self.invoke(ONE, -1, code="SRT_NEGATIVE")
        self.invoke(ONE, 0)
        for ticks in (-(2 ** 63), 2 ** 63 - 1, -(2 ** 63) - 1, 2 ** 63):
            with self.subTest(ticks=ticks):
                self.invoke(ONE, ticks)

    def test_only_timing_rows_are_modified(self):
        text = b"00:55:00,111 is dialogue\n0:00:00.002 --> just text\n\t00123\t\n"
        self.invoke(ONE + text, 250,
                    b"1\n00:00:00,250 --> 00:00:01,250\nsample\n" + text)

    def test_random_legal_timestamps_against_integer_oracle(self):
        rng = random.Random(20261229)
        ticks = 3600125
        before, after = [], []
        for i in range(400):
            h = rng.randrange(1, 10)
            start = rng.randrange(10**h - 1) * 3600000 + rng.randrange(3600000)
            stop = start + rng.randrange(1, 60000)
            sep1 = rng.choice(".,")
            sep2 = rng.choice(".,")
            arrow = rng.choice([b" --> ", b"-->", b" \t-->\t"])
            newline = rng.choice([b"\r", b"\n", b"\r\n"])
            index = str(i * 2 + 1).encode() + newline if i % 2 else b""
            caption = f"Cue {i}  字幕  {i % 10} --> {i + 1}".encode()
            for target, delta in ((before, 0), (after, ticks)):
                target.append(index + _time(start + delta, h, sep1) + arrow +
                              _time(stop + delta, h, sep2) + b" X1:33" + newline +
                              caption + newline * 2)
        self.invoke(b"".join(before), ticks, b"".join(after), len(before))

    def test_reject_malformed_and_incomplete_input(self):
        invalid = [
            (b"", None), (b" \t\r\n\n", "SRT_EMPTY"), (ONE + b"\0", "SRT_FORMAT"),
            (b"7\n\n", "SRT_INCOMPLETE"),
            (b"00:00:00,000 --> 00:00:00,002", "SRT_INCOMPLETE"),
            (ONE + b"00:00:02,123 --> 00:00:03,004\nB", "SRT_SEPARATOR"),
            (ONE + b"\n2\n", "SRT_INCOMPLETE"),
            (b"0:00:00.000-->0:00:00.000\nA", "SRT_INTERVAL"),
            (b"0:00:00.002-->0:00:00.001\nA", "SRT_INTERVAL"),
        ]
        for field in (b"-1:00:00,111", b"00:60:00,111", b"00:59:60,111",
                      b"00:00:00,11", b"00:00:00,1111", b"1234567890:00:00,111",
                      b"00:00:00;111", b"00::00:00,111", b"00:00:00,a23"):
            invalid.append((field + b" --> 00:00:01,000\nA", "SRT_TIMING"))
        for data, code in invalid:
            with self.subTest(data=data):
                self.invoke(data, 1, code=code)

    def test_late_failure_does_not_publish_a_partial_file(self):
        self.invoke(_subtitles() + b"241\n0:00:00,500-->0:00:00,100\nbad",
                    1, code="SRT_INTERVAL")

    def test_no_overwrite_or_self_replacement(self):
        self.invoke(ONE, 1, existing=True)
        self.invoke(ONE, 1, same=True)


if __name__ == "__main__":
    unittest.main()
