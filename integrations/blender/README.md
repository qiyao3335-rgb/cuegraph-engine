# Preview camera retreat in Blender

The [bridge](cuegraph_blender.py) reads the current scene camera and selected
meshes at the current frame. It returns the closest safe camera position,
the maximum retreat and the object, corner, edge and time that constrain
the shot. It does not move the camera, change the selection, insert keys,
advance the timeline or save the scene.

## Run a query

1. For a source checkout, run **python -B build.py** at its root with
   Python 3.12. When using the standalone bridge with a portable bundle,
   use the extracted **cuegraph** folder as the root. The bridge looks for
   **bin/cuegraph.pyz** and then **scripts/cuegraph.pyz** in that folder.
2. In Blender set the scene camera, select the meshes in Object Mode, then
   open the Python Console. Take the standalone interpreter path from
   **python -I -c "import sys; print(sys.executable)"** in a system terminal.
3. Replace the two paths below. The script and interpreter must be files
   you trust on your own machine.

~~~python
from pathlib import Path
import runpy
root = Path("/absolute/path/to/cuegraph-engine")
py = "/absolute/path/to/python"
fit = runpy.run_path(str(root / "integrations/blender/cuegraph_blender.py"))["preview"]
print(fit(py, insets=[48, 48, 48, 240]))
~~~

**distance** is a translation along camera-local +Z in Blender world units.
A zero means the current eye fits. A null means no allowed retreat satisfies
the constraints. Inspect **limiting** and **blocking** before changing
the shot. **eye_world** is a world-space position. Do not assign it to
the local location of a parented or constrained camera.

Use the nominal full-resolution pixel dimensions even if render scale is
less than 100%. Insets are left, top, right and bottom. A 240-pixel bottom
inset reserves that portion of the full-resolution view. When previewing an
existing script from another directory, supply a third path explicitly.

~~~python
print(fit(py, "/absolute/path/to/cuegraph.pyz", insets=[48,48,48,240]))
~~~

## Run from an agent without opening the UI

Use a trusted local scene file and an absolute path to a JSON request.
Supplying names removes any dependence on the selection saved in the file.
Object names must resolve uniquely in the active view layer. No object is
selected or renamed by this query.

~~~json
{
  "camera_name": "Shot camera",
  "subjects": ["Moving box"],
  "insets": [0,0,100,0],
  "duration_s": 1,
  "motion": {"Moving box":{"v":[4,0,0],"a":[-8,0,0]}}
}
~~~

Run from the built source root. The command assumes **blender** and a
standalone **python** are on the search path. Specify their trusted
absolute paths if needed.

~~~powershell
$py = python -I -c "import sys; print(sys.executable)"
$scene = (Resolve-Path -LiteralPath ./shot.blend).Path
$job = (Resolve-Path -LiteralPath ./frame.json).Path
$bridge = (Resolve-Path -LiteralPath ./integrations/blender/cuegraph_blender.py).Path
blender --background --factory-startup --disable-autoexec $scene --python-exit-code 2 --python $bridge -- --interpreter $py --request $job
~~~

Read the line beginning with **CG_FRAME** only after a successful exit.
A null distance is a successful calculation with infeasible bounds. Missing
inputs or invalid requests fail the command. Pass **--pyz** and an absolute
path after **--interpreter** to use an installed zipapp. The JSON request
can be up to 1 MiB and cannot specify a program to run.

## Check a moving shot

For a selected mesh named Ball, check one second of upward travel with
constant downward acceleration along world Z. The current evaluated
geometry is the starting pose. Velocities are in world units per second.
The model assumes translation with fixed shape and orientation.

~~~python
print(fit(py, duration_s=1, motion={"Ball":{"v":[0,0,5],"a":[0,0,-10]}}))
~~~

The bridge uses the evaluated [camera frame](https://docs.blender.org/api/current/bpy.types.Camera.html?highlight=view_frame)
and each mesh's eight local bounding-box corners transformed to world space.
Camera shift, render aspect, pixel aspect and sensor fit are included. At unit
depth the safe rectangle gives four ray slopes. Dividing the lateral point
coordinates and these slopes by the same positive factor preserves every
half-space. A virtual square 90° camera can then solve the inequalities
without changing the unit of retreat. Only anonymous corner coordinates,
motion and lens constraints enter the external worker by standard input.

Use one perspective camera and 1–512 selected or named, non-empty meshes. Other
selected object types are ignored. Use no render border, multi-view,
camera shear or reflected camera transform. Instances and Geometry Nodes
need a separate evaluated-geometry workflow. The query does not inspect
occlusion or sample keyframes, deformation, rotations, visibility curves
or compositing. Extremely large world coordinates can lose precision in
the host. Use a small safety inset and check the proposed view.

## Independent checks in Blender

Run these from the source checkout after building the zipapp. Both tests
start Blender in an isolated temporary directory with auto-execution disabled.

~~~powershell
python -I -B qa/probe_blender.py --blender PATH_TO_BLENDER.EXE
python -I -B qa/probe_blender_cli.py --blender PATH_TO_BLENDER.EXE
~~~

In Blender 5.2.6 LTS, [the selection test](https://github.com/qiyao3335-rgb/cuegraph-engine/blob/main/qa/probe_blender.py)
checked eight feasible views, two infeasible views and twelve rejected
inputs. Scene snapshots before and after all 22 calls agreed. Reprojecting
corners through Blender's world_to_camera_view gave no pixel overrun in
928 checks. Maximum axial depth overshoot was 0.00000763 world units.
For a tighter view, stopping 0.01 world units short cut as much as 2.01 px
off a subject. The checks include shifted lenses, pixel aspect, portrait
and landscape frames, transformed subjects and prescribed translation.

The [background command test](https://github.com/qiyao3335-rgb/cuegraph-engine/blob/main/qa/probe_blender_cli.py)
creates a synthetic .blend with no active camera or selected subjects.
Naming the camera and box gave 3 units of retreat for the static pose
and 4.25 for the moving box, limited at 0.5 s. The fixture hash and
modification time were unchanged. These checks do not add benchmark points.

## 给字幕留位置

在 Blender 里选中必须拍全的网格，指定场景相机。假设画面底部要留
240 像素给字幕，把上面示例的最后一个边距设为 240。先看 distance。
若为空，查看 limiting 和 blocking 指向的物体、边线和时间。
后退过多可能把另一个物体推到远裁剪面之外。eye_world 返回世界坐标，
有父级或约束时要另做换算。脚本只给出建议，不写工程。
