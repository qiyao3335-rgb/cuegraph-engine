"""Geometry, validation and reference checks. No external runtime required."""
from copy import deepcopy
import json
import math
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from spatial import MAX_ITEMS, run

if __package__:
    from .reference_spatial import cases, grid_checks, tilted
else:
    from reference_spatial import cases, grid_checks, tilted


def layer(name, *rect, **extra):
    return dict(id=name, rect=list(rect), **extra)


def screen(*layers, viewport=(8, 6)):
    return dict(op="layers", viewport=list(viewport), layers=list(layers))


class SpatialTests(unittest.TestCase):
    def check(self, job):
        original = deepcopy(job)
        result = run(job)
        self.assertTrue(result["ok"], result)
        self.assertEqual(job, original)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertLessEqual(result["occupied_area"], math.prod(job["viewport"]))
        return {o["id"]: o for o in result["items"]}

    def invalid(self, job, code):
        result = run(job)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "SPATIAL_" + code)
        self.assertIn("field", result)
        json.dumps(result, allow_nan=False)

    def test_layers_example(self):
        rows = self.check(cases()[0])
        self.assertEqual(list(rows), ["back", "label", "veil", "wall", "ribbon"])
        self.assertEqual(rows["back"]["visible_area"], 22)
        self.assertEqual(rows["back"]["visible_fraction"], 22/48)
        self.assertEqual(rows["back"]["occluded_area"], 26)
        self.assertEqual(rows["label"]["status"], "occluded")
        self.assertEqual(rows["label"]["occluded_by"], ["wall"])
        self.assertFalse(rows["label"]["visible"])
        ribbon = rows["ribbon"]
        self.assertEqual([ribbon[k] for k in ("area", "in_frame_area", "coverage_area",
                                              "visible_area")], [20, 9, 4, 2])

    def test_overlapping_opaque_fronts_do_not_double_subtract(self):
        rows = self.check(screen(layer("back", 0, 0, 8, 6),
                                 layer("left", 0, 0, 5, 6),
                                 layer("middle", 2, 0, 4, 6)))
        self.assertEqual(rows["back"]["occluded_area"], 36)
        self.assertEqual(rows["back"]["occluded_by"], ["middle", "left"])
        self.assertEqual(rows["left"]["visible_area"], 12)

    def test_partial_opacity_multiplies_transmittance(self):
        job = screen(*(layer(name, 0, 0, 1, 1, opacity=.5) for name in "abc"), viewport=(1, 1))
        rows = self.check(job)
        self.assertEqual([r["visible_area"] for r in rows.values()], [.125, .25, .5])
        self.assertEqual(rows["a"]["occluded_area"], .375)
        self.assertEqual(rows["a"]["occluded_by"], ["c", "b"])
        self.assertEqual(run(job)["occupied_area"], .875)

    def test_transparent_masked_and_boundary(self):
        rows = self.check(screen(layer("x", 0, 0, 8, 6),
                                 layer("ghost", 0, 0, 8, 6, opacity=0),
                                 layer("cut", 0, 0, 8, 6, mask=[-1, 2, 1, 1]),
                                 layer("touch", 8, 1, 3, 1)))
        self.assertEqual([r["status"] for r in rows.values()],
                         ["full", "transparent", "masked", "offscreen"])
        self.assertEqual(rows["x"]["occluded_by"], [])

    def test_one_pixel_viewport_and_subpixel_edges(self):
        rows = self.check(screen(layer("thin", -.1, 0, .3, 1),
                                 layer("clip", .1, 0, .1, 1), viewport=(1, 1)))
        self.assertEqual(rows["thin"]["visible_area"], .1)
        self.assertEqual(rows["thin"]["visible_fraction"], 1/3)
        self.assertEqual(rows["clip"]["visible_fraction"], 1)

    def test_project_example(self):
        rows = self.check(cases()[1])
        near, far = rows["near"], rows["far"]
        self.assertEqual(near["rect"], far["rect"])
        self.assertEqual(far["screen"], [4, 3])
        self.assertEqual(far["occluded_by"], ["near"])
        self.assertFalse(far["visible"])
        self.assertEqual(rows["edge"]["screen"], [8, 3])
        self.assertEqual(rows["edge"]["visible_fraction"], .5)
        self.assertEqual(rows["outside"]["status"], "offscreen")
        self.assertEqual(rows["behind"]["status"], "behind")
        self.assertIsNone(rows["behind"]["screen"])
        self.assertEqual(rows["clipped"]["status"], "near_clip")
        self.assertEqual(near["visible_fraction"], 1)

    def test_depth_bounds_and_ties(self):
        job = cases()[1]
        job["objects"] = [dict(id=str(i), center=[0, 0, -d], size=[2, 2])
                          for i, d in enumerate((0, .9999, 1, 1, 20, 20.0001))]
        rows = self.check(job)
        self.assertEqual([r["status"] for r in rows.values()],
                         ["behind", "near_clip", "occluded", "full", "occluded", "far_clip"])
        self.assertEqual(rows["4"]["occluded_by"], ["3"])
        self.assertIsNone(rows["5"]["rect"])

    def test_center_behind_eye_and_outside_frame_do_not_block(self):
        job = cases()[1]
        job["objects"][0]["opacity"] = .25
        job["objects"][0]["mask"] = [3, 2, 1, 2]
        rows = self.check(job)
        self.assertEqual(rows["far"]["visible_area"], 3.5)
        self.assertEqual(rows["near"]["visible_area"], .5)
        self.assertEqual(rows["far"]["occluded_by"], ["near"])

    def test_known_oblique_projection(self):
        rows = self.check(tilted())
        for name, point in [("anchor", [159.5, 90.5]),
                            ("side", [194.832687, 148.493149]),
                            ("high", [69.667633, 15.199338])]:
            for actual, expected in zip(rows[name]["screen"], point, strict=True):
                self.assertAlmostEqual(actual, expected, delta=.0003)
        self.assertEqual(rows["behind"]["status"], "behind")
        self.assertEqual(rows["offscreen"]["status"], "offscreen")

    def test_large_screen_and_empty_input(self):
        self.assertEqual(self.check(screen()), {})
        n = 1_000_000
        row = self.check(screen(layer("large", 0, 0, n, n), viewport=(n, n)))["large"]
        self.assertEqual(row["visible_area"], n**2)

    def test_camera_validation(self):
        for change, code in [({"target": [0, 0, 0]}, "BASIS"), ({"up": [0, 0, 1]}, "BASIS"),
                             ({"near": 0}, "CLIP"), ({"near": 20}, "CLIP"),
                             ({"fov_y": 180}, "FOV"), ({"fov_y": 0}, "FOV"),
                             ({"eye": [0, 0]}, "VECTOR"), ({"foo": "bar"}, "FIELDS")]:
            with self.subTest(change=change):
                job = cases()[1]
                job["camera"].update(change)
                self.invalid(job, code)

    def test_strict_inputs(self):
        self.invalid(None, "OP")
        self.invalid({"op": "draw"}, "OP")
        self.invalid(dict(screen(), viewport=[True, 2]), "VIEWPORT")
        self.invalid(dict(screen(), viewport=[0, 4]), "VIEWPORT")
        self.invalid(dict(screen(), layers=[{}]*(MAX_ITEMS+1)), "COUNT")
        self.invalid(screen(layer("a", 0, 0, 0, 1)), "SIZE")
        self.invalid(screen(layer("a", 0, 0, 1, 1, mask=[1, 2, -3, 1])), "SIZE")
        self.invalid(screen(layer("a", 0, 0, 1, 1, opacity=1.1)), "OPACITY")
        self.invalid(screen(layer("a", 0, 0, 1, 1, color="bad")), "FIELDS")
        self.invalid(screen(*[layer("same", 0, 0, 1, 1)]*2), "ID")
        for bad in (math.nan, math.inf, -math.inf, False, None, {}, 10**80, "0.1"):
            self.invalid(screen(layer("a", bad, 0, 1, 1)), "NUMBER")

    def test_reference_grid_and_ray_casts(self):
        checks = grid_checks()
        self.assertEqual(checks["jobs"], 98)
        self.assertEqual(checks["max_abs_area_error"], 0.0)
