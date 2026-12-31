"""One camera task, two real executables and a field-by-field comparison.

From the project root:
    python -B qa/match_godot.py --emit 10
    python -B qa/match_godot.py --godot PATH_TO_GODOT --check
    python -B qa/match_godot.py --godot PATH_TO_GODOT --rounds 5 --out evidence/match-godot.json
    python -B qa/match_godot.py --godot PATH_TO_GODOT --fast --rounds 6 --out evidence/match-godot-fast.json

Use the actual Godot executable, not its Windows console wrapper. The benchmark
times one-shot CLI batches and, separately, already-running geometry functions.
It does not time drawing, a GPU depth buffer, startup with an editor window,
or the cost of producing a video. Only the counter collection requires Windows.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import platform
import shutil
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "bin" / "cuegraph.pyz"
FAST_APP = ROOT / "bin" / "cuegraph-view.exe"
SCRIPT = Path(__file__).with_suffix(".gd").resolve()
SIZES = (1, 10, 60)
COUNTERS = ("elapsed_ms", "cpu_ms", "cpu_cycles", "peak_working_set_bytes",
            "peak_commit_bytes", "read_bytes", "write_bytes")
# Absolute tolerances by quantity. Area also allows a small proportional term.
LIMITS = {"pixel": 0.002, "depth": 0.00002, "fraction": 0.00004,
          "area": 0.12, "area_relative": 0.00003}


def _frame(index):
    """A dolly and lens change across a fixed arrangement of opaque cards."""
    angle = index * math.tau / 60
    x, y = round(math.cos(angle), 6), round(math.sin(angle), 6)
    return {
        "op": "project", "viewport": [1280, 720],
        "camera": {"eye": [round(0.30*x, 6), round(0.12*y, 6), 0.1],
                   "target": [round(0.15*y, 6), round(0.04*x, 6), -7],
                   "up": [0, 1, 0], "fov_y": round(59 + 4*y, 6),
                   "near": 0.2, "far": 60},
        "objects": [{"id": name, "center": point, "size": size}
                    for name, point, size in (
                        ("backdrop", [0, 0, -10], [8.4, 5.4]),
                        ("front", [0.62, 0, -2.8], [0.6, 1.1]),
                        ("hidden", [0.2, 0, -6.8], [2, 1]),
                        ("side", [-2.6, 0.3, -5.3], [2.3, 2.4]),
                        ("screen", [0.22, -0.2, -4], [2.2, 1.6]),
                        ("border", [8, 0.32, -7.7], [3.1, 2.1]),
                        ("outside", [-13, 0, -5], [1, 1]),
                        ("behind", [0, 0, 1.5], [0.3, 0.3]),
                    )],
    }


def request(n):
    """Shared input. Short batches are exact prefixes of the long batch."""
    if n not in SIZES:
        raise ValueError(f"Choose a batch size in {SIZES}")
    return {"op": "batch", "jobs": [_frame(i) for i in range(n)]}


def _encode(obj):
    return (json.dumps(obj, separators=(",", ":"), allow_nan=False) + "\n").encode("utf8")


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def compare(a, b, n):
    """Compare every output field, including order, statuses and blocker IDs."""
    errors = dict.fromkeys(("pixel", "area", "depth", "fraction"), 0.0)
    checked = Counter()

    def visit(x, y, path, key):
        def mismatch():
            raise AssertionError(f"{path} differs: {str(x)[:180]} vs {str(y)[:180]}")

        if isinstance(x, dict):
            if not isinstance(y, dict) or x.keys() != y.keys():
                mismatch()
            for k, value in x.items():
                visit(value, y[k], f"{path}.{k}", k)
        elif isinstance(x, list):
            if not isinstance(y, list) or len(x) != len(y):
                mismatch()
            for i, (u, v) in enumerate(zip(x, y)):
                visit(u, v, f"{path}[{i}]", key)
        elif type(x) in (int, float):
            if type(y) not in (int, float) or not math.isfinite(x) or not math.isfinite(y):
                mismatch()
            kind = ("area" if key.endswith("area") else "pixel" if key in ("screen", "rect")
                    else "fraction" if key == "visible_fraction" else "depth" if key == "depth"
                    else "exact")
            diff = abs(x-y)
            limit = LIMITS.get(kind, 0.0)
            if kind == "area":
                limit += LIMITS["area_relative"] * max(abs(x), abs(y))
            if diff > limit:
                mismatch()
            if kind != "exact":
                errors[kind] = max(errors[kind], diff)
            checked[kind] += 1
        else:
            if type(x) is not type(y) or x != y:
                mismatch()
            checked["exact"] += 1

    if a.get("ok") is not True or a.get("op") != "batch" or len(a["results"]) != n:
        raise AssertionError("Incomplete result batch")
    counts = Counter()
    for result in a["results"]:
        rows = result["items"]
        if result.get("ok") is not True or len(rows) != 8:
            raise AssertionError("Incomplete card check")
        counts.update(r["status"] for r in rows)
        if rows[2]["id"] != "hidden" or rows[2]["status"] != "occluded":
            raise AssertionError("The centered hidden card must not contribute")
    visit(a, b, "result", "")
    return {"objects": 8*n, "statuses": dict(counts), "checks": dict(checked),
            "max_abs_error": errors, "mismatches": 0}


def _warm_worker(source, repeats):
    """Use the packaged implementation. Only time in-memory geometry and rows."""
    sys.path.insert(0, str(APP))
    import spatial
    jobs = json.loads(Path(source).read_bytes())["jobs"]

    def solve():
        return {"ok": True, "op": "batch", "results": [spatial.run(job) for job in jobs]}

    result = solve()
    samples = []
    for _ in range(repeats):
        start = perf_counter_ns()
        result = solve()
        samples.append((perf_counter_ns()-start)/1e6)
    sys.stdout.buffer.write(_encode({"result": result, "samples_ms": samples}))


def _commands(executable, source, repeats=0, fast=False):
    py = [sys.executable, "-B"]
    gd = [str(executable), "--headless", "--disable-render-loop", "--no-header",
          "--script", SCRIPT.name, "--", source]
    if repeats:
        py.extend([str(Path(__file__).resolve()), "--worker", source, str(repeats)])
        gd.append(str(repeats))
    else:
        py.extend([str(APP), "run", source])
    if fast:
        py = [str(FAST_APP), source]
        if repeats:
            py.extend(["--warm", str(repeats)])
    return {"cuegraph": py, "godot": gd}


def _decode(result):
    raw = result["stdout"]
    if result["returncode"] or not raw.strip() or result["stderr"].strip():
        raise RuntimeError((raw[:240] + b"\n" + result["stderr"][-1500:]).decode("utf8", "replace"))
    return json.loads(raw)


def _launch(argv, folder):
    proc = subprocess.run(argv, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return _decode(vars(proc))


def _measure_cold(commands, folder, n, rounds):
    from winmeasure import measure
    samples = {name: [] for name in commands}
    digests = {}
    outputs = {}
    for i in range(rounds):
        # Alternate order. Each sample starts a fresh child. Do not purge OS caches.
        for name in (list(commands) if i % 2 == 0 else list(reversed(commands))):
            result = measure(commands[name], cwd=folder)
            decoded = _decode(result)
            digest = _hash(result["stdout"])
            if digest != digests.setdefault(name, digest):
                raise AssertionError(f"{name} gave non-repeatable output")
            outputs[name] = decoded
            samples[name].append({k: result[k] for k in COUNTERS} |
                                 {"stdout_bytes": len(result["stdout"])})
    accuracy = compare(outputs["cuegraph"], outputs["godot"], n)
    raw = {name: {"median": {key: median(row[key] for row in rows) for key in rows[0]},
                  "samples": rows, "stdout_sha256": digests[name]}
           for name, rows in samples.items()}
    return accuracy, raw, outputs


def _measure_warm(commands, folder, n, expected):
    warm = {}
    for name, argv in commands.items():
        result = _launch(argv, folder)
        if result["result"] != expected[name]:
            raise AssertionError(f"{name} hot and one-shot results differ")
        times = result["samples_ms"]
        warm[name] = {"median_ms": median(times), "samples_ms": times}
    return warm


def execute(executable, check, rounds, fast=False):
    executable = Path(executable).resolve(strict=True)
    if "_console" in executable.stem.lower():
        raise ValueError("Use the real engine executable, not the Godot console wrapper.")
    app = FAST_APP if fast else APP
    if not app.is_file():
        raise FileNotFoundError(f"Build {app.name} first.")
    report = {
        "task": "Opaque camera-facing cards, perspective projection and analytic occlusion",
        "mode": "correctness" if check else "Windows process and warm geometry timings",
        "python": platform.python_version(), "platform": platform.system(),
        "godot_executable": executable.name, "app_sha256": _hash(app.read_bytes()),
        "cuegraph_executable": app.name, "app_bytes": app.stat().st_size,
        "adapter_sha256": _hash(SCRIPT.read_bytes()), "tolerances": LIMITS,
        "batches": [],
    }
    with tempfile.TemporaryDirectory(prefix="cuegraph-cards-") as temp:
        folder = Path(temp)
        shutil.copyfile(SCRIPT, folder / SCRIPT.name)
        (folder / "project.godot").write_text(
            'config_version=5\n[debug]\nfile_logging/enable_file_logging=false\n', "utf8")
        for n in ((max(SIZES),) if check else SIZES):
            data = _encode(request(n))
            source = "input.json"
            (folder / source).write_bytes(data)
            commands = _commands(executable, source, fast=fast)
            batch = {"jobs": n, "input_bytes": len(data), "input_sha256": _hash(data)}
            if check:
                values = [_launch(argv, folder) for argv in commands.values()]
                batch["accuracy"] = compare(*values, n)
            else:
                accuracy, raw, expected = _measure_cold(commands, folder, n, rounds)
                batch.update(accuracy=accuracy, cold=raw)
                warm = _commands(executable, source, max(5, rounds), fast=fast)
                batch["warm"] = _measure_warm(warm, folder, n, expected)
            report["batches"].append(batch)
    if not check:
        report.update(rounds=rounds, notes=[
            "Fresh direct child per cold sample, alternating order (CueGraph first). OS caches retained.",
            "Same batch JSON via a file. Full JSON returned over stdout and checked field by field.",
            "The two warm workers parse once, compute once, then time geometry without JSON or startup.",
            "Godot uses Camera3D and an independent Rect2 subtraction adapter. No picture is rendered.",
            "Process I/O includes pipes and cached operations. Bytes are not physical disk traffic.",
            "No energy measurements, no 3D mesh or GPU raster comparison.",
        ])
        if fast:
            report["notes"].append(
                "Native CueGraph runs directly, without Python startup or fallback. The hot loop "
                "uses parsed C structures. Godot uses its parsed dictionaries and reuses Camera3D.")
    return {"ok": True, **report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--emit", type=int, choices=SIZES)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--fast", action="store_true", help="Use the native CueGraph view worker")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--worker", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        _warm_worker(args.worker[0], int(args.worker[1]))
        return
    if args.emit:
        sys.stdout.buffer.write(_encode(request(args.emit)))
        return
    if not args.godot or args.rounds < 3:
        parser.error("A Godot executable and at least 3 rounds are required")
    if args.fast and args.out and args.out.resolve() == (ROOT / "evidence/match-godot.json").resolve():
        parser.error("Use a separate output path for the native measurements")
    report = execute(args.godot, args.check, args.rounds, fast=args.fast)
    body = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.out:
        args.out.write_text(body, "utf8")
    print(body, end="")


if __name__ == "__main__":
    main()
