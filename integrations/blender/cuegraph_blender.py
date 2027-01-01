"""Read-only safe frame queries for a perspective camera and selected meshes.

Load this file in Blender's Python console with runpy.run_path. Use absolute
paths to a trusted standalone Python 3.12 and an optional CueGraph zipapp.
"""
import json
import math
from pathlib import Path
import subprocess


def _path(value):
    path = Path(value)
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Use an existing absolute path to a trusted local file")
    return path


def _worker(value):
    if value is not None:
        return _path(value)
    root = Path(__file__).resolve().parents[2]
    for folder in ("bin", "scripts"):
        path = root / folder / "cuegraph.pyz"
        if path.is_file():
            return path
    raise ValueError("Build the portable tool first or pass an absolute pyz path")


def _request(python, pyz, job):
    host, worker = _path(python), _worker(pyz)
    if host.stem.lower().startswith("blender"):
        raise ValueError("Supply a standalone Python interpreter, not Blender")
    p = subprocess.run([str(host), "-I", "-B", str(worker), "run", "-"],
                       cwd=worker.parent, capture_output=True, timeout=45,
                       input=json.dumps(job,allow_nan=False,separators=(",",":")).encode(),
                       creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    try:
        result = json.loads(p.stdout)
    except ValueError as err:
        raise RuntimeError("Missing worker reply. Check the interpreter and zipapp.") from err
    if not isinstance(result,dict) or result.get("op")!="frame" or result.get("ok") is not True or p.returncode:
        code = result.get("code","WORKER_FAILED") if isinstance(result,dict) else "WORKER_FAILED"
        raise ValueError("CueGraph rejected the frame query ("+str(code)+")")
    return result


def _numbers(values, count):
    try:
        seq = list(values)
    except TypeError:
        raise ValueError("Expected a vector of finite numbers") from None
    if len(seq)!=count or not all(type(v) in (float,int) and math.isfinite(v) for v in seq):
        raise ValueError("Expected a vector of finite numbers")
    return seq


def _dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def _lens(scene, camera, insets):
    lens, render = camera.data, scene.render
    if lens.type!="PERSP" or render.use_border or render.use_multiview:
        raise ValueError("Use one perspective camera with render borders and multi-view disabled")
    w,h = render.resolution_x,render.resolution_y
    l,t,r,b = _numbers(insets,4)
    if min(l,t,r,b)<0 or l+r>=w or t+b>=h:
        raise ValueError("The insets must leave a non-empty rectangle")
    # Read the evaluated camera frame at unit axial depth. This includes
    # horizontal and vertical shift, sensor fit and render pixel aspect.
    rays = lens.view_frame(scene=scene)
    if len(rays)!=4 or any(not v.z<0 for v in rays):
        raise ValueError("Invalid perspective rays")
    x = [v.x/-v.z for v in rays]
    y = [v.y/-v.z for v in rays]
    dx,dy = max(x)-min(x),max(y)-min(y)
    if not dx>0 or not dy>0:
        raise ValueError("Empty perspective camera frame")
    left,right = min(x)+l*dx/w,max(x)-r*dx/w
    bottom,top = min(y)+b*dy/h,max(y)-t*dy/h
    # A virtual 2 by 2, 90 degree lens. Divide lateral coordinates and
    # angular limits by the same number. Never scale depth or dolly units.
    scale = max(1,abs(left),abs(right),abs(bottom),abs(top))
    safe = [1+left/scale,1-top/scale,1-right/scale,1+bottom/scale]
    spec = dict(eye=[0,0,0],target=[0,0,-1],fov_y=90,
                near=lens.clip_start,far=lens.clip_end)
    return [w,h],scale,dict(op="frame",camera=spec,viewport=[2,2],insets=safe,points=[])


def preview(python, pyz=None, *, insets=(0,0,0,0), duration_s=0, motion=None,
            camera_name=None, subjects=None):
    """Return a world-space eye position without changing the file or timeline.

    Insets are [left,top,right,bottom] in full-resolution pixels. Optional
    motion maps mesh names to world-space v and a (units/s and units/s²).
    The evaluated pose is time zero. The camera's orientation is held fixed.
    """
    import bpy
    from mathutils import Vector
    context = bpy.context
    scene, graph = context.scene, context.evaluated_depsgraph_get()
    def named(name, kind):
        if not isinstance(name,str) or not name:
            raise ValueError("Supply a non-empty object name")
        matches = [o for o in context.view_layer.objects if o.name==name and o.type==kind]
        if len(matches)!=1:
            raise ValueError("Missing or ambiguous object in the active view layer")
        return matches[0]

    source = scene.camera if camera_name is None else named(camera_name,"CAMERA")
    if source is None or source.type!="CAMERA":
        raise ValueError("Set the scene camera first")
    camera = source.evaluated_get(graph)
    if subjects is None:
        objects = sorted((o for o in context.selected_objects if o.type=="MESH"),
                         key=lambda o:o.name_full)
    else:
        if not isinstance(subjects,(list,tuple)) or not 1<=len(subjects)<=512:
            raise ValueError("Supply a list of 1 to 512 mesh names")
        objects = [named(name,"MESH") for name in subjects]
    if not 1<=len(objects)<=512:
        raise ValueError("Select between 1 and 512 meshes")
    names = {o.name for o in objects}
    if len(names)!=len(objects):
        raise ValueError("Selected mesh names must be unambiguous")
    if motion is None:
        motion = {}
    if not isinstance(motion,dict) or not set(motion)<=names:
        raise ValueError("Motion keys must refer to selected meshes")
    if type(duration_s) not in (float,int) or not math.isfinite(duration_s) or duration_s<0:
        raise ValueError("Use a finite duration in seconds")
    viewport, scale, job = _lens(scene,camera,insets)
    job["duration"] = duration_s
    mat = camera.matrix_world
    eye = list(mat.translation)
    basis = mat.to_3x3().normalized()
    axes = [list(axis) for axis in basis.col]
    if (abs(basis.determinant()-1)>1e-5
            or any(abs(_dot(axes[i],axes[j]))>1e-5 for i,j in ((0,1),(0,2),(1,2)))):
        raise ValueError("Camera transform must have orthogonal right-handed axes")

    def convert(direction):
        return [_dot(direction,axes[0])/scale, _dot(direction,axes[1])/scale,
                _dot(direction,axes[2])]

    labels = {}
    for index,obj in enumerate(objects):
        mesh = obj.evaluated_get(graph)
        if (mesh.mode!="OBJECT" or mesh.is_instancer or not mesh.data.vertices
                or any(m.type=="NODES" for m in mesh.modifiers)):
            raise ValueError("Use non-empty object-mode meshes without instancing or geometry nodes")
        change = motion.get(obj.name,{})
        if not isinstance(change,dict) or not set(change)<={"v","a"}:
            raise ValueError("Expected only velocity v and acceleration a")
        params = {k:convert(_numbers(v,3)) for k,v in change.items()}
        for corner,local in enumerate(mesh.bound_box):
            world = mesh.matrix_world @ Vector(local)
            pos = convert([x-e for x,e in zip(world,eye)])
            key = f"m{index}.{corner}"
            labels[key] = (obj.name,corner)
            job["points"].append(dict(id=key,xyz=pos,**params))
    answer = _request(python,pyz,job)

    def explain(rec):
        if rec is None:
            return None
        name,corner = labels[rec["id"]]
        return dict(object=name,corner=corner,edge=rec["edge"],t=rec["t"])

    d = answer["distance"]
    report = dict(ok=True,op="frame",subjects=len(objects),viewport=viewport,
                  current_eye_world=eye,distance=d,max_distance=answer["max_distance"],
                  eye_world=None if d is None else [a+d*b for a,b in zip(eye,axes[2])],
                  limiting=explain(answer["limiting"]),blocking=explain(answer["blocking"]))
    if d is None:
        for field in ("reason","minimum_needed","maximum_allowed"):
            report[field] = answer[field]
    return report


def command(argv):
    """Background mode. Accept query data only. Never execute input as code."""
    import argparse
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--interpreter",required=True)
    parser.add_argument("--pyz")
    parser.add_argument("--request")
    args = parser.parse_args(argv)
    job = {}
    def unique(items):
        result = {}
        for k,v in items:
            if k in result:
                raise ValueError("Duplicate request field")
            result[k] = v
        return result
    if args.request:
        with _path(args.request).open("rb") as f:
            raw = f.read(1024*1024+1)
        if len(raw)>1024*1024:
            raise ValueError("Camera request exceeds 1 MiB")
        job = json.loads(raw.decode("utf-8-sig"),object_pairs_hook=unique)
        if type(job) is not dict or not set(job)<={"camera_name","subjects","insets",
                                                   "motion","duration_s"}:
            raise ValueError("Unexpected camera request fields")
    result = preview(args.interpreter,args.pyz,**job)
    print("CG_FRAME "+json.dumps(result,allow_nan=False,separators=(",",":")),flush=True)


if __name__=="__main__":
    import sys
    if "bpy" not in sys.modules or "--" not in sys.argv:
        raise SystemExit("Run this script in Blender. See integrations/blender/README.md")
    command(sys.argv[sys.argv.index("--")+1:])
