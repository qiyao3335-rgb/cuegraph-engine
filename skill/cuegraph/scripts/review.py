"""Read-only, selected region and mix checks for two short exports of the same cut."""
from __future__ import annotations

import argparse
from array import array
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import sys

worker = Path(__file__).resolve().with_name("cuegraph.pyz")
if __name__ == "__main__" and not worker.is_file():
    print('{"ok":false,"code":"WORKER_MISSING","hint":"Run build.py or extract the complete bundle."}')
    raise SystemExit(2)
sys.path.insert(0, str(worker))
from alignment import _match
from duet import solve
from files import audit, json_value, load, local
from footage import _tool, _frames
from signals import lag
from timeline import Failure, Scene, require, verify


def validate_clock(meta, scene, need_audio):
    """Refuse mismatched time bases. Average FPS alone cannot rule out a VFR cut."""
    streams = meta["streams"]
    packets = meta["packets"]
    require(len(packets) <= 16000, "CLIP_PACKET_LIMIT")
    duration = scene.hi - scene.lo
    video = [s for s in streams if s["codec_type"] == "video"]
    require(len(video) == 1, "VIDEO_STREAM")
    v = video[0]
    require(0 < v["width"] <= 8192 and 0 < v["height"] <= 8192, "VIDEO_SIZE")
    require(v["start_pts"] == 0 and Fraction(v["avg_frame_rate"]) == scene.fps,
            "VIDEO_CLOCK")
    base = Fraction(v["time_base"])
    step = 1 / (scene.fps * base)
    pts = sorted(p["pts"] for p in packets if p["stream_index"] == v["index"])
    require(step.denominator == 1 and step > 0 and len(pts) == duration * scene.fps
            and v["duration_ts"] * base == duration
            and all(t == i * int(step) for i, t in enumerate(pts)), "VIDEO_CADENCE")
    channels = 0
    if need_audio:
        audios = [s for s in streams if s["codec_type"] == "audio"]
        require(len(audios) == 1, "AUDIO_STREAM")
        a = audios[0]
        channels = a["channels"]
        require(a["start_pts"] == 0 and int(a["sample_rate"]) == scene.hz
                and channels in (1, 2), "AUDIO_CLOCK")
        timebase = Fraction(a["time_base"])
        require(timebase > 0 and a["duration_ts"] * timebase == duration, "AUDIO_SPAN")
        # Negative AAC priming packets are outside the presented interval.
        end = 0
        for p in packets:
            if p["stream_index"] == a["index"]:
                t, n = p["pts"], p["duration"]
                require(n > 0 and (t == end or (t < 0 and end == 0 <= t + n)),
                        "AUDIO_DISCONTINUITY")
                end = t + n
        require(end * timebase == duration, "AUDIO_SPAN")
    return v["width"], v["height"], channels


def check_file(probe, path, scene, need_audio):
    require(path.is_file() and path.suffix.lower() in {".mov", ".mp4"}, "CLIP_FILE")
    raw = _tool([str(probe), "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
                 "-read_intervals", "%+#16001", "-show_entries",
                 "stream=index,start_pts,time_base,avg_frame_rate,width,height,"
                 "sample_rate,codec_type,duration_ts,channels:packet=stream_index,pts,duration",
                 "-of", "json", str(path)], "PROBE_FAILED")
    try:
        return validate_clock(json.loads(raw), scene, need_audio)
    except Failure:
        raise
    except (TypeError, ValueError, KeyError, ArithmeticError) as exc:
        raise Failure("INCOMPLETE_CLOCK") from exc


def mono(decoder, path, samples):
    raw = _tool([str(decoder), "-v", "error", "-xerror", "-nostdin", "-protocol_whitelist",
                 "file", "-f", "mov", "-i", str(path), "-map", "0:a:0", "-vn", "-sn", "-dn",
                 "-af", f"atrim=end_sample={samples}", "-ac", "1", "-f", "s16le", "pipe:1"],
                "AUDIO_DECODE_FAILED")
    require(len(raw) == 2 * samples, "DECODED_AUDIO_SPAN")
    pcm = array("h", raw)
    if sys.byteorder == "big":
        pcm.byteswap()
    return pcm


def transient(pcm, start, length, radius, rate):
    """Correlate first differences over all sample offsets, independent of the edit."""
    first, last = start - radius, start + length + radius
    require(first >= 0 and last <= min(map(len, pcm)), "MIX_WINDOW")
    def differences(track):
        part = track[first:last]
        return array("i", (b - a for a, b in zip(part, part[1:])))
    res = _match(*(differences(track) for track in pcm), rate, radius, .80, .10)
    if res.get("polarity") == -1:
        res.update(ok=False, code="POLARITY_REVERSED")
    return dict(ok=res["ok"], code=res.get("code"), measured=res["lag_samples"],
                score=round(res["score"], 6), margin=round(res["margin"], 6),
                samples=[start, start + length], radius=radius)


def integers(value, size):
    return isinstance(value, list) and len(value) == size and all(type(x) is int for x in value)


def validate_region(spec, scene, dims, expected):
    name = spec["id"]
    require(set(spec) == {"id", "region", "window", "search", "min_margin", "max_mae"}
            and integers(spec["region"], 4) and integers(spec["window"], 2)
            and integers(spec["search"], 2), "REGION_FIELDS")
    x, y, w, h = spec["region"]
    start, end = spec["window"]
    lo, hi = spec["search"]
    require(0 <= x and 0 <= y and 0 < w <= dims[0] - x and 0 < h <= dims[1] - y,
            "MOTION_REGION")
    require(-120 <= lo < min(0, expected) and max(0, expected) < hi <= 120
            and 3 <= end-start <= 256 and start + lo >= 0
            and end + hi <= (scene.hi - scene.lo) * scene.fps, "MOTION_WINDOW")
    # A continuous overlap may contain no sampled frame of the named event.
    first = math.ceil((scene.at[name] - scene.lo) * scene.fps)
    stop = math.ceil((scene.end[name] - scene.lo) * scene.fps)
    require(max(start, first) < min(end, stop), "UNRELATED_WINDOW")
    threshold, margin = spec["max_mae"], spec["min_margin"]
    require(type(threshold) in (float, int) and 0 <= threshold <= 255 and
            type(margin) in (float, int) and margin > 0, "REGION_THRESHOLD")
    require((end-start) * 576 * (hi-lo+1) <= 50_000_000, "SIGNAL_WORK_LIMIT")
    return start + lo, end + hi


def views(decoder, path, specs, first, last):
    """Decode once. Stack only the small grayscale thumbnails in the pipe."""
    if len(specs) == 1:
        return {specs[0]["id"]: _frames(decoder, path, first, last, specs[0]["region"])}
    count = len(specs)
    fmt = f"trim=start_frame={first}:end_frame={last},split={count}"
    filters = ["[0:v:0]" + fmt + "".join(f"[in{i}]" for i in range(count))]
    for i, spec in enumerate(specs):
        x, y, w, h = spec["region"]  # validated integers only
        filters.append(f"[in{i}]crop={w}:{h}:{x}:{y}:exact=1,"
                       f"scale=32:18:flags=area,format=gray[out{i}]")
    filters.append("".join(f"[out{i}]" for i in range(count)) + f"vstack={count}[tiles]")
    pixels = _tool([str(decoder), "-nostdin", "-v", "error", "-xerror", "-noautorotate",
                    "-protocol_whitelist", "file", "-f", "mov", "-threads", "2", "-i", str(path),
                    "-filter_complex_threads", "1", "-filter_complex", ";".join(filters),
                    "-map", "[tiles]", "-an", "-sn", "-dn", "-fps_mode", "passthrough",
                    "-frames:v", str(last-first), "-threads", "1", "-pix_fmt", "gray",
                    "-f", "rawvideo", "pipe:1"], "DECODE_FAILED")
    frame_bytes = count * 576
    require(len(pixels) == (last-first) * frame_bytes, "VIDEO_WINDOW")
    return {spec["id"]: [pixels[j:j+576] for j in range(i*576, len(pixels), frame_bytes)]
            for i, spec in enumerate(specs)}


def region_test(spec, frames, first):
    start, end = spec["window"]
    a, b = (track[spec["id"]] for track in frames)
    r = lag(a, b, spec["search"], [start-first, end-first], max_mae=spec["max_mae"],
            min_margin=spec["min_margin"])
    return dict(ok=r["ok"], code=r.get("code"), measured=r["measured_ticks"],
                mae=round(r["mae"], 6), margin=round(r["margin"], 6),
                frames=[start, end])


def review_plan(scene, edit):
    """Replay exact choices. Never treat the offsets in a saved report as evidence."""
    if not isinstance(edit, dict) or edit.get("op") != "solve":
        return scene.apply(edit)[1]
    require(edit.get("ok") is True and edit.get("base") == scene.revision,
            "STALE_SOLVE")
    moves, step = edit.get("local_steps"), edit.get("step_s")
    require(isinstance(moves, dict) and len(moves) == 2 and isinstance(step, str),
            "SOLVE_RECEIPT")
    axes = [dict(id=n, min=k, max=k, prefer=k) for n, k in moves.items()]
    target, plan, info, _ = solve(scene, axes, step, set())
    require(target.revision == edit.get("revision")
            and info["world_steps"] == edit.get("world_steps"), "SOLVE_REVISION")
    return plan


def run(job, root, decoder):
    required = {"scene", "edit", "reference", "observed", "probes"}
    require(isinstance(job, dict) and required <= job.keys() <= required | {"evidence", "manifest"},
            "REVIEW_FIELDS")
    probes = job["probes"]
    require(isinstance(probes, list) and 1 <= len(probes) <= 12, "PROBES")
    scene = Scene(load(local(root, job["scene"])))
    plan = review_plan(scene, load(local(root, job["edit"])))
    for change in plan["changed"]:
        # Guards denote invariants and have no intrinsic frame/sample unit.
        require(change["kind"] != "guard", "MOVED_GUARD", id=change["id"])
    expected = {c["id"]: c["ticks"] for c in plan["changed"] if "ticks" in c}
    require(expected and not any(c.get("unsampled") for c in plan["changed"]), "NO_SAMPLED_CHANGE")
    prior = None
    if "evidence" in job:
        v = verify(plan, load(local(root, job["evidence"])), scene.events, complete=True)
        require(v["ok"], "PRIOR_EVIDENCE_FAILED", issues=v["issues"][:16], total=len(v["issues"]))
        prior = v["checked"]
    paths = [local(root, job[k]) for k in ("reference", "observed")]
    require(all(p.is_file() for p in paths), "CLIP_FILE")
    require(not paths[0].samefile(paths[1]), "SAME_FILE")
    seen, mix = set(), set()
    for spec in probes:
        require(isinstance(spec, dict) and isinstance(spec.get("id"), str), "PROBE_FIELDS")
        n = spec["id"]
        require(n in scene.events and n not in seen, "UNKNOWN_OR_DUPLICATE_ID", id=n)
        seen.add(n)
        kind = scene.events[n]["kind"]
        if "mix_ms" in spec:
            require(kind in ("sound", "guard") and set(spec) <= {"id", "mix_ms", "radius_ms"}
                    and type(spec["mix_ms"]) is int and 50 <= spec["mix_ms"] <= 500
                    and type(spec.get("radius_ms", 750)) is int
                    and 10 <= spec.get("radius_ms", 750) <= 1500, "MIX_FIELDS", id=n)
            mix.add(n)
        else:
            require(kind in ("picture", "guard"), "REGION_KIND", id=n)
    require(any(expected.get(k, 0) != 0 for k in seen), "NO_CHANGED_PROBE")
    duration = scene.hi - scene.lo
    require(duration <= 30 and 1 <= scene.fps <= 120 and (duration * scene.fps).denominator == 1
            and (not mix or (8000 <= scene.hz <= 96000 and
                              (duration * scene.hz).denominator == 1)), "CLIP_LIMIT")
    require(decoder is not None, "LOCAL_DECODER_REQUIRED")
    decoder = Path(decoder)
    ext = ".exe" if sys.platform == "win32" else ""
    probe = decoder.with_name("ffprobe" + ext) if decoder.name else None
    require(decoder.is_absolute() and decoder.name.lower() == "ffmpeg" + ext
            and decoder.is_file() and probe.is_file(), "DECODER_PATH")
    def stamps():
        return [(s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns) for s in (p.stat() for p in paths)]
    before = stamps()
    checked = None
    if "manifest" in job:
        manifest = load(local(root, job["manifest"]))
        a = audit(root, manifest)
        require(a["ok"], "ASSET_MISMATCH", issues=a["issues"][:16])
        require(set(paths).issubset({local(root, k) for k in manifest["files"]}), "UNPINNED_CLIP")
        checked = a["checked"]
    shape, other = (check_file(probe, p, scene, bool(mix)) for p in paths)
    require(shape == other, "CLIP_SHAPE")
    visual = [s for s in probes if s["id"] not in mix]
    if visual:
        spans = []
        for s in visual:
            try:
                spans.append(validate_region(s, scene, shape, expected.get(s["id"], 0)))
            except Failure as exc:
                exc.record["id"] = s["id"]
                raise
        first, last = min(a for a, b in spans), max(b for a, b in spans)
        require((last-first) * len(visual) <= 8192, "REGION_BUDGET")
        frames = [views(decoder, p, visual, first, last) for p in paths]
    pcm = [mono(decoder, p, int(duration * scene.hz)) for p in paths] if mix else []
    rows = []
    for spec in probes:
        n = spec["id"]
        target = expected.get(n, 0)
        try:
            if n in mix:
                rate = int(scene.hz)
                start = math.ceil((scene.at[n] - scene.lo) * rate)
                length = spec["mix_ms"] * rate // 1000
                radius = spec.get("radius_ms", 750) * rate // 1000
                require(abs(target) < radius and start + length <=
                        math.ceil((scene.end[n] - scene.lo) * rate), "MIX_WINDOW")
                r = transient(pcm, start, length, radius, rate)
            else:
                r = region_test(spec, frames, first)
            if r["ok"] and r["measured"] != target:
                r.update(ok=False, code="WRONG_DELAY")
            if r.get("code") is None:
                r.pop("code", None)
        except Failure as exc:
            r = exc.record
        rows.append(dict(id=n, unit="mix_samples" if n in mix else "region_frames",
                         expected=target, **r))
    require(before == stamps(), "VIDEO_CHANGED")
    result = dict(ok=all(r["ok"] for r in rows), scope="selected_signals_only",
                  revision=plan["revision"], prior_observations=prior, pinned_files=checked,
                  fps=str(scene.fps), hz=int(scene.hz) if mix else None, probes=rows,
                  unprobed=[k for k, e in scene.events.items()
                            if e["kind"] != "event" and k not in seen])
    if not result["ok"]:
        result["code"] = "PROBE_FAILED"
    return result


def main():
    # An inherited FFREPORT otherwise makes the decoder write logs into cwd.
    os.environ.pop("FFREPORT", None)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job", help="UTF-8 JSON within root, or - for stdin")
    cli.add_argument("--root", type=Path, default=Path.cwd())
    cli.add_argument("--ffmpeg", type=Path)
    args = cli.parse_args()
    try:
        root = args.root.resolve(strict=True)
        require(root.is_dir(), "PROJECT_ROOT")
        if args.job == "-":
            data = sys.stdin.buffer.read(65537)
            require(len(data) <= 65536, "JOB_SIZE")
            job = json_value(data.decode("utf-8-sig"))
        else:
            job = load(local(root, args.job), 65536)
        result = run(job, root, args.ffmpeg)
    except Failure as exc:
        result = exc.record
    except OSError as exc:
        result = dict(ok=False, code="IO", errno=exc.errno)
    except (ValueError, ArithmeticError, TypeError, KeyError, RecursionError):
        result = dict(ok=False, code="INVALID_INPUT")
    out = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    sys.stdout.buffer.write((out + "\n").encode("utf-8", "backslashreplace"))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
