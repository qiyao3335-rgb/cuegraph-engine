"""Same-file process comparison on Windows. No external footage or recordings.

Run python -B qa/match_ffmpeg.py --label original for the portable edition.
Use --fast for the native executable and a separate report. Labels are immutable.
Every timed process must consume one real input and deliver a usable file.
External readback and fixture generation run outside both timing windows.
"""
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import argparse
import hashlib
import io
import json
import platform
import re
import shutil
import struct
import subprocess
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / 'evidence/match-ffmpeg.json'
FAST_REPORT = ROOT / 'evidence/match-ffmpeg-fast.json'
BINARY = ROOT / 'bin/cuegraph-fast.exe'
KEYS = ('elapsed_ms', 'cpu_ms', 'cpu_cycles', 'peak_working_set_bytes',
        'peak_commit_bytes', 'read_bytes', 'write_bytes')
STAMP = re.compile(rb'[0-9]{2}:[0-9]{2}:[0-9]{2},[0-9]{3}')
DELAY = 24000
CUES = 240
HZ = 48000


def _stamp(ms):
    seconds, fraction = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    return f'{minutes // 60:02}:{minutes % 60:02}:{seconds:02},{fraction:03}'


def _subtitles(delay=0, index=0, cues=CUES):
    rows = []
    for n in range(cues):
        start = n * 3600 + (n * 139) % 350 + delay
        end = start + 2200 + (n * 71) % 450
        rows.append(f'{n+1}\n{_stamp(start)} --> {_stamp(end)}\n'
                    f'镜头 {index+1:02d}-{n+1:03d}  检查转场\nCue {n+1:03d}  Take {index+1:02d}\n\n')
    return ''.join(rows).encode('utf8')


def _audio(index=0, copies=1):
    # Three seconds of non-musical marker impulses. Distinct channels, live tail.
    pcm = bytearray(3 * HZ * 4)
    for i in range(84):
        frame = 90 + index * 11 + i * 1661 + (i * 113) % 193
        struct.pack_into('<h', pcm, frame * 4, 300 + i * 17)
        struct.pack_into('<h', pcm, (frame + 83) * 4 + 2, -900 - i * 13)
    struct.pack_into('<hh', pcm, len(pcm) - 4, 20, -20)
    if copies > 1:
        pcm *= copies
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as f:
        f.setparams((2, 2, HZ, 0, 'NONE', 'not compressed'))
        f.writeframes(pcm)
    return buf.getvalue(), bytes(DELAY * 4) + pcm


def _inspect(op, output, original, expected):
    if op == 'srt':
        actual = output.read_bytes()
        marks = STAMP.findall(actual)
        def payload(b):
            return STAMP.sub(b'#', b.removeprefix(b'\xef\xbb\xbf').replace(b'\r\n', b'\n')).rstrip(b'\n')
        return dict(timestamps=len(marks), timing_exact=marks == STAMP.findall(expected),
                    cues_and_text_exact=payload(actual) == payload(original),
                    non_time_bytes_preserved=STAMP.sub(b'#', actual) == STAMP.sub(b'#', original),
                    file_bytes=output.stat().st_size)
    with wave.open(str(output), 'rb') as f:
        fmt = f.getparams()
        pcm = f.readframes(fmt.nframes)
    return dict(format_exact=fmt[:3] == (2, 2, HZ) and fmt.comptype == 'NONE',
                frame_count_exact=fmt.nframes * 4 == len(expected),
                silence_exact=pcm[:DELAY*4] == bytes(DELAY * 4),
                all_pcm_exact=pcm == expected, pcm_bytes=len(pcm),
                file_bytes=output.stat().st_size)


def _commands(op, pyz, ffmpeg, fast=None):
    src, dst = 'in.' + op, 'out.' + op
    job = dict(op=op, src=src, shift='0.500s', out=dst)
    common = [ffmpeg, '-v', 'error', '-nostdin', '-n', '-f', op]
    if op == 'srt':
        native = common + ['-itsoffset', '0.500', '-i', src, '-c:s', 'copy', dst]
    else:
        job['mode'] = 'resize'
        native = common + ['-i', src, '-af', 'adelay=24000S:all=1',
                           '-c:a', 'pcm_s16le', '-bitexact', dst]
    if fast:
        args = ['500'] if op == 'srt' else [str(DELAY), 'resize']
        cg = ([str(fast), op, src, dst, *args], None)
    else:
        cg = ([sys.executable, '-I', '-B', str(pyz), 'run', '--write'],
              json.dumps(job, separators=(',', ':')).encode('ascii'))
    return dict(ffmpeg=(native, None), cuegraph=cg)


def _trial(measure, op, directory, engine, command, original, expected):
    argv, stdin = command
    dest = directory / ('out.' + op)
    src = directory / ('in.' + op)
    if dest.exists():
        raise RuntimeError('A previous output is still present')
    result = measure(argv, cwd=str(directory), stdin=stdin)
    if result['returncode'] != 0 or result['stderr'] or not dest.is_file():
        code = result['returncode']
        raise RuntimeError(f'{engine} {op} failed (exit {code}, stderr bytes {len(result["stderr"])})')
    if engine == 'cuegraph':
        report = json.loads(result['stdout'])
        if not (report['ok'] and report['verified']
                and report['measured_ticks'] == (500 if op == 'srt' else DELAY)):
            raise RuntimeError('Unexpected media receipt')
    checked = _inspect(op, dest, original, expected)
    if not all(v for k, v in checked.items() if k.endswith('_exact')):
        raise RuntimeError(f'Unexpected output: {engine} {op} {checked}')
    if src.read_bytes() != original:
        raise RuntimeError('Input file was modified')
    dest.unlink()  # This trial's own file in its private TemporaryDirectory.
    return {k:result[k] for k in KEYS}, checked


def _pair(measure, op, directory, pyz, ffmpeg, rounds, fast=None, cues=CUES, copies=1, fixture=None):
    if fixture is not None:
        original, expected = fixture
    else:
        original, expected = ((_subtitles(cues=cues), _subtitles(500, cues=cues))
                              if op == 'srt' else _audio(copies=copies))
    source = directory / ('in.' + op)
    source.write_bytes(original)
    commands = _commands(op, pyz, ffmpeg, fast)
    samples = {engine: [] for engine in commands}
    checks = {}
    for n in range(rounds):
        order = list(commands)
        if n % 2:
            order.reverse()
        for engine in order:
            stats, checked = _trial(measure, op, directory, engine, commands[engine],
                                    original, expected)
            samples[engine].append(stats)
            if checked != checks.setdefault(engine, checked):
                raise RuntimeError('Unstable output')
    medians = {engine: {k:round(median(row[k] for row in rows), 6) for k in KEYS}
               for engine, rows in samples.items()}
    ratios = {k:round(medians['cuegraph'][k] / medians['ffmpeg'][k], 4)
              if medians['ffmpeg'][k] else None for k in KEYS}
    invocation = (dict(cuegraph_argv=['bin/cuegraph-fast.exe', *commands['cuegraph'][0][1:]])
                  if fast else dict(cuegraph_stdin=json.loads(commands['cuegraph'][1])))
    return dict(input_bytes=len(original), input_sha256=hashlib.sha256(original).hexdigest(),
                ffmpeg_argv=['ffmpeg', *commands['ffmpeg'][0][1:]],
                **invocation,
                verified_per_engine=rounds, checks=checks, medians=medians,
                cuegraph_over_ffmpeg=ratios, samples=samples)


def benchmark(pyz=ROOT / 'bin/cuegraph.pyz', ffmpeg='ffmpeg', rounds=6, fast=None):
    if __package__:
        from .winmeasure import measure
    else:
        from winmeasure import measure
    exe = shutil.which(str(ffmpeg))
    if exe is None:
        raise FileNotFoundError('ffmpeg')
    if type(rounds) is not int or rounds < 5:
        raise ValueError('At least five alternating rounds required')
    if fast is True:
        fast = BINARY
    program = Path(fast or pyz).resolve(strict=True)
    identity = hashlib.sha256(program.read_bytes()).hexdigest()
    with TemporaryDirectory(prefix='cuegraph-match-') as tmp:
        tasks = {op:_pair(measure, op, Path(tmp), program, exe, rounds, program if fast else None)
                 for op in ('srt','wav')}
    if identity != hashlib.sha256(program.read_bytes()).hexdigest():
        raise RuntimeError('Package changed during comparison')
    version = subprocess.check_output([exe, '-version']).split()[2].decode('ascii', 'replace')
    variant = (dict(binary_sha256=identity) if fast else
               dict(pyz_sha256=identity, cuegraph_argv=['python','-I','-B','bin/cuegraph.pyz','run','--write']))
    return dict(ok=True, ffmpeg_version=version, **variant,
                python_version=platform.python_version(), system=platform.system(), rounds=rounds,
                tasks=tasks)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--label')
    p.add_argument('--fast', type=Path, nargs='?', const=BINARY, help='native binary instead of pyz')
    p.add_argument('--rounds', type=int, default=6)
    p.add_argument('--pyz', type=Path, default=ROOT / 'bin/cuegraph.pyz')
    p.add_argument('--ffmpeg', default='ffmpeg')
    a = p.parse_args()
    if not a.label:
        a.label = 'native' if a.fast else 'original'
    path = FAST_REPORT if a.fast else REPORT
    doc = json.loads(path.read_text('utf8')) if path.exists() else dict(
        method=[
            'Fresh child each invocation. No warm-up. OS file caches are not cleared.',
            'Alternate FFmpeg first, CueGraph first. Median per metric. Smaller ratios favor CueGraph.',
            'Identical input paths and bytes. Both produce real files. Verification after every run.',
            'Standard FFmpeg stream copy for subtitles, sample-precise delay for PCM. No tuning.',
            'CueGraph includes its native staged readback. No extra validation process charged to FFmpeg.',
            'Windows process I/O can include cache hits and pipes. CPU time is coarsely quantized.',
        ], runs={})
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,48}', a.label) or a.label in doc['runs']:
        p.error('Supply a fresh short label')
    run = benchmark(a.pyz, a.ffmpeg, a.rounds, a.fast)
    doc['runs'][a.label] = run
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + '\n', encoding='utf8')
    print(json.dumps({op: row['medians'] for op, row in run['tasks'].items()}, indent=2))


if __name__ == '__main__':
    main()
