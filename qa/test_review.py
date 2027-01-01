"""Regression checks for the read-only export review. All media is synthetic."""
import json
from pathlib import Path
import random
import runpy
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skill" / "cuegraph" / "scripts" / "review.py"
with patch.object(sys, "path", sys.path.copy()):
    review = SimpleNamespace(**runpy.run_path(str(SCRIPT)))
    from files import inventory

SCENE = {
    "schema": 1, "fps": 10, "hz": 8000, "window": [20, 22],
    "events": {
        "hit": {"kind": "event", "at": "20.8"},
        "flash": {"kind": "picture", "parent": "hit", "offset": 0, "length": "0.6"},
        "burst": {"kind": "sound", "parent": "hit", "offset": 0, "length": "0.6"},
        "clock": {"kind": "guard", "at": 20, "length": 2, "locked": True},
        "other": {"kind": "sound", "at": 20, "length": "0.1"},
    },
}
FLASH = {"id": "flash", "window": [7, 15], "search": [-4, 4], "region": [0, 0, 32, 18],
         "max_mae": 1, "min_margin": 1}
CLOCK = dict(FLASH, id="clock", region=[32, 0, 32, 18])
BURST = {"id": "burst", "mix_ms": 400, "radius_ms": 300}


class ReviewChecks(unittest.TestCase):
    def test_joint_choices_replay_local_steps_and_verify_the_result(self):
        scene = review.Scene(review.load(ROOT / "example" / "scene.json"))
        raw = subprocess.check_output([sys.executable, "-I", "-B", SCRIPT.with_name("cuegraph.pyz"),
                                       "demo", "solve"], timeout=20)
        chosen = json.loads(raw)
        plan = review.review_plan(scene, chosen)
        ticks = {x["id"]: x["ticks"] for x in plan["changed"] if "ticks" in x}
        self.assertEqual((ticks["trunk"], ticks["rings"], ticks["thud"]), (12, 8, 16000))
        altered = dict(chosen, offsets=[dict(id="rings", ticks=300)])
        self.assertEqual(review.review_plan(scene, altered), plan)
        for field, bad, code in [("base", "old", "STALE_SOLVE"),
                                 ("revision", "old", "SOLVE_REVISION"),
                                 ("local_steps", {"fall": 12, "touch": -2}, "SOLVE_REVISION"),
                                 ("world_steps", {"fall": 12, "touch": 7}, "SOLVE_REVISION")]:
            with self.assertRaises(review.Failure) as caught:
                review.review_plan(scene, dict(chosen, **{field: bad}))
            self.assertEqual(caught.exception.record["code"], code)

    def test_partial_frame_overlap_needs_a_sample_inside_the_event(self):
        scene = review.Scene(dict(schema=1, fps=24, hz=48000, window=[0, 2],
                                  events={"flash": dict(kind="picture", at="21/48", length="6f")}))
        # The event starts at frame 10.5. Frame 11 is the first usable sample.
        with self.assertRaises(review.Failure) as caught:
            review.validate_region(dict(FLASH, window=[5, 11]), scene, (64, 18, 1), 2)
        self.assertEqual(caught.exception.record["code"], "UNRELATED_WINDOW")
        self.assertEqual(review.validate_region(dict(FLASH, window=[5, 12]), scene, (64, 18, 1), 2),
                         (1, 16))

    def test_moving_a_guard_cannot_silently_be_treated_as_zero(self):
        clock = dict(kind="guard", parent="hit", offset=0, length="0.6")
        doc = dict(SCENE, events=dict(SCENE["events"], clock=clock))
        edit = {"base": review.Scene(doc).revision, "shift": {"hit": "2f"}}
        job = dict(scene="scene.json", edit="edit.json", evidence="absent.json",
                   reference="before.mov", observed="after.mov", probes=[FLASH, CLOCK])
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            (folder / "scene.json").write_text(json.dumps(doc), encoding="utf8")
            (folder / "edit.json").write_text(json.dumps(edit), encoding="utf8")
            with self.assertRaises(review.Failure) as caught:
                review.run(job, folder, None)
            self.assertEqual(caught.exception.record["code"], "MOVED_GUARD")
            self.assertEqual(caught.exception.record["id"], "clock")

    def test_reject_supplied_answers_biased_search_and_unrelated_window(self):
        for change, code in [
            ({"expected": 2}, "REGION_FIELDS"),
            ({"search": [0, 4]}, "MOTION_WINDOW"),
            ({"search": [-2, 2]}, "MOTION_WINDOW"),
            ({"window": [4, 8]}, "UNRELATED_WINDOW"),
            ({"region": [0, 0, 65, 1]}, "MOTION_REGION"),
            ({"min_margin": 0}, "REGION_THRESHOLD"),
        ]:
            with self.subTest(change=change):
                with self.assertRaises(review.Failure) as caught:
                    review.validate_region(dict(FLASH, **change), review.Scene(SCENE), (64, 18, 1), 2)
                self.assertEqual(caught.exception.record["code"], code)

    def test_flat_picture_cannot_verify_a_timing_edit(self):
        still = {"flash": [bytes(576)] * 20}
        with self.assertRaises(review.Failure) as caught:
            review.region_test(FLASH, [still, still], 0)
        self.assertEqual(caught.exception.record["code"], "STATIC_REFERENCE")

    def test_silence_periodicity_and_inverted_polarity(self):
        rng = random.Random(11)
        signal = [rng.randrange(-2000, 2001) for _ in range(1000)]
        repeat = signal[:20] * 50
        for a, b, code in [(signal, [0] * 1000, "NO_VARIATION"),
                           (repeat, repeat, "AMBIGUOUS_LAG"),
                           (signal, [-v for v in signal], "POLARITY_REVERSED")]:
            with self.subTest(code=code):
                row = review.transient([a, b], 300, 400, 120, 8000)
                self.assertFalse(row["ok"])
                self.assertEqual(row["code"], code)

    def test_irregular_timestamps_despite_correct_average_rate(self):
        scene = review.Scene(SCENE)
        video = dict(index=0, codec_type="video", width=64, height=18, start_pts=0,
                     avg_frame_rate="10/1", time_base="1/1000", duration_ts=2000)
        meta = {"streams": [video], "packets": [dict(stream_index=0, pts=i*100) for i in range(20)]}
        self.assertEqual(review.validate_clock(meta, scene, False), (64, 18, 0))
        meta["packets"][6]["pts"] += 1
        with self.assertRaises(review.Failure) as caught:
            review.validate_clock(meta, scene, False)
        self.assertEqual(caught.exception.record["code"], "VIDEO_CADENCE")

    def test_cli_rejects_duplicate_input_keys_without_decoder(self):
        proc = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "-"],
                              input=b'{"scene":"a","scene":"b"}', capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["code"], "DUPLICATE_KEY")


def make_clip(ffmpeg, folder, name, delay):
    """Two 32x18 panels at 10 fps. Only the left flash and noise burst move."""
    frames = bytearray()
    for t in range(20):
        left = [16, 41, 227, 98, 177, 255][t-delay-8] if 8 <= t-delay < 14 else 0
        right = (t * 67) % 256
        frames.extend((bytes([left]) * 96 + bytes([right]) * 96) * 18)
    pcm = bytearray(2 * 16000)
    rng = random.Random(42)
    for i in range(4800):
        struct.pack_into("<h", pcm, (6400 + delay*800 + i)*2, rng.randrange(-8000, 8001))
    (folder / "burst.pcm").write_bytes(pcm)
    cmd = [ffmpeg, "-nostdin", "-v", "error", "-n", "-f", "rawvideo", "-pixel_format", "rgb24",
           "-video_size", "64x18", "-framerate", "10", "-i", "pipe:0", "-f", "s16le",
           "-ar", "8000", "-ac", "1", "-i", "burst.pcm", "-c:v", "rawvideo", "-threads:v", "1",
           "-pix_fmt", "rgb24", "-c:a", "pcm_s16le", name]
    subprocess.run(cmd, cwd=folder, input=frames, check=True, timeout=30)


class ReviewExports(unittest.TestCase):
    def test_forward_and_swapped_clips_with_the_same_receipt(self):
        ffmpeg = shutil.which("ffmpeg")
        sibling = "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
        if not ffmpeg or not Path(ffmpeg).with_name(sibling).is_file():
            self.skipTest("Requires ffmpeg and ffprobe in the same directory")
        with TemporaryDirectory(prefix="cuegraph review ") as tmp:
            folder = Path(tmp).resolve()
            make_clip(ffmpeg, folder, "before.mov", 0)
            make_clip(ffmpeg, folder, "after.mov", 2)
            scene = review.Scene(SCENE)
            edit = {"base": scene.revision, "shift": {"hit": "2f"}}
            changed, _ = scene.apply(edit)
            evidence = dict(base=scene.revision, revision=changed.revision,
                            measured={"flash": 2, "burst": 1600, "clock": 0, "other": 0})
            manifest = inventory(folder, ["before.mov", "after.mov"])
            job = dict(scene="scene.json", edit="edit.json", evidence="prior.json",
                       manifest="pins.json", reference="before.mov", observed="after.mov",
                       probes=[FLASH, CLOCK, BURST])
            for filename, obj in [("scene.json", SCENE), ("edit.json", edit), ("prior.json", evidence),
                                  ("pins.json", manifest), ("job.json", job)]:
                (folder / filename).write_text(json.dumps(obj), encoding="utf8")

            def snapshot():
                return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in folder.iterdir()}

            before = snapshot()
            for swap in (False, True):
                with self.subTest(swap=swap):
                    cmd = [sys.executable, "-I", "-B", SCRIPT, "-" if swap else "job.json",
                           "--root", folder, "--ffmpeg", ffmpeg]
                    reversed_job = dict(job, reference="after.mov", observed="before.mov")
                    payload = json.dumps(reversed_job).encode() if swap else None
                    proc = subprocess.run(cmd, input=payload, capture_output=True, timeout=60)
                    self.assertEqual(proc.returncode, 2 if swap else 0, (proc.stdout, proc.stderr))
                    result = json.loads(proc.stdout)
                    self.assertEqual(result["ok"], not swap)
                    self.assertEqual(result["scope"], "selected_signals_only")
                    self.assertEqual(result["prior_observations"], 4)
                    self.assertEqual(result["pinned_files"], 2)
                    self.assertEqual(result["unprobed"], ["other"])
                    by_id = {row["id"]: row for row in result["probes"]}
                    for name, shift in [("flash", 2), ("clock", 0), ("burst", 1600)]:
                        row = by_id[name]
                        self.assertEqual(row["expected"], shift)
                        self.assertEqual(row["measured"], -shift if swap else shift)
                        if swap and shift:
                            self.assertEqual(row["code"], "WRONG_DELAY")
                        else:
                            self.assertTrue(row["ok"])
                    self.assertEqual(before, snapshot())


if __name__ == "__main__":
    unittest.main()
