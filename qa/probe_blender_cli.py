"""Build a tiny scene in a temporary folder, then query a fresh Blender process."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT/"integrations/blender/cuegraph_blender.py"


def fixture(target):
    import bpy
    if (bpy.data.filepath or not bpy.app.background or "--factory-startup" not in sys.argv
            or "--disable-autoexec" not in sys.argv or target.name!="read only test.blend"
            or str(target.resolve())!=os.environ.get("CG_TEMP_FIXTURE") or target.exists()
            or target.is_symlink() or not target.parent.is_dir()):
        raise RuntimeError("The fixture is restricted to this test's fresh background session")
    scene = bpy.context.scene
    scene.render.resolution_x = scene.render.resolution_y = 1000
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    camera = bpy.data.cameras.new("Square lens")
    camera.lens, camera.sensor_width = 18,36
    camera.sensor_fit = "HORIZONTAL"
    camera.clip_start, camera.clip_end = 0.1,20
    eye = bpy.data.objects.new("Shot camera",camera)
    scene.collection.objects.link(eye)
    eye.location = (0,0,0)
    eye.rotation_euler = (0,0,0)
    # The named query must work even without a scene camera or selection.
    scene.camera = None
    bpy.ops.mesh.primitive_cube_add(size=2,location=(3,0,-3))
    bpy.context.object.name = "Moving box"
    bpy.ops.mesh.primitive_cube_add(size=2,location=(70,0,-2))
    bpy.context.object.name = "Excluded box"
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = None
    scene.frame_set(17)
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(target),check_existing=True)


def probe():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender",type=Path,required=True)
    parser.add_argument("--bridge",type=Path,default=BRIDGE)
    parser.add_argument("--pyz",type=Path,default=ROOT/"bin/cuegraph.pyz")
    args=parser.parse_args()
    blender=args.blender.resolve(strict=True)
    with TemporaryDirectory(prefix="cg camera 空格 ") as temp:
        d=Path(temp)
        env=os.environ.copy()
        for key in ("TMP","TEMP","APPDATA","LOCALAPPDATA"):
            env[key]=temp
        def launch(argv,ok=True):
            cmd=[blender,"--background","--factory-startup","--disable-autoexec",
                 "--python-exit-code","2",*argv]
            p=subprocess.run(cmd,cwd=d,env=env,capture_output=True,timeout=90,
                             creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if (p.returncode==0)!=ok:
                raise RuntimeError((p.returncode,p.stderr[-1200:],p.stdout[-1200:]))
            return p.stdout
        scene=d/"read only test.blend"
        env["CG_TEMP_FIXTURE"]=str(scene.resolve())
        launch(["--python",Path(__file__).resolve(),"--",scene])
        del env["CG_TEMP_FIXTURE"]
        def stamp():
            return hashlib.sha256(scene.read_bytes()).digest(),scene.stat().st_mtime_ns
        before=stamp()
        request=d/"取景 参数.json"
        def query(body,ok=True):
            request.write_text(json.dumps(body,ensure_ascii=False),encoding="utf8")
            lines=launch([scene,"--python",args.bridge.resolve(strict=True),"--",
                          "--interpreter",sys.executable,"--pyz",args.pyz.resolve(strict=True),
                          "--request",request],ok).splitlines()
            got=[json.loads(row[9:]) for row in lines if row.startswith(b"CG_FRAME ")]
            if len(got)!=int(ok) or stamp()!=before:
                raise RuntimeError("Unexpected reply count or scene mutation")
            return got[0] if ok else None
        job={"camera_name":"Shot camera","subjects":["Moving box"],"insets":[0,0,100,0]}
        # The limiting corner is x=4 with depth 2. Safe x/depth <= 0.8
        # requires 3 units of retreat. The farthest corner has depth 4.
        a=query(job)
        assert a["ok"] and a["subjects"]==1 and abs(a["distance"]-3)<1e-5,a
        assert a["eye_world"][:2]==[0,0] and abs(a["eye_world"][2]-3)<1e-5
        assert abs(a["max_distance"]-16)<1e-5 and a["limiting"]["edge"]=="right"
        job.update(duration_s=1,motion={"Moving box":{"v":[4,0,0],"a":[-8,0,0]}})
        b=query(job)
        assert abs(b["distance"]-4.25)<1e-5 and abs(b["limiting"]["t"]-.5)<1e-5,b
        query(dict(job,subjects=["missing"]),False)
        query(dict(job,unexpected="no"),False)
        assert not list(d.glob("*.blend1"))
        print(json.dumps(dict(static_distance=a["distance"],moving_distance=b["distance"],
                              critical_s=b["limiting"]["t"],scene_unchanged=stamp()==before,
                              rejected=2),allow_nan=False))


if __name__=="__main__":
    if "bpy" in sys.modules and "--" in sys.argv:
        fixture(Path(sys.argv[sys.argv.index("--")+1]))
    else:
        probe()
