"""Numerical and input checks for the standalone gain planner."""
import json
import math
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'bin/cuegraph-gain.exe'
MIX = ('3', '-0.5', '0.83', '-6', '0.54', '-9.5', '0.39',
       '-12.2', '0.31', '-18', '0.26', '-24', '0.14')


def reference(tokens):
    goal = float(tokens[0])
    gains = [math.exp(math.log(10) * float(db) / 20) for db in tokens[1::2]]
    bound = math.fsum(g * float(p) for g, p in zip(gains, tokens[2::2], strict=True))
    dbfs = 20 * math.log(bound) / math.log(10) if bound else None
    reduction = max(0.0, goal + dbfs) if dbfs is not None else 0.0
    return dict(ok=True, tracks=len(gains), gains=gains, peak_bound=bound, bound_dbfs=dbfs,
                target_headroom_db=goal, attenuation_db=reduction)


@unittest.skipUnless(BINARY.is_file(), 'Build the gain planner first')
class GainTests(unittest.TestCase):
    def invoke(self, args, code=None):
        r = subprocess.run([str(BINARY), *args], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=10,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(r.returncode, 2 if code else 0)
        self.assertFalse(r.stderr)
        doc = json.loads(r.stdout)
        if code:
            self.assertFalse(doc['ok'])
            self.assertEqual(doc['code'], code)
            return doc
        expected = reference(args)
        self.assertTrue(doc['ok'])
        self.assertEqual(doc['tracks'], expected['tracks'])
        self.assertEqual(len(doc['gains']), expected['tracks'])
        for a, b in zip(doc['gains'], expected['gains'], strict=True):
            self.assertTrue(math.isclose(a, b, rel_tol=1e-10))
        for name in ('peak_bound','bound_dbfs','target_headroom_db','attenuation_db'):
            if expected[name] is None:
                self.assertIsNone(doc[name])
            else:
                self.assertTrue(math.isclose(doc[name], expected[name], rel_tol=1e-10, abs_tol=1e-11))
        return doc

    def test_six_tracks(self):
        result = self.invoke(MIX)
        self.assertGreater(result['attenuation_db'], 0)
        self.assertAlmostEqual(result['peak_bound'] * 10**(-result['attenuation_db'] / 20),
                               10**(-float(MIX[0]) / 20), places=10)

    def test_coincident_unity_peaks(self):
        result = self.invoke(['3', '0','1', '0','1'])
        self.assertEqual(result['peak_bound'], 2)
        self.assertAlmostEqual(result['attenuation_db'], 9.020599913, places=8)

    def test_sufficient_margin_needs_no_boost(self):
        result = self.invoke(['3', '-6','0.8', '-12','0.7'])
        self.assertEqual(result['attenuation_db'], 0)

    def test_silence(self):
        result = self.invoke(['12', '0','0', '-120','0'])
        self.assertIsNone(result['bound_dbfs'])
        self.assertEqual(result['attenuation_db'], 0)

    def test_floor_and_fractional_inputs(self):
        self.invoke(['120', '-120','0.000000001', '-84.725','0.873129352'])

    def test_maximum_tracks(self):
        self.assertEqual(self.invoke(['0'] + ['0','1'] * 64)['peak_bound'], 64)

    def test_shape_errors(self):
        for args in ([], ['0'], ['3','-6'], ['3','-6','0.8','-12']):
            self.invoke(args, 'TRACK_PAIRS')
        self.invoke(['0'] + ['0','1'] * 65, 'TRACK_COUNT')

    def test_ranges_and_numeric_grammar(self):
        for value in ('nan','0.2x','1e-4','-0.1','1.0001','','1.','0.1234567890'):
            error = self.invoke(['3','-6','1','-12',value], 'PEAK')
            self.assertEqual(error['track'], 2)
        for value in ('+1','-120.01','inf'):
            self.invoke(['3',value,'1'], 'FADER_DB')
        for value in ('-1','120.0001'):
            self.invoke([value,'0','1'], 'HEADROOM_DB')


if __name__ == '__main__':
    if not BINARY.is_file():
        raise SystemExit('Build bin/cuegraph-gain.exe first.')
    unittest.main()
