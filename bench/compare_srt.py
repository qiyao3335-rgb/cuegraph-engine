"""One SRT, three Windows command lines, twelve balanced trials with output checks.

Run build.py first. Supply a trusted absolute --ffmpeg path and, if needed,
--native pointing to cuegraph-fast.exe. Only use --source with a local UTF-8 SRT.
Each command starts a fresh process. Child I/O counters include pipes.
"""
import argparse
from itertools import permutations
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bench"), str(ROOT / "qa")]
from check_media import _captions, ffmpeg_args
from media_cases import subtitle

SHIFT = 500
LIMIT = 1 << 20
NAMES = ("native", "ffmpeg", "python_cli")
METRICS = ("elapsed_ms", "to_checked_ms", "cpu_cycles", "peak_working_set_bytes",
           "write_bytes", "output_bytes")


class Rejected(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Rejected("INVALID_ARGUMENTS")


def require(ok, code):
    if not ok:
        raise Rejected(code)


def check_drive(path):
    """Reject UNC, device paths, mapped network drives and NTFS streams."""
    import ctypes
    require(len(path.drive) == 2 and path.drive.endswith(":")
            and ":" not in str(path)[2:] and not path.is_reserved()
            and ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 5, 6),
            "LOCAL_FILE_REQUIRED")


def local(path, error):
    check_drive(path.absolute())
    check_drive(path.resolve())
    require(path.is_file(), error)


def source(path):
    if path is None:
        return subtitle(dict(layout="dual", count=33, first=104, step=2773, span=1931))
    require(path.suffix.lower() == ".srt", "SRT_REQUIRED")
    local(path, "MISSING_SRT")
    require(not path.is_symlink(), "SRT_REQUIRED")
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    require(0 < len(data) <= LIMIT and b"\x00" not in data, "SRT_SIZE_OR_ENCODING")
    return data


def command(name, args, target):
    if name == "native":
        return [args.native, "srt", "src.srt", target, str(SHIFT)], None
    if name == "ffmpeg":
        task = dict(op="srt", ticks=SHIFT)
        return ffmpeg_args(args.ffmpeg, task, "src.srt", target), None
    msg = dict(op="srt", src="src.srt", out=target, shift=f"{SHIFT}ms")
    return [sys.executable, "-I", "-B", args.worker, "run", "-", "--write"], json.dumps(msg).encode()


def compare(args):
    require(os.name == "nt", "WINDOWS_REQUIRED")
    from winmeasure import measure
    for path, name in [(args.ffmpeg, "ffmpeg.exe"), (args.native, "cuegraph-fast.exe")]:
        require(path.is_absolute() and path.name.lower() == name, "TOOL_PATH")
        local(path, "MISSING_NATIVE" if path == args.native else "MISSING_FFMPEG")
    args.worker = ROOT / "bin/cuegraph.pyz"
    require(args.worker.is_file(), "BUILD_REQUIRED")
    raw = source(args.source)
    wanted = _captions(raw, SHIFT)
    require(1 <= len(wanted) <= 4096 and all(
        number == str(i) and a < b and body
        for i, (number, a, b, body) in enumerate(wanted, 1)), "INVALID_CUES")
    env = os.environ.copy()
    env.pop("FFREPORT", None)
    rows = []
    with TemporaryDirectory(prefix="cg-srt-") as temp:
        folder = Path(temp)
        src = folder / "src.srt"
        src.write_bytes(raw)
        for trial, order in enumerate(list(permutations(NAMES)) * 2, 1):
            results = {}
            for position, name in enumerate(order, 1):
                target = f"out-{trial:02d}-{position}.srt"
                out = folder / target
                require(not out.exists(), "OUTPUT_EXISTS")
                argv, stdin = command(name, args, target)
                start = perf_counter_ns()
                r = measure(argv, cwd=folder, stdin=stdin, timeout=30, env=env)
                require(r["returncode"] == 0 and not r["stderr"], name + "_FAILED")
                if name != "ffmpeg":
                    reply = json.loads(r["stdout"])
                    require(reply.get("ok") is True and reply.get("verified") is True,
                            name + "_UNVERIFIED")
                data = out.read_bytes()
                require(_captions(data) == wanted, name + "_MISMATCH")
                r["to_checked_ms"] = round((perf_counter_ns() - start) / 1e6, 4)
                r["output_bytes"] = len(data)
                require(src.read_bytes() == raw, "CHANGED_INPUT")
                results[name] = dict(order=position, **{k: r[k] for k in METRICS})
            rows.append(results)
    require(source(args.source) == raw, "CHANGED_SOURCE")
    medians = {name: {k: round(median(row[name][k] for row in rows), 5) for k in METRICS}
               for name in NAMES}
    lower = {opponent: {k: sum(r["native"][k] < r[opponent][k] for r in rows)
                        for k in METRICS} for opponent in NAMES[1:]}
    return dict(ok=True, synthetic=args.source is None, cues=len(wanted), shift_ms=SHIFT,
                trials=len(rows), source_unchanged=True, medians=medians,
                native_lower_counts=lower, rounds=rows)


def main():
    cli = Parser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--ffmpeg", type=Path, required=True, help="absolute path to ffmpeg.exe")
    cli.add_argument("--native", type=Path, default=ROOT / "bin/cuegraph-fast.exe",
                     help="absolute path to cuegraph-fast.exe (default: bin/cuegraph-fast.exe)")
    cli.add_argument("--source", type=Path, help="local UTF-8 SRT, numbered from 1, up to 1 MiB and 4096 cues")
    try:
        result = compare(cli.parse_args())
    except Rejected as exc:
        result = dict(ok=False, code=str(exc))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        result = dict(ok=False, code="INPUT_OR_PROCESS_ERROR")
    print(json.dumps(result, separators=(",", ":")))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
