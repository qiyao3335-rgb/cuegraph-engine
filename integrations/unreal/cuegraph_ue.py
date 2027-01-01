"""Read-only Unreal Editor selection previews through a trusted CueGraph zipapp.

Use runpy.run_path from the editor's Python console. See the adjacent README.
This module registers no commands, modifies no actors and installs no callbacks.
"""

from itertools import product
import json
import math
from pathlib import Path
import subprocess


def _file(path):
    p = Path(path)
    if not p.is_absolute() or not p.is_file():
        raise ValueError("Provide an existing absolute path to a trusted local file")
    return p


def _zipapp(explicit):
    if explicit is not None:
        return _file(explicit)
    root = Path(__file__).resolve().parents[2]
    folders = ("bin", "scripts") if (root / "build.py").is_file() else ("scripts", "bin")
    for folder in folders:
        worker = root / folder / "cuegraph.pyz"
        if worker.is_file():
            return worker
    raise ValueError("Missing cuegraph.pyz. Extract the complete bundle, run python -B build.py "
                     "in the source checkout, or pass an absolute pyz path")


def _number(x):
    if type(x) not in (int, float) or not math.isfinite(x):
        raise ValueError("Expected a finite number")
    return x


def _xyz(v):
    if hasattr(v, "x"):
        v = (v.x, v.y, v.z)
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise ValueError("Expected three UE coordinates")
    return [_number(x) for x in v]


def _mapped(v):
    # UE X forward, Y right, Z up. The frame solver uses right = forward × up.
    x, y, z = v
    return [y, z, -x]


class _Selected:
    def __init__(self, actor):
        self.actor = actor
        self.path = actor.get_path_name()
        self.label = actor.get_actor_label(False) or actor.get_name()

    def identity(self):
        return dict(label=self.label, path=self.path)

    def bounds(self):
        # Include non-colliding components and components of Child Actors.
        center, half = self.actor.get_actor_bounds(False, True)
        center, half = _xyz(center), _xyz(half)
        if min(half) < 0:
            raise ValueError("Actor bounds have negative half extents")
        return center, half


def _selected():
    import unreal

    editor = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    selected = sorted((_Selected(a) for a in editor.get_selected_level_actors()),
                      key=lambda item: item.path)
    cameras, subjects = [], []
    for item in selected:
        group = cameras if isinstance(item.actor, unreal.CineCameraActor) else subjects
        group.append(item)
    return cameras, subjects


def _find(subjects, key):
    for item in subjects:
        if item.path == key:
            return item
    matches = [item for item in subjects if item.label == key]
    if len(matches) != 1:
        raise ValueError("Select the actor and use its unique label or full path")
    return matches[0]


def _vectors(subjects, values):
    if values is None:
        return {}
    if not isinstance(values, dict):
        raise ValueError("Pass a mapping from selected actor labels or paths to vectors")
    out = {}
    for key, vector in values.items():
        item = _find(subjects, key)
        if item in out:
            raise ValueError("Multiple vectors for the same actor")
        out[item] = _xyz(vector)
    return out


def _camera(item, viewport, near_cm, far_cm):
    import unreal

    if len(viewport) != 2 or any(type(v) is not int or v <= 0 for v in viewport):
        raise ValueError("Provide the active image width and height in pixels")
    w, h = viewport
    if item.actor.get_editor_property("lookat_tracking_settings").enable_look_at_tracking:
        raise ValueError("Look-at tracking can rotate the camera during retreat")
    component = item.actor.get_cine_camera_component()
    prop = component.get_editor_property
    if prop("projection_mode") != unreal.CameraProjectionMode.PERSPECTIVE:
        raise ValueError("Only a perspective Cine Camera is supported")
    if (prop("overscan") or prop("crop_settings").aspect_ratio
            or prop("lens_settings").squeeze_factor != 1
            or component.get_horizontal_projection_offset()
            or component.get_vertical_projection_offset()):
        raise ValueError("Use a centered lens without overscan, crop or anamorphic squeeze")
    hfov = _number(component.get_horizontal_field_of_view())
    vfov = _number(component.get_vertical_field_of_view())
    if not (0 < hfov < 180 and 0 < vfov < 180):
        raise ValueError("Invalid field of view")
    aspect = math.tan(math.radians(hfov)/2) / math.tan(math.radians(vfov)/2)
    if min(abs(w - h*aspect), abs(h - w/aspect)) > .5:
        raise ValueError(f"Use the active image without bars. Lens aspect is {aspect:.6g}")
    near, far = _number(near_cm), _number(far_cm)
    if near <= 0:
        raise ValueError("Specify a positive near limit in cm")
    if prop("override_custom_near_clipping_plane"):
        near = max(near, _number(prop("custom_near_clipping_plane")))
    if far <= near:
        raise ValueError("Far limit must exceed the effective near limit")
    eye = _xyz(component.get_world_location())
    # Stay close to the origin even in levels using large world coordinates.
    camera = dict(eye=[0, 0, 0], target=_mapped(_xyz(component.get_forward_vector())),
                  up=_mapped(_xyz(component.get_up_vector())), fov_y=vfov,
                  near=near, far=far)
    return eye, camera


def _corners(item, eye, pivots):
    if pivots:
        center = _xyz(item.actor.get_actor_location())
        yield "pivot", [c-e for c, e in zip(center, eye)]
        return
    center, half = item.bounds()
    relative = [c-e for c, e in zip(center, eye)]
    for signs in product((-1, 1), repeat=3):
        yield ("".join("+" if s > 0 else "-" for s in signs),
               [c + s*r for c, s, r in zip(relative, signs, half)])


class CueGraphUE:
    """Each query reads the current selection once and returns plain JSON data."""

    def __init__(self, python, pyz=None):
        self.python = _file(python)
        if self.python.stem.lower().startswith("unrealeditor"):
            raise ValueError("Use standalone Python, not the editor executable")
        self.pyz = _zipapp(pyz)

    def _query(self, task):
        # Never pass project files, asset references or actor names to the worker.
        payload = json.dumps(task, allow_nan=False, separators=(",", ":")).encode("utf-8")
        process = subprocess.run(
            [str(self.python), "-I", "-B", str(self.pyz), "run", "-"],
            input=payload, capture_output=True, timeout=20, cwd=str(self.pyz.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            answer = json.loads(process.stdout)
        except (ValueError, UnicodeError) as exc:
            raise RuntimeError("No valid JSON from the worker. Check Python and the zipapp") from exc
        if not isinstance(answer, dict) or answer.get("ok") is not True or process.returncode:
            code = answer.get("code", "WORKER_FAILED") if isinstance(answer, dict) else "WORKER_FAILED"
            raise RuntimeError(f"CueGraph rejected the query ({code})")
        if answer.get("op") != task["op"]:
            raise RuntimeError("Unexpected CueGraph operation in reply")
        return answer

    @staticmethod
    def selection():
        """Exact paths disambiguate identical editor labels."""
        cameras, subjects = _selected()
        return dict(cameras=[c.identity() for c in cameras],
                    subjects=[s.identity() for s in subjects])

    def frame(self, *, viewport, near_cm, far_cm, insets=(0, 0, 0, 0),
              pivots=False, duration_s=0, velocities_cm_s=None,
              accelerations_cm_s2=None, explain=False):
        """Fit selected world boxes or pivots over a static or accelerating shot."""
        cameras, subjects = _selected()
        if len(cameras) != 1 or not subjects:
            raise ValueError("Select one Cine Camera Actor and at least one subject")
        if type(pivots) is not bool or type(explain) is not bool:
            raise ValueError("pivots and explain must be booleans")
        compact = not (pivots or explain)
        if len(subjects) * (8 if explain and not pivots else 1) > 4096:
            raise ValueError("Selection exceeds 4096 point or box records")
        eye, camera = _camera(cameras[0], viewport, near_cm, far_cm)
        velocities = _vectors(subjects, velocities_cm_s)
        accelerations = _vectors(subjects, accelerations_cm_s2)
        actors = {f"a{i}": item for i, item in enumerate(subjects)}
        points = []
        for key, item in actors.items():
            motion = {}
            if item in velocities:
                motion["v"] = _mapped(velocities[item])
            if item in accelerations:
                motion["a"] = _mapped(accelerations[item])
            if compact:
                center, (hx, hy, hz) = item.bounds()
                xyz = _mapped([c-e for c, e in zip(center, eye)])
                # Reflection changes the centre's sign but never a half size.
                points.append(dict(id=key, xyz=xyz, half=[hy, hz, hx], **motion))
                continue
            for corner, xyz in _corners(item, eye, pivots):
                points.append(dict(id=f"{key}:{corner}", xyz=_mapped(xyz), **motion))
        job = dict(op="frame", camera=camera, viewport=list(viewport), insets=list(insets),
                   points=points, duration=duration_s, explain=explain)
        result = self._query(job)

        def witness(row):
            if row is None:
                return None
            if compact:
                key = row["id"]
                signs = row["corner"]
                corner = ("-" if signs[2] == "+" else "+") + signs[:2]
            else:
                key, corner = row["id"].split(":")
            return dict(actor=actors[key].identity(), corner=corner,
                        edge=row["edge"], time_s=row["t"])

        # Convert just the camera translation back to UE world space.
        suggestion = None
        if result["eye"] is not None:
            x, y, z = result["eye"]
            suggestion = [eye[0] - z, eye[1] + x, eye[2] + y]
        report = dict(ok=True, op="frame", camera=cameras[0].identity(),
                      viewport=job["viewport"], insets_px=job["insets"],
                      fov_y_deg=camera["fov_y"], near_cm=camera["near"], far_cm=camera["far"],
                      current_eye_world_cm=eye, eye_world_cm=suggestion,
                      distance_cm=result["distance"], max_distance_cm=result["max_distance"],
                      limiting=witness(result["limiting"]), blocking=witness(result["blocking"]))
        if suggestion is None:
            report.update(reason=result["reason"], minimum_needed_cm=result["minimum_needed"],
                          maximum_allowed_cm=result["maximum_allowed"])
        elif explain:
            report["subjects"] = {k: v.identity() for k, v in actors.items()}
            for field in ("projections", "end_projections"):
                if field in result:
                    report[field] = [dict(id=p["id"], uv=p["uv"], depth_cm=p["depth"])
                                     for p in result[field]]
        return report

    def sweep(self, *, mover, velocity_cm_s, duration_s, fps, hz,
              target_velocities_cm_s=None, origin_s=0,
              shutter_degrees=None, phase_degrees=None):
        """First contact of the mover's world AABB with other selected boxes."""
        _, subjects = _selected()
        moving = _find(subjects, mover)
        others = [s for s in subjects if s is not moving]
        if not 1 <= len(others) <= 4096:
            raise ValueError("Select a mover and 1 to 4096 other actors")
        velocities = _vectors(others, target_velocities_cm_s)
        targets = {f"a{i}": item for i, item in enumerate(others)}
        boxes = []
        for key, item in targets.items():
            center, half = item.bounds()
            box = dict(id=key, min=[x-r for x, r in zip(center, half)],
                       max=[x+r for x, r in zip(center, half)])
            if item in velocities:
                box["v"] = velocities[item]
            boxes.append(box)
        center, half = moving.bounds()
        # No cross product in this calculation. Retain UE XYZ, including
        # contact normals, exact positions and signed separation vectors.
        job = dict(op="sweep", p=center, half=half, v=_xyz(velocity_cm_s),
                   boxes=boxes, duration=duration_s, explain=True,
                   clock=dict(fps=fps, hz=hz, origin=origin_s))
        if shutter_degrees is not None:
            job["clock"]["shutter_degrees"] = shutter_degrees
        if phase_degrees is not None:
            job["clock"]["phase_degrees"] = phase_degrees
        result = self._query(job)
        result.update(mover=moving.identity(), space="UE world XYZ", units="cm")
        hit = result["collider"]
        if hit is not None:
            result["collider"] = targets[hit].identity()
        else:
            nearest = result["nearest"]
            nearest["collider"] = targets[nearest["collider"]].identity()
        return result
