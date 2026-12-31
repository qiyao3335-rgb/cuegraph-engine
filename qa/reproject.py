"""Independently put the returned camera positions into a fresh Blender scene.

Run python -B qa/reproject.py --blender ABSOLUTE_PATH [--portable].
Only synthetic inputs and temporary JSON are used. Never open or save a blend file.
"""
import argparse
import json
from math import isfinite,radians
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]


def check_in_blender(path):
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Matrix,Vector
    packets=json.loads(path.read_text("utf-8"))
    scene=bpy.context.scene
    scene.render.resolution_percentage=100
    scene.render.pixel_aspect_x=scene.render.pixel_aspect_y=1
    lens=bpy.data.cameras.new("Framing check")
    lens.type="PERSP"
    lens.sensor_fit="VERTICAL"
    camera=bpy.data.objects.new("Measured eye",lens)
    scene.collection.objects.link(camera)
    scene.camera=camera
    checks=0
    pixel_error=depth_error=0.0
    for label,job,answer in packets:
        w,h=job["viewport"]
        scene.render.resolution_x,scene.render.resolution_y=w,h
        l,t,r,b=job.get("insets",[0,0,0,0])
        spec=job["camera"]
        lens.angle_y=radians(spec["fov_y"])
        lens.clip_start,lens.clip_end=spec["near"],spec["far"]
        # Build orientation again from the original direction and up vector.
        # Position comes from the actual CLI answer, never from a reference distance.
        f=(Vector(spec["target"])-Vector(spec["eye"])).normalized()
        x=f.cross(Vector(spec.get("up",[0,1,0]))).normalized()
        m=Matrix((x,x.cross(f),-f)).transposed().to_4x4()
        m.translation=Vector(answer["eye"])
        camera.matrix_world=m
        bpy.context.view_layer.update()
        times={job.get("duration",0)*i/8 for i in range(9)}
        for key in ("limiting","blocking"):
            if answer[key] is not None:
                times.add(answer[key]["t"])
        for p in job["points"]:
            for sec in sorted(times):
                pt=Vector([a+s*sec+g*sec*sec/2 for a,s,g in zip(
                    p["xyz"],p.get("v",[0]*3),p.get("a",[0]*3))])
                u,v,z=world_to_camera_view(scene,camera,pt)
                if not all(map(isfinite,(u,v,z))) or z<=0:
                    raise RuntimeError(("invalid projection",label,p["id"],sec))
                px,py=u*w,(1-v)*h
                pe=max(0,l-px,px-w+r,t-py,py-h+b)
                de=max(0,spec["near"]-z,z-spec["far"])
                if pe>.01 or de>3e-6*max(1,answer["distance"]):
                    raise RuntimeError(("projection outside",label,p["id"],sec,pe,de))
                pixel_error=max(pixel_error,pe)
                depth_error=max(depth_error,de)
                checks+=1
    print("CG_REPROJECT "+json.dumps(dict(host=bpy.app.version_string,shots=len(packets),
          projections=checks,max_px_outside=pixel_error,max_depth_outside=depth_error)))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--blender",required=True,type=Path)
    p.add_argument("--portable",action="store_true")
    args=p.parse_args()
    host=args.blender.resolve(strict=True)
    sys.path[:0]=[str(ROOT/"bench"),str(ROOT/"qa")]
    from camera_cases import cases
    from check_frame import check
    from test_frame_motion import _examples
    jobs=[(r["id"],r["task"],None) for r in cases()]
    jobs.extend((label,t,a[0]<=b[0]) for label,t,a,b in _examples())
    cmd=([sys.executable,"-I","-B",ROOT/"bin/cuegraph.pyz","run","-"] if args.portable
         else [ROOT/"bin/cuegraph-space.exe","-"])
    packets=[]
    flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
    for label,job,possible in jobs:
        raw=json.dumps(job).encode()
        out=subprocess.check_output(cmd,input=raw,creationflags=flags,timeout=15)
        answer=json.loads(out)
        if not answer["ok"] or (possible is None and not check(job,answer)):
            raise RuntimeError(("bad answer",label,answer))
        if possible is not None and possible!=(answer["distance"] is not None):
            raise RuntimeError(("bad feasibility",label,answer))
        if answer["distance"] is not None:
            packets.append((label,job,answer))
    with TemporaryDirectory(prefix="cg-projection-") as td:
        path=Path(td)/"queries.json"
        path.write_text(json.dumps(packets,allow_nan=False),"utf-8")
        env=os.environ.copy()
        for key in ("TEMP","TMP","APPDATA","LOCALAPPDATA"):
            env[key]=td
        command=[host,"--background","--factory-startup","--disable-autoexec",
              "--python-exit-code","2","--python",Path(__file__).resolve(),"--",path]
        run=subprocess.run(command,cwd=td,capture_output=True,timeout=90,env=env,creationflags=flags)
        if run.returncode:
            sys.stderr.buffer.write(run.stdout+run.stderr)
            raise SystemExit(run.returncode)
        hits=[json.loads(s[13:]) for s in run.stdout.splitlines() if s.startswith(b"CG_REPROJECT ")]
        if len(hits)!=1 or hits[0]["shots"]!=len(packets):
            raise RuntimeError("Missing projection report")
        print(json.dumps(dict(hits[0],infeasible=len(jobs)-len(packets),
                              worker="portable" if args.portable else "native")))


if __name__=="__main__":
    if "--" in sys.argv and "bpy" in sys.modules:
        check_in_blender(Path(sys.argv[sys.argv.index("--")+1]))
    else:
        main()
