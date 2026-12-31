"""Functional tests for the native WAV CLI. No timing runs or private inputs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import io
import json
import struct
import subprocess
import unittest
import wave

if __package__:
    from .match_ffmpeg import _audio, DELAY
else:
    from match_ffmpeg import _audio, DELAY

BINARY = Path(__file__).resolve().parents[1] / 'bin/cuegraph-fast.exe'
RATE = 48000


def _chunk(tag, raw, pad=b'\0'):
    return tag + struct.pack('<I', len(raw)) + raw + (pad if len(raw) & 1 else b'')


def _riff(pcm, *, bits=16, channels=2, extensible=False, tag=1,
          prefix=b'', trailing=b'', pad=b'\0'):
    block = channels * (bits // 8)
    fmt = struct.pack('<HHIIHH', 0xfffe if extensible else tag, channels, RATE,
                      block * RATE, block, bits)
    if extensible:
        fmt += struct.pack('<HHI', 22, bits, (1 << channels) - 1)
        fmt += bytes.fromhex('0100000000001000800000aa00389b71')
    body = b'WAVE' + prefix + _chunk(b'fmt ', fmt) + _chunk(b'data', pcm, pad) + trailing
    return b'RIFF' + struct.pack('<I', len(body)) + body


@unittest.skipUnless(BINARY.is_file(), 'Build the Windows native executable first')
class FastWaveTests(unittest.TestCase):
    def _cli(self, data, ticks, mode, expected=None, code=None, destination='fresh'):
        with TemporaryDirectory(prefix='cg-wave-') as path:
            root = Path(path)
            src = root / 'in.wav'
            target = src if destination == 'self' else root / 'out.wav'
            src.write_bytes(data)
            if destination == 'existing':
                target.write_bytes(b'previous')
            before = set(root.iterdir())
            result = subprocess.run(
                [str(BINARY), 'wav', src.name, target.name, str(ticks), mode],
                cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                timeout=15, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self.assertEqual(src.read_bytes(), data)
            self.assertEqual(result.returncode, 0 if expected is not None else 2)
            reply = json.loads(result.stdout)
            if expected is None:
                self.assertIs(reply['ok'], False)
                self.assertTrue(reply['code'])
                if code:
                    self.assertEqual(reply['code'], code)
                if destination == 'existing':
                    self.assertEqual(target.read_bytes(), b'previous')
                self.assertEqual(set(root.iterdir()), before)
                return reply

            self.assertIs(reply['ok'], True)
            self.assertEqual(set(root.iterdir()), before | {target})
            actual = target.read_bytes()
            self.assertEqual(len(actual), len(expected))
            self.assertTrue(actual == expected, 'WAV header, metadata, PCM or padding differ')
            # Decode independently, with a fresh handle for the published product.
            with wave.open(io.BytesIO(data), 'rb') as original, wave.open(str(target), 'rb') as output:
                self.assertEqual(original.getparams()[:3], output.getparams()[:3])
                self.assertEqual(reply['hz'], original.getframerate())
                self.assertEqual(reply['channels'], original.getnchannels())
                self.assertEqual(reply['frames_in'], original.getnframes())
                self.assertEqual(reply['frames_out'], output.getnframes())
                self.assertEqual(output.getnframes() - original.getnframes(),
                                 ticks if mode == 'resize' else 0)
            return reply

    def test_same_nonmusical_input_as_ffmpeg_comparison(self):
        original, expected_pcm = _audio()
        reply = self._cli(original, DELAY, 'resize', _riff(expected_pcm))
        self.assertEqual(reply['measured_ticks'], DELAY)
        self._cli(original, DELAY, 'fixed', code='NON_SILENT_TRIM')

    def test_unsigned_8bit_odd_fixed_with_long_header_and_trailer(self):
        options = dict(bits=8, channels=1, prefix=_chunk(b'JUNK', b'x' * 321),
                       trailing=_chunk(b'LIST', b'INFO' + _chunk(b'INAM', b'Check\0')),
                       pad=b'\x5a')
        raw = b'\x80\x80\x81\x80\x80'
        reply = self._cli(_riff(raw, **options), 2, 'fixed',
                          _riff(b'\x80\x80' + raw[:-2], **options))
        self.assertEqual(reply['measured_ticks'], 2)

    def test_final_unpadded_8bit_is_accepted_and_resize_updates_padding(self):
        before = _riff(b'\x80\x81\x80', channels=1, bits=8, pad=b'')
        after = _riff(b'\x80\x80\x81\x80', channels=1, bits=8)
        reply = self._cli(before, 1, 'resize', after)
        self.assertEqual(reply['measured_ticks'], 1)
        reply = self._cli(after, -1, 'resize', _riff(b'\x80\x81\x80', channels=1, bits=8))
        self.assertEqual(reply['measured_ticks'], -1)

    def test_six_channel_packed_24bit_last_channel_only(self):
        fmt = dict(bits=24, channels=6, extensible=True)
        raw = bytearray(18 * 11)
        raw[2 * 18 + 17] = 37
        raw[-3] = 9
        original = _riff(bytes(raw), **fmt)
        reply = self._cli(original, -2, 'resize', _riff(bytes(raw[36:]), **fmt))
        self.assertEqual(reply['measured_ticks'], -2)
        self._cli(original, -3, 'resize', code='NON_SILENT_TRIM')

    def test_32bit_advance_with_new_silent_tail(self):
        raw = bytes(24) + struct.pack('<iiii', 123, -7, -200, 3)
        reply = self._cli(_riff(raw, bits=32), -3, 'fixed', _riff(raw[24:] + bytes(24), bits=32))
        self.assertEqual(reply['measured_ticks'], -3)

    def test_all_silent_has_no_measured_delay(self):
        original = _riff(bytes(4096))
        reply = self._cli(original, 100, 'fixed', original)
        self.assertIsNone(reply['measured_ticks'])

    def test_unknown_or_timed_chunks_do_not_publish(self):
        self._cli(_riff(bytes(32), bits=32, tag=3), 1, 'fixed')
        self._cli(_riff(bytes(32), trailing=_chunk(b'cue ', bytes(4))), 1, 'fixed')

    def test_invalid_length_or_shift_do_not_publish(self):
        valid = _riff(bytes(32))
        self._cli(valid[:-1], 1, 'resize')
        self._cli(_riff(bytes(31)), 1, 'resize')
        self._cli(valid, 8, 'fixed')
        self._cli(valid, -8, 'resize')
        self._cli(valid, 0, 'fixed')

    def test_silence_expansion_guard_before_writing(self):
        # Do not send this job to a pre-guard binary. Four bytes per frame.
        self.assertTrue(b'WAV_GROWTH_LIMIT' in BINARY.read_bytes(),
                        'Rebuild the native binary with the expansion guard')
        self._cli(_riff(bytes(32)), 32000001, 'resize', code='WAV_GROWTH_LIMIT')

    def test_protect_existing_paths(self):
        valid = _riff(bytes(32))
        self._cli(valid, 1, 'resize', destination='self')
        self._cli(valid, 1, 'resize', destination='existing')

    def test_windowed_pcm_and_silence_crossing_packed_frames(self):
        # 18-byte interleaved frames straddle 1 MiB window boundaries.
        fmt = dict(bits=24, channels=6, extensible=True)
        empty = bytes(18 * 60201)
        raw = empty + bytes(17) + b'\x7f' + empty
        source = _riff(raw, **fmt)
        reply = self._cli(source, -60201, 'resize', _riff(raw[len(empty):], **fmt))
        self.assertEqual(reply['measured_ticks'], -60201)
        self._cli(source, -60202, 'resize', code='NON_SILENT_TRIM')
        self._cli(source, 60202, 'fixed', code='NON_SILENT_TRIM')
        self._cli(source, 60201, 'fixed', _riff(empty+raw[:-len(empty)], **fmt))

    def test_windowed_all_silent_large_metadata_and_trailer(self):
        # Packed unsigned silence and a large opaque trailer must both survive.
        options = dict(bits=8, channels=1, trailing=_chunk(b'JUNK', b'x' * 1048591))
        pcm = b'\x80' * 2097161
        result = self._cli(_riff(pcm, **options), 7, 'resize',
                           _riff(pcm+b'\x80'*7, **options))
        self.assertIsNone(result['measured_ticks'])


if __name__ == '__main__':
    if not BINARY.is_file():
        raise SystemExit('Build bin/cuegraph-fast.exe before running the native tests.')
    unittest.main()
