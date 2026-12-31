"""Focused guards for offline media operations. No bundled media required."""
import os
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import media
from timeline import Scene, read


def chunk(name, payload):
    return name + struct.pack('<I', len(payload)) + payload + b'\0' * (len(payload) % 2)


def mono(data, *, tag=1, trailer=b''):
    fmt = struct.pack('<HHIIHH', tag, 1, 8000, 8000, 1, 8)
    body = b'WAVE' + chunk(b'fmt ', fmt) + chunk(b'data', data) + trailer
    return b'RIFF' + struct.pack('<I', len(body)) + body


class MediaTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='cuegraph-unit-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.srt = self.root / 'original.srt'
        self.wav = self.root / 'original.wav'
        self.srt.write_bytes(b'\xef\xbb\xbf7\r\n00:00:00,999 --> 00:00:01,001\r\nsample')
        self.wav.write_bytes(mono(b'\x80\x80\x81\x80\x80'))
        self.out = self.root / 'out.wav'

    def audio(self, **kwargs):
        job = dict(op='wav', src=self.wav, out=self.out, shift='1samples')
        return media.run(dict(job, **kwargs))

    def test_plan_binding(self):
        scene = Scene(read(ROOT / 'example/scene.json'))
        _, plan = scene.apply(read(ROOT / 'example/edit.json'))
        req = dict(op='srt', src=self.srt, plan=plan, event='thud', out=self.root / 'plan.srt')
        result = media.run(req)
        self.assertEqual(result['measured_ticks'], 500)
        self.assertIn(b'00:00:01,499 --> 00:00:01,501', req['out'].read_bytes())
        self.assertEqual(media.run(dict(req, preview=True, shift='1s'))['code'], 'AMBIGUOUS_MOVE')
        self.assertEqual(media.run(dict(req, preview=True, event='missing'))['code'], 'PLAN_EVENT')

    def test_subtitle_style_and_carry(self):
        self.srt.write_bytes(b' 99:59:59.999 --> 100:00:00,500  X1:2\rbody\r \r'
                             b'4\n00:01:00,000 --> 00:01:02,200\n\xff --> keep this')
        dest = self.root / 'result.srt'
        result = media.run(dict(op='srt', src=self.srt, out=dest, shift='48samples', hz=48000))
        self.assertTrue(result['verified'])
        self.assertEqual(dest.read_bytes(), b' 100:00:00.000 --> 100:00:00,501  X1:2\rbody\r \r'
                                          b'4\n00:01:00,001 --> 00:01:02,201\n\xff --> keep this')

    def test_bad_subtitle_has_no_product(self):
        for data in (b'', b'1\n00:00:60,000 --> 00:01:01,000\nbad',
                     b'1\n00:00:00,000 --> 00:00:00,000\nempty',
                     b'00:00:00,000 --> 00:00:01,000\nline\n00:00:01,000 --> 00:00:02,000\nrow'):
            self.srt.write_bytes(data)
            dest = self.root / 'invalid.srt'
            self.assertFalse(media.run(dict(op='srt', src=self.srt, shift='1ms', out=dest))['ok'])
            self.assertFalse(dest.exists())
            self.assertEqual(self.srt.read_bytes(), data)

    def test_rate_and_preview_guards(self):
        for kwargs, code in [({'hz':44100}, 'SOURCE_RATE_MISMATCH'),
                             ({'shift':'1f'}, 'FPS_REQUIRED'),
                             ({'shift':0.1}, 'EXACT_TIME_REQUIRED'),
                             ({'shift':'1/3s'}, 'OFF_GRID'),
                             ({'channel':1}, 'MEDIA_FIELDS')]:
            self.assertEqual(self.audio(**kwargs)['code'], code)
        self.assertTrue(self.audio(preview=True)['preview'])
        self.assertFalse(self.out.exists())

    def _subset(self, spans, only, shift, **updates):
        def stamp(t):
            return f'00:00:{t//1000:02d},{t%1000:03d}'
        # Deliberately use non-consecutive labels. Selection addresses file order.
        self.srt.write_bytes('\r\n\r\n'.join(
            f'{k*10}\r\n{stamp(a)} --> {stamp(b)}\r\nCue {k}'
            for k, (a, b) in enumerate(spans, 1)).encode())
        return media.run(dict(op='srt', src=self.srt, only=only, shift=f'{shift}ms', **updates))

    def test_range_is_inclusive_and_preview_is_read_only(self):
        spans = [(0, 200), (500, 900), (1000, 2000), (2300, 2600)]
        dest = self.root / 'changed.srt'
        info = self._subset(spans, [2, 3], 300, preview=True, out=dest)
        self.assertEqual((info['min_ms'], info['max_ms']), (-300, 300))
        self.assertFalse(dest.exists())
        result = self._subset(spans, [2, 3], 300, out=dest)
        self.assertEqual((result['measured_ticks'], result['moved_cues']), (300, 2))
        a = self.srt.read_bytes().split(b'\r\n\r\n')
        b = dest.read_bytes().split(b'\r\n\r\n')
        self.assertEqual([i for i in range(4) if a[i] != b[i]], [1, 2])
        self.assertIn(b'00:00:02,300', b[2])

    def test_range_diagnostic_includes_non_adjacent_long_cue(self):
        spans = [(0, 2800), (1000, 1500), (3000, 4500), (5000, 6000)]
        info = self._subset(spans, [3, 3], -201)
        self.assertEqual(info['code'], 'SRT_CONFLICT')
        self.assertEqual((info['left'], info['right'], info['nearest_ms']), (1, 3, -200))
        self.assertEqual((info['min_ms'], info['max_ms']), (-200, 500))
        self.assertTrue(self._subset(spans, [3, 3], -200)['ok'])

    def test_existing_overlap_may_stay_or_shrink(self):
        spans = [(0, 4000), (1000, 2000), (1800, 2900), (5000, 5500)]
        self.assertTrue(self._subset(spans, [2, 3], 100)['ok'])
        self.assertTrue(self._subset(spans, [3, 3], 100)['ok'])
        worse = self._subset(spans, [3, 3], -1)
        self.assertEqual((worse['left'], worse['right'], worse['nearest_ms']), (2, 3, 0))

    def test_range_rejects_bad_indices_and_reversed_order(self):
        for only in ([0, 1], [2, 1], [True, 1], [1, 3], [1], None):
            self.assertEqual(self._subset([(10, 20), (30, 40)], only, 1)['code'], 'SRT_RANGE')
        self.assertEqual(self._subset([(30, 40), (10, 20)], [1, 1], 1)['code'], 'SRT_UNSORTED')

    def test_clearance_against_all_pairs(self):
        # Compare the indexed bound with a slow direct intersection check.
        import random
        rng = random.Random(20261229)
        for _ in range(3000):
            n = rng.randint(2, 12)
            starts = sorted(rng.randrange(24) for _ in range(n))
            ends = [x + rng.randint(1, 16) for x in starts]
            k = rng.randint(1, n - 1)

            def valid(delta):
                if starts[k - 1] + delta > starts[k]:
                    return False
                for i in range(k):
                    for j in range(k, n):
                        was = max(0, min(ends[i], ends[j]) - starts[j])
                        now = max(0, min(ends[i] + delta, ends[j]) - starts[j])
                        if now > was:
                            return False
                return True

            bound, _, _ = media._clearance(starts, ends, 0, k, n)
            self.assertTrue(valid(bound))
            self.assertFalse(valid(bound + 1))

    def test_unsigned_padding_and_metadata(self):
        trailer = chunk(b'LIST', b'INFO' + chunk(b'INAM', b'test\0'))
        self.wav.write_bytes(mono(b'\x80\x80\x81\x80\x80', trailer=trailer))
        self.assertEqual(self.audio()['measured_ticks'], 1)
        self.assertEqual(self.out.read_bytes(), mono(b'\x80\x80\x80\x81\x80', trailer=trailer))

    def test_advance_never_trims_signal(self):
        self.assertEqual(self.audio(shift='-3samples', mode='resize')['code'], 'NON_SILENT_TRIM')
        self.assertEqual(self.audio(shift='-2samples')['measured_ticks'], -2)
        self.assertEqual(self.out.read_bytes(), mono(b'\x81\x80\x80\x80\x80'))
        shorter = self.root / 'shorter.wav'
        self.assertEqual(self.audio(shift='-1samples', out=shorter, mode='resize')['frames_out'], 4)
        self.assertEqual(shorter.read_bytes(), mono(b'\x80\x81\x80\x80'))

    def test_silence_has_no_observable_onset(self):
        self.wav.write_bytes(mono(b'\x80' * 10))
        result = self.audio()
        self.assertTrue(result['verified'])
        self.assertIsNone(result['measured_ticks'])

    def test_bad_riff_and_timed_metadata(self):
        for raw, code in [(mono(b'aa')[:-1], 'WAV_SIZE'),
                          (mono(b'aa', tag=3), 'WAV_PCM_ONLY'),
                          (mono(b'aa', trailer=chunk(b'cue ', bytes(4))), 'WAV_METADATA')]:
            self.wav.write_bytes(raw)
            self.assertEqual(self.audio()['code'], code)
            self.assertFalse(self.out.exists())

    def test_failed_flush_and_failed_readback_leave_no_product(self):
        before = set(self.root.iterdir())
        with patch.object(media.os, 'fsync', side_effect=OSError(28, 'test')):
            self.assertEqual(self.audio()['code'], 'MEDIA_IO')
        with patch.object(media, '_silence', lambda f, pcm, n: f.write(bytes(n * pcm.block))):
            self.assertEqual(self.audio()['code'], 'WAV_ALIGNMENT')
        self.assertEqual(set(self.root.iterdir()), before)
        self.assertEqual(self.wav.read_bytes(), mono(b'\x80\x80\x81\x80\x80'))

    def test_concurrent_destination_wins(self):
        original_fsync = os.fsync

        def other_writer(fd):
            original_fsync(fd)
            self.out.write_bytes(b'other writer')

        with patch.object(media.os, 'fsync', other_writer):
            self.assertEqual(self.audio()['code'], 'OUTPUT_EXISTS')
        self.assertEqual(self.out.read_bytes(), b'other writer')
        self.assertEqual(set(self.root.iterdir()), {self.out, self.wav, self.srt})


if __name__ == '__main__':
    unittest.main()
