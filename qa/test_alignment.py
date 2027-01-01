"""Portable PCM alignment. Every input lives in a temporary workspace."""

from array import array
import json
from pathlib import Path
from random import Random
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "bench"))
import alignment
from check_align import direct
import media
from timeline import Failure


def _pcm(samples):
    data = array("h", samples)
    if sys.byteorder != "little":
        data.byteswap()
    return data.tobytes()


def _clicks(shift=0):
    data = [0] * 97
    for i, peak in ((22, 1200), (31, -3200), (57, 1700), (76, 2800)):
        data[i + shift] = peak
    return data


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory(prefix="cg-align-")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.job = dict(op="align", reference="a.pcm", observed="b.pcm",
                        rate=48000, max_lag=12)
        self.raw("a.pcm", _clicks())
        self.raw("b.pcm", _clicks(5))

    def raw(self, name, data):
        (self.root / name).write_bytes(_pcm(data))

    def wav(self, name, data, *, rate=48000, width=2, channels=1):
        with wave.open(str(self.root / name), "wb") as f:
            f.setparams((channels, width, rate, 0, "NONE", ""))
            f.writeframes(_pcm(data))

    def align(self, **changes):
        result = alignment.run(dict(self.job, **changes), self.root)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        return result

    def invalid(self, code, **changes):
        with self.assertRaises(Failure) as cm:
            self.align(**changes)
        self.assertEqual(cm.exception.record["code"], code)

    def refused(self, code, **changes):
        result = self.align(**changes)
        self.assertIs(result["ok"], False)
        self.assertIsNone(result["lag_samples"])
        self.assertEqual(result["code"], code)
        self.assertNotIn("shift_observed_samples", result)
        self.assertNotIn("polarity", result)
        self.assertTrue(0 <= result["margin"] <= result["score"] <= 1)

    def test_direction_and_both_inclusive_endpoints(self):
        for lag in (-12, -1, 0, 1, 12):
            with self.subTest(lag=lag):
                self.raw("b.pcm", _clicks(lag))
                result = self.align()
                self.assertIs(result["ok"], True)
                self.assertEqual(result["lag_samples"], lag)
                self.assertEqual(result["shift_observed_samples"], -lag)
                self.assertEqual(result["polarity"], 1)
                self.assertEqual(result["score"], 1)

    def test_mixed_formats_and_wav_correction_preview_leave_files_alone(self):
        self.wav("late.WAV", _clicks(5))
        self.wav("base.wave", _clicks())
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        result = self.align(observed="late.WAV")
        self.assertEqual(result, self.align(reference="base.wave", observed="late.WAV"))
        self.assertEqual(result["lag_samples"], 5)
        preview = media.run(dict(op="wav", src=self.root / "late.WAV",
                                 shift=f"{result['shift_observed_samples']}samples"))
        self.assertTrue(preview["ok"], preview)
        self.assertEqual(preview["ticks"], -5)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_inversion_gain_and_dc(self):
        self.raw("a.raw", [23000 + x for x in _clicks()])
        self.raw("b.s16le", [-24000 - 2*x for x in _clicks(-7)])
        result = self.align(reference="a.raw", observed="b.s16le")
        self.assertEqual((result["lag_samples"], result["polarity"]), (-7, -1))
        self.assertEqual(result["score"], 1)

    def test_flat_centre_or_muted_pickup(self):
        self.raw("a.pcm", [0] * 12 + [15000] * 73 + [-3000] * 12)
        self.refused("NO_VARIATION")
        self.raw("a.pcm", _clicks())
        self.raw("b.pcm", [0] * 97)
        self.refused("NO_VARIATION", min_score=0, min_margin=0)

    def test_duplicate_matches_even_with_zero_margin_setting(self):
        period = [17, -90, 44, 133, -231, 71, -256]
        self.raw("a.pcm", period * 14)
        self.raw("b.pcm", period * 14)
        self.refused("AMBIGUOUS_LAG", min_margin=0)

    def test_adjacent_samples_compete(self):
        ramp = list(range(97))
        self.raw("a.pcm", ramp)
        self.raw("b.pcm", ramp)
        self.refused("AMBIGUOUS_LAG", max_lag=1)

    def test_outside_range_and_unrelated(self):
        self.raw("b.pcm", _clicks(13))
        self.refused("WEAK_MATCH")
        rng = Random(9812)
        self.raw("b.pcm", [rng.randint(-15000, 15000) for _ in range(97)])
        self.refused("WEAK_MATCH")

    def test_zero_limit_and_inclusive_thresholds(self):
        result = self.align(observed="a.pcm", max_lag=0, min_score=1, min_margin=1)
        self.assertEqual((result["lag_samples"], result["margin"]), (0, 1))
        self.raw("a.pcm", [1, -1, 1, -1])
        self.raw("b.pcm", [1, 1, -1, -1])
        self.refused("WEAK_MATCH", max_lag=0, min_score=0, min_margin=0)

    def test_exact_decimal_lead_and_slightly_stricter_request(self):
        # All three windows have mean zero and energy 40. The two neighbours
        # each have dot product 36. Mathematically the lead is exactly 1/10.
        pair = [1] + [-1] * 20 + [1] * 20 + [-1]
        self.raw("a.pcm", pair)
        self.raw("b.pcm", pair)
        result = self.align(max_lag=1)
        self.assertEqual(result["lag_samples"], 0)
        self.assertAlmostEqual(result["margin"], .1)
        self.refused("AMBIGUOUS_LAG", max_lag=1, min_margin=.1 + 1e-12)

    def test_exact_decimal_score_and_roundoff_band(self):
        # After centring, the dot product is 11/3 and both energies are 20/3.
        self.raw("a.pcm", [1] * 20 + [0] * 10)
        self.raw("b.pcm", [1] * 17 + [0] * 10 + [1] * 3)
        self.assertEqual(self.align(max_lag=0)["lag_samples"], 0)
        self.assertTrue(self.align(max_lag=0, min_score=.55 + 5e-15)["ok"])
        self.refused("WEAK_MATCH", max_lag=0, min_score=.55 + 1e-12)

    def test_opposite_polarities_can_be_tied(self):
        self.raw("a.pcm", [0, 0, 1, 1, 0])
        self.raw("b.pcm", [0, 1, 1, 0, 0])
        self.refused("AMBIGUOUS_LAG", max_lag=1, min_margin=0)

    def test_tiny_lead_is_not_unique_even_with_zero_margin_setting(self):
        samples = [32000, -32000] * 32769
        self.raw("a.pcm", samples)
        # The two displaced windows each differ by just one PCM code.
        samples[0] -= 1
        samples[-1] += 1
        self.raw("b.pcm", samples)
        result = self.align(max_lag=1, min_margin=0)
        self.assertEqual(result["code"], "AMBIGUOUS_LAG")
        self.assertIsNone(result["lag_samples"])
        self.assertTrue(0 < result["margin"] <= 1e-14)

    def test_nearly_constant_perfect_inversion(self):
        self.raw("a.pcm", [0] + [1] * 4092)
        self.raw("b.pcm", [1] + [0] * 4092)
        result = self.align(max_lag=0, min_score=1)
        self.assertEqual((result["lag_samples"], result["polarity"]), (0, -1))

    def test_invalid_controls_and_local_only_paths(self):
        for value in (False, 0, 1.5, 10**9 + 1):
            self.invalid("RATE", rate=value)
        for value in (-1, True, 0.5, 48):
            self.invalid("ALIGN_WINDOW", max_lag=value)
        for value in (False, -0.1, 1.1, "0.5", float("nan"), float("inf")):
            self.invalid("ALIGN_THRESHOLD", min_score=value)
            self.invalid("ALIGN_THRESHOLD", min_margin=value)
        self.invalid("JOB_FIELDS", out="changed.pcm")
        self.invalid("LOCAL_PATH", reference="../outside.pcm")
        self.invalid("LOCAL_PATH", observed=str(self.root / "b.pcm"))
        self.invalid("INPUT_MISSING", observed="missing.wav")
        self.assertFalse((self.root / "changed.pcm").exists())

    def test_invalid_raw_inputs(self):
        self.raw("other.bin", _clicks())
        self.invalid("ALIGN_FORMAT", reference="other.bin")
        self.raw("a.pcm", [35] * 55)
        self.invalid("ALIGN_LENGTH_MISMATCH")
        for broken in (b"", b"odd"):
            (self.root / "a.pcm").write_bytes(broken)
            self.invalid("ALIGN_LENGTH")
        with (self.root / "a.pcm").open("wb") as f:
            f.truncate((2**20 + 1) * 2)
        self.invalid("ALIGN_LENGTH")

    def test_invalid_wav_inputs(self):
        self.wav("b.wav", _clicks(), rate=44100)
        self.invalid("SOURCE_RATE_MISMATCH", observed="b.wav")
        self.wav("b.wav", _clicks(), width=1)
        self.invalid("ALIGN_PCM16_MONO", observed="b.wav")
        self.wav("b.wav", _clicks() * 2, channels=2)
        self.invalid("ALIGN_PCM16_MONO", observed="b.wav")
        path = self.root / "b.wav"
        path.write_bytes(path.read_bytes()[:-1])
        self.invalid("WAV_SIZE", observed="b.wav")

    def test_fft_and_direct_agree_with_integer_oracle(self):
        rng = Random(47108)
        for n in (63, 64, 97, 256, 347):
            size = n // 6
            for lo, hi in ((-32768, 32767), (32766, 32767), (-32768, -32765)):
                ref = [rng.randint(lo, hi) for _ in range(n)]
                obs = [rng.randint(lo, hi) for _ in range(n)]
                want = direct(ref, obs, size)
                self.raw("a.pcm", ref)
                self.raw("b.pcm", obs)
                with patch.object(alignment, "_DIRECT_PRODUCTS", 0):
                    fft = self.align(max_lag=size)
                self.assertEqual(fft, self.align(max_lag=size))
                self.assertEqual({key: fft[key] for key in want}, want)

    def test_long_odd_length_reversed_quiet_pickup(self):
        rng = Random(4013)
        ref = [rng.randrange(32763, 32768) for _ in range(8191)]
        obs = [0] * 167 + [-x for x in ref[:-167]]
        self.raw("a.pcm", ref)
        self.raw("b.pcm", obs)
        result = self.align(max_lag=300)
        self.assertEqual((result["lag_samples"], result["polarity"]), (167, -1))
        self.assertEqual(result["score"], 1)


if __name__ == "__main__":
    unittest.main()
