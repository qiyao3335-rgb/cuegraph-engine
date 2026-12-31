"""Optional Windows native worker tests against the exact Python reference.

Build with tcc -O2 native/view.c -o bin/cuegraph-view.exe. The ordinary
portable suite can run without a compiler or a native executable.
"""
from copy import deepcopy
import json
import math
import os
from pathlib import Path
from random import Random
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from spatial import focus, run

if __package__:
    from .match_godot import request
    from .reference_spatial import cases, tilted, _grid_examples
else:
    from match_godot import request
    from reference_spatial import cases, tilted, _grid_examples


EXE = Path(__file__).resolve().parents[1] / "bin" / "cuegraph-view.exe"


def encoded(job):
    return json.dumps(job, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def batch(jobs):
    return {"op": "batch", "jobs": jobs}


def on_screen(*rows):
    return {"op": "layers", "viewport": [8, 6], "layers": list(rows)}


@unittest.skipUnless(os.name == "nt" and EXE.is_file(), "Build the optional Windows worker")
class NativeViewTests(unittest.TestCase):
    def worker(self, raw, success=True):
        result = subprocess.run([str(EXE)], input=raw, capture_output=True, timeout=15,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, 0 if success else 2,
                         (raw[:100], result.stdout[:240], result.stderr[:200]))
        self.assertEqual(result.stderr, b"")
        data = json.loads(result.stdout)
        self.assertIs(data["ok"], success)
        if not success:
            self.assertTrue(data["code"])
            self.assertIn("field", data)
            self.assertNotIn("results", data)
        return data

    def parity(self, actual, reference, path="root"):
        if isinstance(reference, dict):
            self.assertEqual(actual.keys(), reference.keys(), path)
            for key, val in reference.items():
                self.parity(actual[key], val, path+"."+key)
        elif isinstance(reference, list):
            self.assertEqual(len(actual), len(reference), path)
            for i, (a, b) in enumerate(zip(actual, reference, strict=True)):
                self.parity(a, b, path+f"[{i}]")
        elif type(reference) in (int, float):
            self.assertIn(type(actual), (int, float))
            self.assertTrue(math.isclose(actual, reference, rel_tol=1e-10, abs_tol=1e-8),
                            (path, actual, reference))
        else:
            self.assertEqual(type(actual), type(reference), path)
            self.assertEqual(actual, reference, path)

    def same(self, job):
        reference = ({"ok": True, "op": "batch", "results": [run(x) for x in job["jobs"]]}
                     if job.get("op") == "batch" else run(job))
        result = self.worker(encoded(job))
        self.parity(result, reference)
        return result

    def test_grid_reference_and_oblique_camera(self):
        jobs = [*cases(), tilted(), *_grid_examples()]
        for start in range(0, len(jobs), 64):
            self.same(batch(jobs[start:start+64]))

    def test_shared_workload_every_return_field(self):
        self.same(request(60))

    def check_focus(self, job, name):
        reply = subprocess.run([EXE, "--focus", name], input=encoded(job),
                               timeout=15, check=True, capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        result = json.loads(reply.stdout)
        self.assertEqual(result, focus(job, name))
        return result

    def test_focus_obstruction_vs_frame_vs_missing(self):
        job = request(60)
        for name in ("backdrop", "border", "hidden", "behind", "front", "not present"):
            row = self.check_focus(job, name)
            if name == "border":
                self.assertEqual(row["out_of_frame"], [[0, 60]])
                self.assertEqual(row["occluded_by"], {})
            if name == "hidden":
                self.assertIsNone(row["best"])
                self.assertIn("screen", row["occluded_by"])
                self.assertFalse(row["out_of_frame"])
            self.assertLess(len(encoded(row)), 400)

    def test_focus_64_bits_ties_masks_and_unicode(self):
        name = '镜头\\主角"🌻"'
        item = dict(id=name, rect=[0, 0, 4, 4])
        jobs = [on_screen(item) for _ in range(64)]
        jobs[0] = on_screen()
        jobs[2] = on_screen({**item, "opacity": .3}, {"id":"墙", "rect":[1, 1, 1, 1]})
        jobs[3] = on_screen({**item, "mask":[0, 0, 2, 1]})
        jobs[63] = on_screen(item, {"id":"墙", "rect":[1, 1, 1, 1]})
        result = self.check_focus(batch(jobs), name)
        self.assertEqual(result["incomplete"], [[0, 1], [2, 4], [63, 64]])
        self.assertEqual(result["occluded_by"], {"墙": [[2, 3], [63, 64]]})
        self.assertEqual(result["best"]["index"], 1)
        self.assertEqual(result["masked"], [[3, 4]])
        self.assertEqual(result["faded"], [[2, 3]])

    def test_focus_file_argument_and_missing_query(self):
        with tempfile.TemporaryDirectory(prefix="cuegraph-query-") as folder:
            path = Path(folder) / "视角 🌻.json"
            job = cases()[0]
            path.write_bytes(encoded(job))
            reply = subprocess.run([EXE, "--focus", "ribbon", path], timeout=15,
                                   check=True, capture_output=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(json.loads(reply.stdout), focus(job, "ribbon"))
        for name in ("", " ", "\n", "🌻"*129):
            result = subprocess.run([EXE, "--focus", name], input=encoded(job), timeout=15,
                                    capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(json.loads(result.stdout)["ok"])

    def test_roll_and_off_axis_with_masks(self):
        rng = Random(70013)
        jobs = []
        for _ in range(32):
            vec = lambda: [rng.uniform(-4, 4) for i in range(3)]
            job = tilted()
            job["camera"].update(eye=vec(), target=vec(), up=vec(),
                                 fov_y=rng.uniform(20, 140))
            for obj in job["objects"]:
                obj.update(opacity=rng.random(), center=vec())
                if rng.random() < 0.6:
                    obj["mask"] = [rng.uniform(-90, 80), -50, 200, 200]
            jobs.append(job)
        self.same(batch(jobs))

    def test_depth_order_ties_and_boundaries(self):
        job = cases()[1]
        del job["camera"]["up"]
        job["objects"] = [{"id": str(i), "center": [0, 0, -z], "size": [2, 2]}
                          for i, z in enumerate((0, .99, 1, 1, 20, 20.00001))]
        out = self.same(job)
        self.assertEqual([r["status"] for r in out["items"]],
                         ["behind", "near_clip", "occluded", "full", "occluded", "far_clip"])
        self.assertEqual(out["items"][2]["occluded_by"], ["3"])

    def test_utf8_raw_escapes_and_reordered_fields(self):
        row = {"rect": [0, 0, 1, 1], "id": '軌道\\地面"灯" 🌟 / é'}
        job = {"layers": [row, dict(row, id="遮挡物 🛶")], "viewport": [2, 1], "op": "layers"}
        raw = self.same(job)
        self.assertEqual(raw["items"][0]["occluded_by"], ["遮挡物 🛶"])
        self.parity(self.worker(b"\xef\xbb\xbf"+json.dumps(job).encode()), run(job))
        raw_id = encoded(job).replace(b'"op"', b'"\\u006fp"')
        self.parity(self.worker(raw_id), run(job))

    def test_all_32_layers_and_last_bit(self):
        job = on_screen(*[dict(id=str(i), rect=[0, 0, 8, 6], opacity=.25) for i in range(32)])
        actual = self.same(job)
        self.assertEqual(actual["items"][0]["occluded_by"], [str(i) for i in range(31, 0, -1)])
        self.assertGreater(actual["items"][0]["visible_fraction"], 0)
        self.worker(encoded(on_screen(*job["layers"], dict(id="33", rect=[0, 0, 8, 6]))), False)

    def test_unicode_path_and_contents(self):
        job = on_screen(dict(id="图层 🌻", rect=[2, 2, 4, 4]))
        with tempfile.TemporaryDirectory(prefix="cuegraph-view-") as folder:
            path = Path(folder) / "三维图层 01 🌻.json"
            path.write_bytes(encoded(job))
            output = subprocess.run([EXE, path], check=True, timeout=15, capture_output=True,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.parity(json.loads(output.stdout), run(job))

    def test_empty_layers_full_batch_and_resolution_bound(self):
        job = on_screen()
        job["viewport"] = [1000000, 1000000]
        self.same(batch([job]*64))
        for jobs in ([], [job]*65, [batch([job])]):
            self.worker(encoded(batch(jobs)), False)

    def test_ambiguous_float_gap_falls_back(self):
        exact = on_screen(dict(id="a", rect=[.1, 0, .2, 1]),
                          dict(id="b", rect=[.3, 0, .1, 1]))
        self.assertEqual(run(exact)["items"][0]["occluded_by"], [])
        reply = self.worker(encoded(exact), False)
        self.assertEqual(reply["code"], "SPATIAL_PRECISION")

    def test_invalid_camera_and_no_partial_batch(self):
        for changed in ({"up": [0, 0, 1]}, {"up": [0, 1e-9, 1e8]}, {"fov_y": 180},
                        {"eye": [0, 0, -1]}, {"near": -1}, {"far": 1}, {"target": []}):
            job = cases()[1]
            job["camera"].update(changed)
            self.worker(encoded(batch([cases()[0], job])), False)

    def test_invalid_item_and_schema_rejected(self):
        one = dict(id="x", rect=[0, 0, 2, 2])
        for change in ({"id": ""}, {"id": "  "}, {"id": "x"*129}, {"alpha": 1},
                       {"rect": [0, 1, 0, 2]}, {"mask": [0, 0, -1, 2]}, {"opacity": True},
                       {"opacity": "1"}, {"opacity": 2}, {"opacity": -1}, {"opacity": None}):
            self.worker(encoded(on_screen({**one, **change})), False)
        self.worker(encoded(on_screen(one, deepcopy(one))), False)
        for changed in ({"op": "audit"}, {"viewport": [8.0, 6]}, {"viewport": [-1, 3]},
                        {"viewport": [1, 1000001]}, {"objects": []}, {"camera": {}}, {"out": "x"}):
            self.worker(encoded({**on_screen(), **changed}), False)

    def test_bad_numbers_tokens_and_escaped_duplicate_key(self):
        base = encoded(on_screen({"id": "x", "rect": [0, 0, 2, 2], "opacity": .75}))
        for wrong in (b"00", b"+0", b".2", b"1.", b"NaN", b"-Inf", b"1e", b"1e999",
                      b"1e-999", b"1e-10", b"0." + b"9"*250):
            self.worker(base.replace(b"0.75", wrong), False)
        for value in (b"", b"{}", base[:-1], base+b"{}", base+b"\x00", b"["*8096,
                      base[:-1]+b",}", base.replace(b'"op":', b'"o\\u0070":"layers","op":')):
            self.worker(value, False)

    def test_bounded_document_and_invalid_text(self):
        base = encoded(on_screen(dict(id="x", rect=[1, 1, 2, 2])))
        for bad in (b"\x00", b"\xc0\x80", b"\xe2\x82", b"\xf4\x90\x8a\x84", b"\xed\xa0\x80",
                    b"\\ud800", b"\\udfff", b"\\u00", b"\\u0000", b"\\u200b", b"\\t"):
            self.worker(base.replace(b'"x"', b'"'+bad+b'"'), False)
        err = self.worker(b" "*(4*1024*1024)+base, False)
        self.assertEqual(err["code"], "DOCUMENT_TOO_LARGE")
