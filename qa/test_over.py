"""Functional tests of the raw RGBA8 executable. No timing or image packages."""

import json
from pathlib import Path
from random import Random
import subprocess
from tempfile import TemporaryDirectory
import unittest


BINARY = Path(__file__).resolve().parents[1] / "bin" / "cuegraph-over.exe"


def _nearest(numerator, denominator):
    integer, remainder = divmod(numerator, denominator)
    return integer + (2 * remainder >= denominator)


def _reference(planes):
    """Compute coverage from the uncovered fraction and interpolate from below."""
    result = bytearray(planes[0])
    for plane in planes[1:]:
        for p in range(0, len(result), 4):
            src, dst = plane[p + 3], result[p + 3]
            covered = 255**2 - (255 - src) * (255 - dst)
            if not covered:
                continue
            for k in (p, p + 1, p + 2):
                value = result[k] * covered + (plane[k] - result[k]) * src * 255
                result[k] = _nearest(value, covered)
            result[p + 3] = _nearest(covered, 255)
    return bytes(result)


@unittest.skipUnless(BINARY.is_file(), "Build cuegraph-over.exe first")
class NativeOver(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="cg-over-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "job"
        self.folder.mkdir()

    def invoke(self, *args, success=True):
        command = [str(BINARY), *map(str, args)]
        p = subprocess.run(command, cwd=self.folder, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(p.returncode, 0 if success else 2, (p.stdout, p.stderr))
        self.assertEqual(len(p.stdout.splitlines()), 1)
        result = json.loads(p.stdout)
        self.assertIs(result["ok"], success)
        if not success:
            self.assertTrue(result["code"])
        return result

    def composite(self, width, height, planes, expected=None):
        folder = self.folder / "图层 stack"
        folder.mkdir()
        files = [folder / f"layer {k}.rgba" for k in range(len(planes))]
        for path, raw in zip(files, planes, strict=True):
            self.assertEqual(len(raw), width * height * 4)
            path.write_bytes(raw)
        output = folder / "结果.RGBA"
        result = self.invoke(width, height, output.relative_to(self.folder),
                             *(p.relative_to(self.folder) for p in files))
        self.assertEqual(result["op"], "over")
        self.assertEqual((result["width"], result["height"], result["layers"]),
                         (width, height, len(planes)))
        self.assertEqual(result["bytes"], 4 * width * height)
        self.assertEqual(set(folder.iterdir()), {*files, output})
        for path, raw in zip(files, planes, strict=True):
            self.assertTrue(path.read_bytes() == raw, f"Input changed: {path.name}")
        actual = output.read_bytes()
        if expected is None:
            expected = _reference(planes)
        self.assertEqual(len(actual), len(expected))
        if actual != expected:
            k = next(i for i, (a, e) in enumerate(zip(actual, expected)) if a != e)
            self.fail(f"Pixel {k//4}, channel {'RGBA'[k%4]}: {actual[k]} vs {expected[k]}")

    def test_all_65536_alpha_pairs(self):
        base, top = bytearray(), bytearray()
        for row in range(256):
            for a in range(256):
                # Each column visits every destination alpha. Adjacent pixels
                # use mixed coverage, including a hidden colour in the first.
                b = (row + 73 * a) & 255
                base.extend((0, 255, (17*b + 97*row) & 255, b))
                top.extend((255, 0, (61*a + 3*row) & 255, a))
        self.composite(256, 256, [base, top])

    def test_half_ties_round_up_in_both_vector_and_tail(self):
        # Both weights are 7650, so every channel ends exactly halfway.
        base = bytes((0, 255, 98, 34)) * 9
        top = bytes((1, 254, 101, 30)) * 9
        self.composite(9, 1, [base, top], bytes((1, 255, 100, 60)) * 9)

    def test_one_unit_below_a_quotient_boundary(self):
        # The biased red numerator is 255 * 65023 - 1. Approximating
        # division by a reciprocal can incorrectly round this channel up.
        base = bytes((191, 255, 64, 254)) * 9
        top = bytes((255, 191, 0, 253)) * 9
        self.composite(9, 1, [base, top], bytes((254, 192, 1, 255)) * 9)

    def test_empty_hidden_rgb_survives(self):
        base = bytes((21, 83, 249, 0))
        self.composite(1, 1, [base, bytes((70, 40, 1, 0)), bytes(4)], base)

    def test_opaque_base_all_source_alphas(self):
        base = bytes((255, 62, 0, 255)) * 257
        top = bytes(v for i in range(257) for v in (0, 239, 255, (i + 93) & 255))
        self.composite(257, 1, [base, top])

    def test_empty_base_opaque_replacement_and_sparse_runs(self):
        rng = Random(782)
        base = bytearray(rng.randbytes(65 * 4))
        top = bytearray(rng.randbytes(65 * 4))
        base[3::4] = bytes(32) + bytes([47] * 33)
        top[3::4] = bytes([0, 179, 255, 23] * 8 + [255] * 16 + [0] * 16 + [92])
        self.composite(13, 5, [base, top])

    def test_five_layers_cross_two_tiles_and_round_at_each_step(self):
        rng = Random(58927)
        planes = [rng.randbytes(97 * 43 * 4) for _ in range(5)]
        self.composite(97, 43, planes)

    def test_invalid_shape_and_paths_leave_directory_unchanged(self):
        for name, raw in (("base.rgba", b"base"), ("top.rgba", b"over"),
                          ("short.rgba", b"123"), ("long.rgba", b"12345"),
                          ("bad.png", b"xxxx"), ("old.rgba", b"previous")):
            (self.folder / name).write_bytes(raw)
        (self.root / "outside.rgba").write_bytes(b"xxxx")

        def files():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

        before = files()
        args = (1, 1, "out.rgba", "base.rgba", "top.rgba")
        bad = [args[:-1], args + ("--unknown",)]
        for w, h in ((0, 1), (1, -1), ("1.5", 1), (2**32 + 1, 1), (65536, 65536)):
            bad.append((w, h, *args[2:]))
        for source in ("short.rgba", "long.rgba", "missing.rgba", "bad.png",
                       "../outside.rgba", self.folder / "top.rgba"):
            bad.append((*args[:-1], source))
        for dest in ("old.rgba", "base.rgba", "new.png", "../escape.rgba",
                     self.root / "absolute.rgba", "NUL.rgba", "old.rgba:extra.rgba"):
            bad.append((1, 1, dest, *args[3:]))
        for command in bad:
            with self.subTest(command=command):
                self.invoke(*command, success=False)
                self.assertEqual(files(), before)


if __name__ == "__main__":
    unittest.main()
