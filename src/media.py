"""Offline, exact media shifts. Call run(job) with op, src and shift.

No out means a read-only preview. A write is staged, reopened, checked, then
published without overwriting. A plan plus event can replace shift. A plan
selects a delay. Supply one WAV stem per independently timed track.
All interleaved channels stay together.

SRT: millisecond grid, optional index, one timing line per nonempty block.
ASCII-compatible encodings including UTF-8 with BOM, up to 16 MiB. Optional
only=[first,last] selects an inclusive range by 1-based cue position in
start-sorted files. Preserve start order and never add or increase overlaps.
WAV: little-endian RIFF integer PCM 8/16/24/32, including extensible PCM.
Fixed length is the default. Resize changes the length by the signed delay.
Neither mode can discard a non-silent frame. No resampling or gain change.
"""
from __future__ import annotations

import os
import re
import struct
import tempfile
from array import array
from bisect import bisect_left
from dataclasses import dataclass
from pathlib import Path

from timeline import Failure, exact, exact_ticks, require


def _delay(job, rate=None):
    if rate is None and 'hz' in job:
        rate = exact(job['hz'])
        require(rate > 0 and rate.denominator == 1, 'RATE')
    if 'shift' not in job:
        plan, event = job.get('plan'), job.get('event')
        require(isinstance(plan, dict) and plan.get('ok') is True
                and isinstance(plan.get('changed'), list)
                and isinstance(event, str) and event, 'PLAN_EVENT_REQUIRED')
        require(all(isinstance(plan.get(name),str)
                    and re.fullmatch(r'[0-9a-f]{64}', plan[name]) for name in ('base','revision'))
                and plan['base'] != plan['revision'], 'PLAN_REVISION')
        matches = [row for row in plan['changed'] if isinstance(row, dict) and row.get('id') == event]
        require(len(matches) == 1 and 'delta_s' in matches[0], 'PLAN_EVENT')
        seconds = exact(matches[0]['delta_s'])
    else:
        require('plan' not in job and 'event' not in job, 'AMBIGUOUS_MOVE')
        value = job['shift']
        if isinstance(value, str) and value.endswith('samples'):
            require(rate is not None, 'HZ_REQUIRED')
            seconds = exact(value[:-7]) / rate
        elif isinstance(value, str) and value.endswith('f'):
            require('fps' in job, 'FPS_REQUIRED')
            fps = exact(job['fps'])
            require(fps > 0, 'RATE')
            seconds = exact(value[:-1]) / fps
        elif isinstance(value, str) and value.endswith('ms'):
            seconds = exact(value[:-2]) / 1000
        else:
            seconds = exact(value[:-1] if isinstance(value, str) and value.endswith('s') else value)
    require(seconds != 0, 'ZERO_MOVE')
    return seconds


# Work on the original byte spans, never split and rejoin an entire subtitle file.
# Ignore text containing arrows. A second timing row without a blank is ambiguous.
_STAMP = rb'[0-9]{1,9}:[0-5][0-9]:[0-5][0-9][,.][0-9]{3}'
_TIMING = re.compile(rb'[ \t]*(' + _STAMP + rb')[ \t]*-->[ \t]*(' + _STAMP + rb')(?:[ \t].*)?')
_SRT_MAX = 16 * 1024 * 1024


def _stamps(data):
    require(0 < len(data) <= _SRT_MAX and b'\x00' not in data, 'SRT_FORMAT')
    expected = 'index_or_time'
    count = 0
    start = 3 if data.startswith(b'\xef\xbb\xbf') else 0
    for i, line in enumerate(re.compile(rb'[^\r\n]*(?:\r\n?|\n|$)').finditer(data, start), 1):
        raw = line[0].rstrip(b'\r\n')
        if not raw.strip(b' \t'):
            require(expected in ('index_or_time', 'body'), 'SRT_INCOMPLETE', line=i)
            expected = 'index_or_time'
            continue
        if expected == 'index_or_time' and raw.strip(b' \t').isdigit():
            expected = 'time'
            continue
        row = _TIMING.fullmatch(raw)
        if expected in ('body', 'first_text'):
            require(row is None, 'SRT_SEPARATOR', line=i)
            expected = 'body'
            continue
        require(row is not None, 'SRT_TIMING', line=i)
        require(raw.find(b'-->', row.end(2)) < 0, 'SRT_MULTIPLE_TIMES', line=i)
        count += 1
        pair = []
        for j in (1, 2):
            stamp = row[j]
            h, m, s, ms = map(int, re.split(rb'[:,.]', stamp))
            pair.append((((h * 60 + m) * 60 + s) * 1000 + ms,
                         line.start() + row.start(j), line.start() + row.end(j)))
        require(pair[0][0] < pair[1][0], 'SRT_INTERVAL', cue=count)
        yield from pair
        expected = 'first_text'
    require(count > 0, 'SRT_EMPTY')


def _clearance(starts, ends, begin, split, stop):
    """How far two ordered groups can approach, and which pair binds.

    Check all cross-boundary pairs without enumerating the Cartesian product.
    For a left end, bisect finds the nearest disjoint right start. Among right
    cues starting before that end, a partial overlap must not grow. If the
    right cue is already fully contained, only start order can bind that pair.
    """
    if begin == split or split == stop:
        return None
    best = starts[split] - starts[split - 1], split, split + 1
    furthest = split
    prefix = array('I')
    for right in range(split, stop):
        if ends[right] > ends[furthest]:
            furthest = right
        prefix.append(furthest)
    for left in range(begin, split):
        right = bisect_left(starts, ends[left], split, stop)
        if right > split:
            overlap = prefix[right - 1 - split]
            if ends[overlap] > ends[left]:
                return 0, left + 1, overlap + 1
        if right < stop:
            gap = starts[right] - ends[left]
            if gap < best[0]:
                best = gap, left + 1, right + 1
    return best


def _selection(data, only, ticks):
    require(isinstance(only, list) and len(only) == 2 and all(type(x) is int for x in only),
            'SRT_RANGE')
    times = array('q', (value for value, _, _ in _stamps(data)))
    starts, ends = times[::2], times[1::2]
    n = len(starts)
    first, last = only
    require(1 <= first <= last <= n, 'SRT_RANGE', cues=n)
    for i in range(1, n):
        require(starts[i] >= starts[i - 1], 'SRT_UNSORTED', left=i, right=i + 1)
    begin = first - 1
    left = _clearance(starts, ends, 0, begin, last)
    right = _clearance(starts, ends, begin, last, n)
    limits = dict(min_ms=-left[0] if left else -starts[begin],
                  max_ms=right[0] if right else None)
    if ticks < limits['min_ms'] or (right and ticks > limits['max_ms']):
        bound = left if ticks < 0 else right
        if not bound:
            raise Failure('SRT_NEGATIVE', cue=first, requested_ms=ticks,
                          nearest_ms=limits['min_ms'], **limits)
        raise Failure('SRT_CONFLICT', left=bound[1], right=bound[2], requested_ms=ticks,
                      nearest_ms=-bound[0] if ticks < 0 else bound[0], **limits)
    return dict(only=list(only), moved_cues=last - begin, untouched_cues=n - (last - begin),
                **limits)


def _srt(source, job, writer):
    seconds = _delay(job)
    ticks = exact_ticks(seconds, 1000, 'srt')
    data = source.read(_SRT_MAX + 1)
    selection = _selection(data, job['only'], ticks) if 'only' in job else {}
    first, last = selection.get('only', (1, _SRT_MAX))
    out = bytearray()
    end = count = 0
    for value, a, b in _stamps(data):
        if not first <= count // 2 + 1 <= last:
            out.extend(data[end:b])
            count += 1
            end = b
            continue
        require(value + ticks >= 0, 'SRT_NEGATIVE', cue=count // 2 + 1)
        h, rem = divmod(value + ticks, 3600000)
        require(h < 10**9, 'SRT_OVERFLOW')
        m, rem = divmod(rem, 60000)
        s, ms = divmod(rem, 1000)
        out.extend(data[end:a])
        out.extend(b'%0*d:%02d:%02d%c%03d' % (b - a - 10, h, m, s, data[b - 4], ms))
        count += 1
        end = b
    out.extend(data[end:])
    require(len(out) <= _SRT_MAX, 'SRT_SIZE')
    result = dict(delta_s=str(seconds), ticks=ticks, unit='ms', cues=count // 2, **selection)
    if writer is not None:
        def check(f):
            observed = f.read(len(out) + 1)
            require(observed == out, 'READBACK_BYTES')
            x = y = seen = 0
            shifts = set()
            for (v, a, b), (u, c, d) in zip(_stamps(data), _stamps(observed), strict=True):
                require(data[x:a] == observed[y:c], 'SRT_NON_TIME_BYTES')
                if first <= seen // 2 + 1 <= last:
                    shifts.add(u - v)
                else:
                    require(data[a:b] == observed[c:d], 'SRT_UNSELECTED')
                seen += 1
                x, y = b, d
            require(shifts == {ticks} and data[x:] == observed[y:], 'SRT_READBACK')
            return dict(measured_ticks=shifts.pop(), timestamps_checked=count,
                        non_time_bytes_preserved=True)
        result.update(writer(lambda f: f.write(out), check))
    return result


@dataclass(frozen=True)
class _PCM:
    channels: int
    hz: int
    bits: int
    offset: int
    size: int
    pad: bytes
    length: int

    @property
    def block(self):
        return self.channels * (self.bits // 8)

    @property
    def frames(self):
        return self.size // self.block

    @property
    def silence(self):
        return b'\x80' if self.bits == 8 else b'\x00'

    @property
    def tail(self):
        return self.offset + self.size + len(self.pad)


def _at(f, pos, size):
    f.seek(pos)
    value = f.read(size)
    require(len(value) == size, 'WAV_TRUNCATED')
    return value


def _parse(f):
    length = f.seek(0, os.SEEK_END)
    riff, count, wave = struct.unpack('<4sI4s', _at(f, 0, 12))
    require((riff, wave) == (b'RIFF', b'WAVE'), 'WAV_RIFF')
    require(count + 8 == length, 'WAV_SIZE')
    fmt = data = None
    pos = 12
    while pos < length:
        tag, size = struct.unpack('<4sI', _at(f, pos, 8))
        pos += 8
        stop = pos + size
        require(stop <= length, 'WAV_TRUNCATED')
        # Some encoders omit the padding byte on an odd final data chunk.
        pad = _at(f, stop, 1) if size % 2 and stop < length else b''
        if tag == b'fmt ':
            require(fmt is None and size in (16, 18, 40), 'WAV_FMT')
            fmt = _at(f, pos, size)
            kind, ch, hz, speed, block, bits = struct.unpack_from('<HHIIHH', fmt)
            if kind == 0xfffe:
                require(size == 40 and fmt[24:] == bytes.fromhex(
                    '0100000000001000800000aa00389b71'), 'WAV_PCM_ONLY')
                extra, valid, mask = struct.unpack_from('<HHI', fmt, 16)
                require(extra == 22 and 0 < valid <= bits and (not mask or mask.bit_count() == ch),
                        'WAV_LAYOUT')
            else:
                require(kind == 1 and fmt[16:] in (b'', b'\0\0'), 'WAV_PCM_ONLY')
            require(1 <= ch <= 32 and hz > 0 and bits in (8, 16, 24, 32)
                    and block == ch * (bits // 8) and speed == block * hz, 'WAV_FMT')
        elif tag == b'data':
            require(fmt is not None and data is None and size > 0 and size % block == 0, 'WAV_DATA')
            data = _PCM(ch, hz, bits, pos, size, pad, length)
        elif tag == b'LIST':
            require(size >= 4 and _at(f, pos, 4) == b'INFO', 'WAV_METADATA')
        else:
            # Do not silently invalidate BWF time references, sample loops or cue points.
            require(tag in (b'JUNK', b'PAD ', b'FLLR'), 'WAV_METADATA')
        pos = stop + len(pad)
    require(data is not None, 'WAV_DATA')
    return data


def _chunks(f, pos, length, unit=1):
    step = (128 * 1024 // unit) * unit
    while length:
        n = min(length, step)
        yield _at(f, pos, n)
        length -= n
        pos += n


def _edges(f, pcm):
    """Measure the first and last non-neutral interleaved frames across channels."""
    start = last = None
    frame = 0
    for raw in _chunks(f, pcm.offset, pcm.size, pcm.block):
        tail = len(raw.rstrip(pcm.silence))
        if tail:
            if start is None:
                start = frame + (len(raw) - len(raw.lstrip(pcm.silence))) // pcm.block
            last = frame + (tail - 1) // pcm.block
        frame += len(raw) // pcm.block
    return start, last


def _copy(source, target, pos, size):
    for data in _chunks(source, pos, size):
        target.write(data)


def _silence(target, pcm, frames):
    remaining = frames * pcm.block
    while remaining:
        count = min(remaining, 128 * 1024)
        target.write(pcm.silence * count)
        remaining -= count


def _compare(a, b, src_pos, out_pos, length):
    for raw in _chunks(a, src_pos, length):
        require(_at(b, out_pos, len(raw)) == raw, 'WAV_BYTES')
        out_pos += len(raw)


def _wav(source, job, writer):
    pcm = _parse(source)
    if 'hz' in job:
        require(exact(job['hz']) == pcm.hz, 'SOURCE_RATE_MISMATCH')
    seconds = _delay(job, pcm.hz)
    ticks = exact_ticks(seconds, pcm.hz, 'wav')
    mode = job.get('mode', 'fixed')
    require(mode in ('fixed', 'resize'), 'WAV_MODE')
    # In fixed mode a delay consumes silence at the tail, an advance at the head.
    head = max(-ticks, 0)
    tail = max(ticks, 0) if mode == 'fixed' else 0
    lead = max(ticks, 0)
    trail = max(-ticks, 0) if mode == 'fixed' else 0
    kept = pcm.frames - head - tail
    require(kept > 0, 'WAV_SHIFT_RANGE')
    frames = lead + kept + trail
    size = frames * pcm.block
    pad = pcm.pad if size == pcm.size else (b'\0' if size % 2 else b'')
    length = pcm.length - pcm.size - len(pcm.pad) + size + len(pad)
    require(length - 8 <= 0xffffffff, 'WAV_RIFF_OVERFLOW')
    require(length <= pcm.length + 128000000, 'WAV_GROWTH_LIMIT')
    first, last = _edges(source, pcm)
    if first is not None:
        require(first >= head and last < pcm.frames - tail, 'NON_SILENT_TRIM',
                edge='head' if head else 'tail')
    result = dict(delta_s=str(seconds), ticks=ticks, unit='samples', mode=mode, hz=pcm.hz,
                  bits=pcm.bits, channels=pcm.channels, frames_in=pcm.frames, frames_out=frames,
                  trimmed_silent_frames=head + tail, padded_frames=lead + trail,
                  signal_present=first is not None)
    if writer is None:
        return result
    src_pos = pcm.offset + head * pcm.block
    copied = kept * pcm.block
    trailer = pcm.length - pcm.tail

    def emit(f):
        f.write(b'RIFF' + struct.pack('<I', length - 8))
        _copy(source, f, 8, pcm.offset - 12)
        f.write(struct.pack('<I', size))
        _silence(f, pcm, lead)
        _copy(source, f, src_pos, copied)
        _silence(f, pcm, trail)
        f.write(pad)
        _copy(source, f, pcm.tail, trailer)

    def check(f):
        dst = _parse(f)
        require(dst.offset == pcm.offset and dst.frames == frames
                and dst.pad == pad and dst.length == length, 'WAV_READBACK')
        _compare(source, f, 8, 8, pcm.offset - 12)
        _compare(source, f, pcm.tail, dst.tail, trailer)
        _compare(source, f, src_pos, dst.offset + lead * pcm.block, copied)
        new_first, new_last = _edges(f, dst)
        if first is None:
            require(new_first is None, 'WAV_PADDING')
            measured = None  # Silence cannot be used to observe a time offset.
        else:
            require(new_first is not None and new_first - first == new_last - last == ticks,
                    'WAV_ALIGNMENT')
            measured = new_first - first
        return dict(measured_ticks=measured, pcm_bytes_checked=copied,
                    pcm_preserved=True, metadata_preserved=True)

    result.update(writer(emit, check))
    return result


def _location(value):
    require(isinstance(value, (str, os.PathLike)) and str(value), 'MEDIA_PATH')
    path = Path(value)
    require('\x00' not in str(path) and path.name not in ('', '..'), 'MEDIA_PATH')
    if os.name == 'nt':
        require(':' not in str(path)[len(path.drive):] and not path.is_reserved(), 'MEDIA_PATH')
    return path


def _identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _run(job):
    require(isinstance(job, dict) and job.get('op') in ('srt', 'wav'), 'MEDIA_OP')
    op = job['op']
    fields = {'op', 'src', 'out', 'shift', 'preview', 'plan', 'event', 'fps', 'hz'}
    require(set(job) <= fields | ({'mode'} if op == 'wav' else {'only'}), 'MEDIA_FIELDS')
    src = _location(job.get('src'))
    require(src.is_file(), 'SOURCE_NOT_FOUND')
    preview = job.get('preview', 'out' not in job)
    require(type(preview) is bool, 'PREVIEW_FLAG')
    if not preview:
        require('out' in job, 'DESTINATION_REQUIRED')
        out = _location(job['out'])
        require(not os.path.lexists(out), 'OUTPUT_EXISTS')
        require(out.parent.is_dir(), 'OUTPUT_DIRECTORY')
    with src.open('rb') as source:
        original = _identity(os.fstat(source.fileno()))

        def writer(emit, check):
            fd, tmp = tempfile.mkstemp(dir=out.parent, prefix='.cuegraph-', suffix='.part')
            try:
                with os.fdopen(fd, 'wb') as f:
                    emit(f)
                    f.flush()
                    os.fsync(f.fileno())
                with open(tmp, 'rb') as f:
                    measured = check(f)
                require(original == _identity(src.stat()) == _identity(os.fstat(source.fileno())),
                        'SOURCE_CHANGED')
                # Both operations fail if another writer just created the destination.
                if os.name == 'nt':
                    os.rename(tmp, out)
                else:
                    os.link(tmp, out)
                return measured
            finally:
                Path(tmp).unlink(missing_ok=True)

        convert = _srt if op == 'srt' else _wav
        result = convert(source, job, None if preview else writer)
    return dict(ok=True, op=op, preview=preview, verified=not preview, **result)


def run(job: dict) -> dict:
    """No filenames, dialogue or audio data in receipts or handled errors."""
    try:
        return _run(job)
    except Failure as exc:
        return {k: v for k, v in exc.record.items()
                if k in ('ok', 'code', 'cue', 'line', 'units', 'rate', 'edge', 'cues',
                         'left', 'right', 'min_ms', 'max_ms', 'requested_ms', 'nearest_ms')}
    except FileExistsError:
        return dict(ok=False, code='OUTPUT_EXISTS')
    except OSError as exc:
        return dict(ok=False, code='MEDIA_IO', errno=exc.errno)
    except (TypeError, ValueError, OverflowError, struct.error):
        return dict(ok=False, code='MEDIA_INPUT')
