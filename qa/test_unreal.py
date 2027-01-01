"""Simulated editor selection and component reads, real CueGraph zipapp calls."""

import json
import math
from pathlib import Path
import runpy
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "integrations" / "unreal" / "cuegraph_ue.py"
CueGraphUE = runpy.run_path(str(BRIDGE))["CueGraphUE"]


def _vector(x, y, z):
    return SimpleNamespace(x=x, y=y, z=z)


class Actor:
    def __init__(self, name, center, half=(0, 0, 0), label=None):
        self.name, self.label = name, label or name
        self.center, self.half = _vector(*center), _vector(*half)
        self.pivot = self.center

    def get_path_name(self):
        return "/Game/Test.Test:PersistentLevel." + self.name

    def get_actor_label(self, create_if_none=True):
        if create_if_none:
            raise AssertionError("Reading a selection must not create labels")
        return self.label

    def get_actor_bounds(self, only_colliding_components, include_from_child_actors=False):
        if only_colliding_components or not include_from_child_actors:
            raise AssertionError("Expected full actor bounds including child actors")
        return self.center, self.half

    def get_actor_location(self):
        return self.pivot


class Component:
    def __init__(self):
        self.eye = _vector(0, 0, 0)
        self.forward, self.up = _vector(1, 0, 0), _vector(0, 0, 1)
        self.hfov = self.vfov = 90
        self.dx = self.dy = 0
        self.props = dict(projection_mode=0, overscan=0,
                          lens_settings=SimpleNamespace(squeeze_factor=1),
                          crop_settings=SimpleNamespace(aspect_ratio=0),
                          override_custom_near_clipping_plane=False)

    def get_editor_property(self, key):
        return self.props[key]

    def get_world_location(self):
        return self.eye

    def get_forward_vector(self):
        return self.forward

    def get_up_vector(self):
        return self.up

    def get_vertical_field_of_view(self):
        return self.vfov

    def get_horizontal_field_of_view(self):
        return self.hfov

    def get_horizontal_projection_offset(self):
        return self.dx

    def get_vertical_projection_offset(self):
        return self.dy


class Camera(Actor):
    def __init__(self):
        # The actor origin is deliberately different from the optical centre.
        super().__init__("Camera", (-200, -300, -400))
        self.component = Component()
        self.tracking = False

    def get_editor_property(self, key):
        if key != "lookat_tracking_settings":
            raise KeyError(key)
        return SimpleNamespace(enable_look_at_tracking=self.tracking)

    def get_cine_camera_component(self):
        return self.component


@unittest.skipUnless((ROOT / "bin" / "cuegraph.pyz").is_file(), "Run python -B build.py first")
class UnrealBridge(unittest.TestCase):
    def setUp(self):
        self.camera = Camera()
        self.lens = self.camera.component
        self.selected = [self.camera]
        token = object()
        editor = SimpleNamespace(get_selected_level_actors=lambda: list(self.selected))
        ue = SimpleNamespace(CineCameraActor=Camera, EditorActorSubsystem=token,
                             CameraProjectionMode=SimpleNamespace(PERSPECTIVE=0),
                             get_editor_subsystem={token: editor}.__getitem__)
        modules = patch.dict(sys.modules, {"unreal": ue})
        modules.start()
        self.addCleanup(modules.stop)
        self.cg = CueGraphUE(sys.executable)

    def frame(self, **changes):
        args = dict(viewport=(800, 800), near_cm=10, far_cm=1200, explain=True)
        args.update(changes)
        return self.cg.frame(**args)

    def test_extracted_bundle_and_explicit_worker_with_spaces(self):
        self.assertEqual(self.cg.pyz, ROOT / "bin" / "cuegraph.pyz")
        self.selected.append(Actor("Mark", (100, 200, 0)))
        with TemporaryDirectory(prefix="CueGraph preview ") as folder:
            root = Path(folder).resolve() / "场景 1" / "cuegraph"
            module = root / "integrations" / "unreal" / BRIDGE.name
            module.parent.mkdir(parents=True)
            copyfile(BRIDGE, module)
            bridge = runpy.run_path(str(module))["CueGraphUE"]
            with self.assertRaisesRegex(ValueError, "Missing cuegraph.pyz"):
                bridge(sys.executable)
            packaged = root / "scripts" / "cuegraph.pyz"
            packaged.parent.mkdir()
            copyfile(self.cg.pyz, packaged)
            client = bridge(sys.executable)
            self.assertEqual(client.pyz, packaged)
            shot = client.frame(viewport=(800, 800), near_cm=10, far_cm=1200, pivots=True)
            self.assertEqual(shot["eye_world_cm"], [-100, 0, 0])
            self.assertEqual(bridge(sys.executable, pyz=self.cg.pyz).pyz, self.cg.pyz)
            with self.assertRaises(ValueError):
                bridge(sys.executable, pyz=root / "missing.pyz")

    def test_eight_corners_right_edge_component_origin_and_local_names(self):
        self.lens.eye = _vector(100, 200, 300)
        target = Actor("Panel", (300, 200, 300), (50, 300, 40), "招牌")
        self.selected.insert(0, target)
        with patch("subprocess.run", wraps=subprocess.run) as worker:
            result = self.frame(insets=(0, 0, 100, 0))
        command = worker.call_args.args[0]
        self.assertEqual(command[1:3], ["-I", "-B"])
        self.assertEqual(command[-2:], ["run", "-"])
        self.assertNotIn("--write", command)
        payload = json.loads(worker.call_args.kwargs["input"])
        self.assertNotIn("招牌", str(payload))
        self.assertNotIn("/Game/", str(payload))
        self.assertEqual(len(payload["points"]), 8)
        self.assertEqual(result["current_eye_world_cm"], [100, 200, 300])
        self.assertEqual(result["eye_world_cm"], [-150, 200, 300])
        self.assertEqual(result["distance_cm"], 250)
        self.assertEqual(result["max_distance_cm"], 950)
        self.assertEqual(result["limiting"]["edge"], "right")
        self.assertEqual(result["limiting"]["actor"]["label"], "招牌")
        row = next(p for p in result["projections"] if p["id"] == "a0:-++")
        self.assertEqual((row["uv"], row["depth_cm"]), ([700, 360], 400))
        self.assertEqual(self.lens.eye, _vector(100, 200, 300))
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)

    def test_compact_motion_matches_corners_and_reduces_json_bytes(self):
        self.lens.eye = _vector(100, 200, 300)
        panels = [Actor(f"Panel{i:02d}", (300+10*i, 200+3*i, 300), (50, 300, 40))
                  for i in range(16)]
        self.selected.extend(panels)
        args = dict(insets=(0, 0, 100, 0), duration_s=1,
                    velocities_cm_s={p.label: (0, 50, 0) for p in panels},
                    accelerations_cm_s2={p.label: (0, -100, 0) for p in panels})
        with patch("subprocess.run", wraps=subprocess.run) as worker:
            small = self.frame(explain=False, **args)
            full = self.frame(explain=True, **args)
        for field, value in small.items():
            self.assertEqual(value, full[field], field)
        self.assertEqual(small["limiting"]["time_s"], .5)
        self.assertEqual(small["limiting"]["corner"], "-+-")
        self.assertEqual(small["blocking"]["corner"], "+--")
        raw = [call.kwargs["input"] for call in worker.call_args_list]
        a, b = map(json.loads, raw)
        self.assertEqual((len(a["points"]), len(b["points"])), (16, 128))
        self.assertEqual(a["points"][0], dict(id="a0", xyz=[0, 0, -200], half=[300, 40, 50],
                                             v=[50, 0, 0], a=[-100, 0, 0]))
        # Reconstruct the old default request with the same explain flag.
        b["explain"] = False
        expanded_bytes = len(json.dumps(b, separators=(",", ":")).encode("utf-8"))
        self.assertLess(len(raw[0]), expanded_bytes)

    def test_compact_world_box_with_roll(self):
        self.lens.eye = _vector(100, 200, 300)
        self.lens.forward, self.lens.up = _vector(0, 1, 0), _vector(1, 0, 0)
        self.selected.append(Actor("Plank", (100, 250, 340), (10, 5, 70)))
        small = self.frame(explain=False)
        full = self.frame()
        self.assertEqual(small["eye_world_cm"], [100, 135, 300])
        self.assertEqual(small["eye_world_cm"], full["eye_world_cm"])
        self.assertEqual(small["limiting"]["edge"], "right")
        # The two UE X signs tie on this plane. Both project to its right edge.
        self.assertEqual(small["limiting"]["corner"][1:], "-+")
        corner = "a0:" + small["limiting"]["corner"]
        projected = next(p for p in full["projections"] if p["id"] == corner)
        self.assertEqual(projected["uv"][0], 800)

    def test_roll_and_pivot_in_large_world(self):
        self.lens.eye = _vector(10**12, -10**12, 300)
        self.lens.forward, self.lens.up = _vector(0, 1, 0), _vector(1, 0, 0)
        pin = Actor("Pin", (0, 0, 0))
        pin.pivot = _vector(10**12 + 50, -10**12 + 100, 500)
        self.selected.append(pin)
        result = self.frame(pivots=True)
        self.assertEqual(result["distance_cm"], 100)
        self.assertEqual(result["eye_world_cm"], [10**12, -10**12-100, 300])
        self.assertEqual(result["projections"][0]["uv"], [800, 300])

    def test_active_aspect_and_custom_near_limit(self):
        self.lens.hfov = math.degrees(2 * math.atan(16/9))
        self.lens.props.update(override_custom_near_clipping_plane=True,
                               custom_near_clipping_plane=125)
        self.selected.append(Actor("Mark", (50, 100, 0)))
        with self.assertRaisesRegex(ValueError, "aspect"):
            self.frame()
        result = self.frame(viewport=(1600, 900), pivots=True)
        self.assertEqual(result["near_cm"], 125)
        self.assertEqual(result["distance_cm"], 75)
        self.assertEqual(result["limiting"]["edge"], "near")
        self.assertEqual(result["projections"][0]["uv"], [1160, 450])

    def test_motion_peak_between_endpoints(self):
        self.selected.append(Actor("Ball", (100, 0, 0)))
        result = self.frame(pivots=True, duration_s=1, velocities_cm_s={"Ball": (0, 0, 800)},
                            accelerations_cm_s2={"Ball": (0, 0, -1600)})
        self.assertEqual(result["distance_cm"], 100)
        self.assertEqual(result["limiting"]["time_s"], .5)
        self.assertEqual(result["limiting"]["edge"], "top")
        self.assertEqual(result["projections"], result["end_projections"])
        with self.assertRaisesRegex(RuntimeError, "MOTION_DURATION"):
            self.frame(velocities_cm_s={"Ball": (1, 0, 0)})

    def test_impossible_crop_has_no_position(self):
        self.selected.append(Actor("Left", (100, -40, 10)))
        result = self.frame(insets=(400, 0, 0, 0))
        self.assertEqual(result["reason"], "FIXED_EDGE")
        self.assertEqual(result["blocking"]["actor"]["label"], "Left")
        self.assertIsNone(result["eye_world_cm"])
        self.assertIsNone(result["distance_cm"])

    def test_moving_target_contact_between_frames_and_sound_clock(self):
        self.selected += [Actor("Cart", (10, 0, 0), (2, 1, 1)),
                          Actor("Gate", (35, 0, 0), (3, 2, 2))]
        result = self.cg.sweep(mover="Cart", velocity_cm_s=(1000, 0, 0), duration_s=1,
                               target_velocities_cm_s={"Gate": (40, 0, 0)},
                               fps=24, hz=48000, origin_s="1/2")
        self.assertEqual(result["collider"]["label"], "Gate")
        self.assertEqual((result["time_exact"], result["exit_exact"]), ("1/48", "1/32"))
        self.assertEqual(result["position_exact"], ["185/6", "0", "0"])
        self.assertEqual(result["normal"], [-1, 0, 0])
        clock = result["clock"]
        self.assertEqual(clock["at_s"], "25/48")
        self.assertEqual((clock["frame"]["next"], clock["frame"]["count_inside"]), (13, 0))
        self.assertEqual(clock["sample"]["first_inside"], 25000)
        self.assertEqual(clock["sample"]["count_inside"], 501)
        self.assertNotIn("exposure", clock)

    def test_exact_shutter_phase_changes_exposure_only(self):
        self.selected += [Actor("Cart", (10, 0, 0), (2, 1, 1)),
                          Actor("Gate", (35, 0, 0), (3, 2, 2))]
        args = dict(mover="Cart", velocity_cm_s=(1000, 0, 0), duration_s=1,
                    target_velocities_cm_s={"Gate": (40, 0, 0)},
                    fps=24, hz=48000, origin_s="1/2")
        early = self.cg.sweep(**args, shutter_degrees=180)
        later = self.cg.sweep(**args, shutter_degrees="360/2", phase_degrees="270/2")
        self.assertEqual(early["clock"].pop("exposure")["frames"], 0)
        seen = later["clock"].pop("exposure")
        self.assertEqual((seen["first"], seen["last"], seen["frames"]), (12, 12, 1))
        self.assertEqual((seen["phase_degrees"], seen["exposed_s"], seen["fraction"]),
                         ("135", "1/96", "1"))
        self.assertEqual(early, later)
        with self.assertRaisesRegex(RuntimeError, "SHUTTER_REQUIRED"):
            self.cg.sweep(**args, phase_degrees=0)
        with self.assertRaisesRegex(RuntimeError, "SHUTTER_INTERVAL"):
            self.cg.sweep(**args, shutter_degrees=180, phase_degrees=181)

    def test_duplicate_labels_path_tie_break_and_refresh(self):
        cart = Actor("Cart", (0, 0, 0), (2, 2, 2))
        a = Actor("A", (0, 15, 0), (1, 1, 1), "Panel")
        z = Actor("Z", (0, 15, 0), (1, 1, 1), "Panel")
        self.selected[:] = [z, cart, a]
        args = dict(velocity_cm_s=(0, 120, 0), duration_s=1, fps="30000/1001", hz=48000)
        with self.assertRaisesRegex(ValueError, "unique label"):
            self.cg.sweep(mover="Panel", **args)
        path = self.cg.selection()["subjects"][0]["path"]
        self.assertEqual(path, a.get_path_name())
        hit = self.cg.sweep(mover=cart.get_path_name(), **args)
        self.assertEqual(hit["collider"]["path"], path)
        self.assertEqual(hit["faces"], ["-y"])
        self.assertEqual(hit["clock"]["frame"]["next"], 3)
        self.selected.remove(a)
        z.center = _vector(10, 15, 0)
        miss = self.cg.sweep(mover="Cart", **args)
        self.assertIsNone(miss["collider"])
        self.assertIsNone(miss["clock"])
        self.assertEqual(miss["nearest"]["collider"]["path"], z.get_path_name())
        self.assertEqual(miss["nearest"]["distance"], 7)

    def test_unsupported_camera_or_ambiguous_request_fails_before_worker(self):
        with patch("subprocess.run") as worker:
            with self.assertRaises(ValueError):
                self.frame()
            mark = Actor("Mark", (100, 10, 10))
            self.selected.append(mark)
            for key, value in (("projection_mode", 1), ("overscan", .1),
                               ("lens_settings", SimpleNamespace(squeeze_factor=2)),
                               ("crop_settings", SimpleNamespace(aspect_ratio=1.85))):
                with self.subTest(key=key), patch.dict(self.lens.props, {key: value}):
                    with self.assertRaises(ValueError):
                        self.frame()
            for obj, key in ((self.lens, "dx"), (self.lens, "dy"), (self.camera, "tracking")):
                with patch.object(obj, key, 1), self.assertRaises(ValueError):
                    self.frame()
            with self.assertRaises(ValueError):
                self.frame(velocities_cm_s={"Mark": [1, 0, 0], mark.get_path_name(): [0, 0, 0]})
            with self.assertRaises(ValueError):
                self.frame(velocities_cm_s={"Missing": (1, 0, 0)})
            with self.assertRaises(ValueError):
                self.frame(near_cm=float("nan"))
            with self.assertRaises(ValueError):
                CueGraphUE("python")
            worker.assert_not_called()


if __name__ == "__main__":
    unittest.main()
