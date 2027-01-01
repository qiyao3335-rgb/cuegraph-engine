"""Exercise the read-only preview in a fresh, isolated Blender process.

python -I -B qa/probe_blender.py --blender ABSOLUTE_PATH [--pyz ABSOLUTE_PATH]
No input blend file, rendered images, saved scenes or persistent add-ons.
"""

import argparse
import json
from math import isfinite, pi
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
MARKER = "CG_BLENDER_PROBE "


class ProbeError(Exception):
    pass


def require(valid, message):
    if not valid:
        raise ProbeError(message)


def _inside(python, pyz, report):
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    require(bpy.app.background and not bpy.data.filepath and "--factory-startup" in sys.argv
            and "--disable-autoexec" in sys.argv, "factory process required")
    preview = runpy.run_path(str(ROOT / "integrations/blender/cuegraph_blender.py"))["preview"]
    scene = bpy.data.scenes.new("Probe")
    ctx = bpy.context
    ctx.window.scene = scene
    render = scene.render
    render.resolution_percentage = 50  # Preview uses native pixels.
    scene.frame_set(37, subframe=.25)
    lens = bpy.data.cameras.new("Lens")
    cam = bpy.data.objects.new("Shot", lens)
    scene.collection.objects.link(cam)
    scene.camera = cam
    # Only the independent observer moves. It is never linked to the scene.
    observer = bpy.data.objects.new("Projection observer", lens)
    mesh = bpy.data.meshes.new("Unit box")
    mesh.from_pydata([(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], [],
                     [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
                      (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    mesh.update()
    sign = bpy.data.objects.new("Sign 甲", mesh)
    post = bpy.data.objects.new("Post", mesh)
    group = bpy.data.collections.new("Subjects")
    scene.collection.children.link(group)
    for obj in (sign, post):
        group.objects.link(obj)
    scene.collection.objects.link(sign)  # Two collection links, one subject.
    ctx.view_layer.update()
    report.update(blender=bpy.app.version_string, fits=0, impossible=0, rejected=0,
                  unchanged=0, projections=0, max_px_outside=0.0, max_depth_outside=0.0,
                  nearer_cut_px=0.0, beyond_max_cut_px=0.0)

    def select(*objects):
        for obj in ctx.view_layer.objects:
            obj.select_set(obj in objects)
        ctx.view_layer.objects.active = objects[0] if objects else None

    def setup(label, size=(1000, 1000), fit="VERTICAL", pixels=(1, 1), shift=(0, 0)):
        report["case"] = label
        render.resolution_x, render.resolution_y = size
        render.pixel_aspect_x, render.pixel_aspect_y = pixels
        lens.sensor_width, lens.sensor_height, lens.lens = 36, 24, 12
        lens.sensor_fit = fit
        lens.shift_x, lens.shift_y = shift
        lens.clip_start, lens.clip_end = .125, 40
        cam.location = cam.rotation_euler = (0, 0, 0)
        cam.scale = (1, 1, 1)
        sign.location = (0, 0, -3)
        sign.scale, sign.rotation_euler = (.5, .5, .5), (0, 0, 0)
        post.location = (100, 0, 20)  # Deliberately out of frame when unselected.
        select(sign, cam)

    def snapshot():
        def ptr(o):
            return o.as_pointer() if o is not None else None

        def state(o):
            return (ptr(o), o.name, ptr(o.data), ptr(o.parent), o.mode,
                    tuple(tuple(row) for row in o.matrix_world),
                    tuple(sorted(ptr(c) for c in o.users_collection)))

        return dict(scene=ptr(ctx.scene), frame=(scene.frame_current, scene.frame_subframe),
                    camera=ptr(scene.camera), active=ptr(ctx.view_layer.objects.active),
                    selected=sorted(map(ptr, ctx.selected_objects)),
                    objects=sorted(map(state, bpy.data.objects)),
                    links=sorted((ptr(c), sorted(map(ptr, c.objects)), sorted(map(ptr, c.children)))
                                 for c in [scene.collection, *bpy.data.collections]),
                    lens=(lens.type, lens.sensor_fit, lens.lens, lens.sensor_width, lens.sensor_height,
                          lens.shift_x, lens.shift_y, lens.clip_start, lens.clip_end),
                    render=(render.resolution_x, render.resolution_y, render.resolution_percentage,
                            render.pixel_aspect_x, render.pixel_aspect_y, render.use_border,
                            render.use_multiview), file=bpy.data.filepath)

    def call(reject=False, **options):
        ctx.view_layer.update()
        before = snapshot()
        try:
            reply = preview(python, pyz, **options)
        except ValueError:
            if not reject:
                raise
            report["rejected"] += 1
            return
        finally:
            ctx.view_layer.update()
            after = snapshot()
            changed = [key for key in before if before[key] != after[key]]
            require(not changed, "modified " + ",".join(changed))
            report["unchanged"] += 1
        require(not reject, "accepted invalid request")
        require(reply["ok"] is True and reply["viewport"] == [render.resolution_x, render.resolution_y],
                "unexpected viewport or status")
        require(reply["subjects"] == sum(o.type == "MESH" for o in ctx.selected_objects),
                "selected mesh count")
        json.dumps(reply, allow_nan=False)
        return reply

    def shot(insets=(0, 0, 0, 0), duration=0, motion=None, impossible=None):
        result = call(insets=insets, duration_s=duration, motion=motion)
        low, high = result["distance"], result["max_distance"]
        if impossible:
            require(low is None and high is None and result["eye_world"] is None
                    and result["reason"] == impossible, "wrong infeasible interval")
            report["impossible"] += 1
            return result
        require(low is not None and 0 <= low <= high, "expected a nonempty interval")
        pose = cam.matrix_world.normalized()
        initial, back = pose.translation.copy(), pose.col[2].xyz
        require((Vector(result["eye_world"]) - (initial + low*back)).length < 2e-5,
                "wrong world eye")
        w, h = result["viewport"]
        l, t, r, b = insets
        times = {duration*i/16 for i in range(17)}
        for key in ("limiting", "blocking"):
            if result[key] is not None:
                times.add(result[key]["t"])
        samples = []
        for obj in ctx.selected_objects:
            if obj.type != "MESH":
                continue
            move = (motion or {}).get(obj.name, {})
            v, a = (Vector(move.get(k, (0, 0, 0))) for k in ("v", "a"))
            for i, corner in enumerate(obj.bound_box):
                world = obj.matrix_world @ Vector(corner)
                for sec in sorted(times):
                    samples.append((obj.name, i, sec, world + v*sec + a*(sec*sec/2)))

        def project(distance, field=None):
            camera_pose = pose.copy()
            camera_pose.translation = (Vector(result["eye_world"]) if field == "limiting"
                                       else initial + distance*back)
            observer.matrix_world = camera_pose
            px = dz = 0.0
            witness = result[field] if field else None
            touched = False
            eps = 3e-6*max(1, distance)
            for name, index, sec, position in samples:
                u, v, z = world_to_camera_view(scene, observer, position)
                require(all(map(isfinite, (u, v, z))), "nonfinite host projection")
                x, y = w*u, h*(1-v)
                px = max(px, l-x, x-(w-r), t-y, y-(h-b))
                dz = max(dz, lens.clip_start-z, z-lens.clip_end)
                if witness and (name, index, sec) == (witness["object"], witness["corner"], witness["t"]):
                    edge = witness["edge"]
                    error = {"left": x-l, "right": w-r-x, "top": y-t, "bottom": h-b-y,
                             "near": z-lens.clip_start, "far": lens.clip_end-z}[edge]
                    touched = abs(error) <= (eps if edge in ("near", "far") else .01)
            if field:
                require(px <= .01 and dz <= eps, f"projection outside by {px:g}px, {dz:g} depth")
                require(touched or (field == "limiting" and low == 0 and not witness),
                        "wrong " + field + " contact")
                report["projections"] += len(samples)
                report["max_px_outside"] = max(report["max_px_outside"], px)
                report["max_depth_outside"] = max(report["max_depth_outside"], dz)
            return px, dz

        project(low, "limiting")
        project(high, "blocking")
        if low > 0:
            px, dz = project(max(0, low-.01))
            require(px > .01 or dz > .0001, "smaller retreat still fits")
            report["nearer_cut_px"] = max(report["nearer_cut_px"], px)
        px, dz = project(high+.01)
        require(px > .01 or dz > .0001, "larger retreat still fits")
        report["beyond_max_cut_px"] = max(report["beyond_max_cut_px"], px)
        report["fits"] += 1
        return result

    setup("landscape", (1920, 1080), "HORIZONTAL")
    cam.location, cam.rotation_euler = (3, -2, 4.5), (.27, -.31, .22)
    lens.lens = 32
    ctx.view_layer.update()
    sign.location = cam.matrix_world @ Vector((1.15, .5, -3))
    sign.rotation_euler, sign.scale = (.43, -.21, .3), (1.8, .5, .9)
    post.location = cam.matrix_world @ Vector((-1, .2, -5))
    post.scale = (.5, .4, .2)
    select(sign, post, cam)
    shot((120, 90, 320, 160))

    setup("portrait_shift", (1080, 1920), "AUTO", shift=(.16, -.09))
    lens.lens = 28
    sign.location, sign.scale = (-.9, .3, -2), (.7, .9, .3)
    shot((50, 140, 100, 210))

    setup("nonsquare_shift", (1280, 720), pixels=(2, 1), shift=(-.11, .07))
    lens.lens = 28
    sign.location, sign.scale = (2, .35, -2.3), (1.3, .9, .5)
    shot((90, 84, 150, 216))

    setup("arc")
    sign.location, sign.scale = (0, 0, -2), (.25, .5, .25)
    result = shot(duration=1, motion={sign.name: dict(v=[0, 8, 0], a=[0, -16, 0])})
    require(abs(result["distance"]-.75) < 1e-5 and result["limiting"]["t"] == .5,
            "missed the mid-shot peak")
    report["arc_peak_s"] = result["limiting"]["t"]

    setup("world_motion", (1440, 1080), "AUTO")
    lens.lens = 18
    cam.location, cam.rotation_euler = (1, -2, .5), (0, -pi/2, 0)
    ctx.view_layer.update()
    sign.location = cam.matrix_world @ Vector((.5, 0, -3))
    sign.scale = (.25, .25, .3)
    post.location = cam.matrix_world @ Vector((-1, -.2, -4))
    post.scale = (.25, .25, .25)
    select(sign, post)
    result = shot(duration=1, motion={sign.name: dict(v=[0, 0, 4]), post.name: dict(a=[1, 0, 0])})
    require(result["limiting"]["object"] == sign.name and result["limiting"]["edge"] == "right"
            and result["blocking"]["object"] == post.name and result["blocking"]["edge"] == "far"
            and result["limiting"]["t"] == result["blocking"]["t"] == 1, "wrong motion basis")

    setup("right_band")
    sign.location, sign.scale = (3, 0, -2), (.5, .25, .25)
    result = shot((750, 0, 0, 0))
    require(abs(result["distance"]-1.75) < 1e-5 and abs(result["max_distance"]-2.75) < 1e-5,
            "wrong band")
    report["case"] = "disjoint"
    sign.scale.x = 1
    shot((750, 0, 0, 0), impossible="BOUNDS_DISJOINT")
    report["case"] = "fixed_side"
    sign.location.x = -.5
    shot((500, 0, 0, 0), impossible="FIXED_EDGE")

    setup("near_clip")
    lens.clip_start = .5
    sign.location, sign.scale = (0, 0, -.125), (.015625, .015625, .0625)
    require(abs(shot()["distance"]-.4375) < 1e-6, "wrong near clip")
    setup("already_fits")
    require(shot()["distance"] == 0, "unnecessary camera motion")
    require(report["nearer_cut_px"] > .01 and report["beyond_max_cut_px"] > .01,
            "no observed edge crossing")

    setup("empty_selection")
    select(cam)
    call(reject=True)
    select(sign)
    for label, owner, key, value in (
            ("no_camera", scene, "camera", None), ("ortho", lens, "type", "ORTHO"),
            ("border", render, "use_border", True), ("multiview", render, "use_multiview", True),
            ("mirror", cam, "scale", (-1, 1, 1))):
        report["case"] = label
        old = getattr(owner, key)
        old = old.copy() if key == "scale" else old
        setattr(owner, key, value)
        call(reject=True)
        setattr(owner, key, old)
    report["case"] = "unknown_motion"
    call(reject=True, duration_s=1, motion={"missing": {"v": [1, 0, 0]}})
    report["case"] = "empty_insets"
    call(reject=True, insets=(500, 0, 500, 0))
    report["case"] = "sheared_camera"
    rig = bpy.data.objects.new("Nonuniform parent", None)
    group.objects.link(rig)
    rig.scale = (2, 1, 1)
    cam.parent = rig
    cam.rotation_euler.z = .5
    ctx.view_layer.update()
    axes = cam.matrix_world.to_3x3().normalized().col
    require(abs(axes[0].dot(axes[1])) > .1, "fixture has no shear")
    call(reject=True)
    cam.parent = None
    cam.rotation_euler.z = 0
    report["case"] = "empty_mesh"
    empty = bpy.data.objects.new("Empty mesh", bpy.data.meshes.new("No vertices"))
    group.objects.link(empty)
    ctx.view_layer.update()
    select(empty)
    call(reject=True)
    report["case"] = "geometry_nodes"
    select(sign)
    sign.modifiers.new("Node modifier", "NODES")
    call(reject=True)
    report["case"] = "edit_mode"
    select(post)
    bpy.ops.object.mode_set(mode="EDIT")
    require(post.mode == "EDIT", "fixture not in edit mode")
    call(reject=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    require(not bpy.data.filepath, "unexpected file association")
    report.pop("case")
    report["ok"] = True


def _emit(data, prefix=""):
    print(prefix + json.dumps(data, separators=(",", ":"), allow_nan=False), flush=True)


def _driver():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", type=Path, required=True)
    parser.add_argument("--pyz", type=Path)
    args = parser.parse_args()
    cmd = [str(args.blender.resolve(strict=True)), "--background", "--factory-startup",
           "--disable-autoexec", "--python-exit-code", "2", "--python", str(Path(__file__).resolve()),
           "--", sys.executable]
    if args.pyz:
        cmd.append(str(args.pyz.resolve(strict=True)))
    with TemporaryDirectory(prefix="cg-blender-preview-") as td:
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for key in ("TEMP", "TMP", "APPDATA", "LOCALAPPDATA", "XDG_CACHE_HOME",
                    "XDG_CONFIG_HOME", "BLENDER_USER_RESOURCES"):
            env[key] = td
        proc = subprocess.run(cmd, env=env, cwd=td, timeout=90, capture_output=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    records = [json.loads(line[len(MARKER):]) for line in proc.stdout.splitlines()
               if line.startswith(MARKER.encode())]
    if len(records) != 1:
        return dict(ok=False, error="missing host report", status=proc.returncode)
    result = records[0]
    if proc.returncode:
        result.update(ok=False, status=proc.returncode)
    return result


if __name__ == "__main__":
    if "--" in sys.argv and "bpy" in sys.modules:
        arguments = sys.argv[sys.argv.index("--")+1:]
        state = dict(ok=False, case="startup")
        try:
            _inside(arguments[0], arguments[1] if len(arguments) == 2 else None, state)
        except Exception as exc:
            state["error"] = str(exc) if isinstance(exc, ProbeError) else type(exc).__name__
            _emit(state, MARKER)
            raise
        _emit(state, MARKER)
    else:
        try:
            outcome = _driver()
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            outcome = dict(ok=False, error=type(exc).__name__)
        _emit(outcome)
        raise SystemExit(0 if outcome["ok"] else 2)
