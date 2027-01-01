# Preview a shot or a contact in Unreal Editor

[CueGraphUE](cuegraph_ue.py) reads the current level selection. It can tell
you how far a Cine Camera can retreat before losing a subject, or when two
moving boxes touch between frame starts. Both queries leave actors, keys,
assets and project settings unchanged.

The bridge targets **Unreal Python 5.8 in the editor**. Older versions can lack
the component projection-offset methods. The automated tests use simulated
editor objects and a real CueGraph 0.3 worker. A live Unreal Editor session
has yet to be verified. The bridge is for editor previews only.

## Start a read-only session

1. Use a trusted standalone **Python 3.12** executable for the worker.
   In a terminal where `python` is that interpreter, run
   `python -I -c "import sys; print(sys.executable)"` to find its path.
   The editor's embedded Python loads the bridge. The external interpreter
   runs the worker. Neither needs additional Python packages.
   - **GitHub source** — run `python -B build.py` from the checkout root to
     create `bin/cuegraph.pyz`. The root contains `build.py` and `integrations`.
   - **Ready-to-use ZIP** — extract the whole archive. Use the extracted
     `cuegraph` folder containing both `integrations` and `scripts` as the root.
     The included `scripts/cuegraph.pyz` needs no build.
2. Open a level in an editor with the Python Editor Script Plugin enabled.
   Use **Output Log → Python**. Epic describes the plug-in and console in
   [Scripting the Unreal Editor](https://dev.epicgames.com/documentation/en-us/unreal-engine/scripting-the-unreal-editor-using-python).
3. Replace the two paths below with the root and Python executable from
   step 1. Run the lines in the same Python console. Paths can contain spaces.
   On Windows use forward slashes or raw strings without a trailing backslash.
   The editor's own `sys.executable` may point to UnrealEditor.

~~~python
import runpy
from pathlib import Path
root = Path(r"<absolute folder containing integrations>")
python = r"<absolute Python 3.12 executable>"
Bridge = runpy.run_path(str(root / "integrations/unreal/cuegraph_ue.py"))["CueGraphUE"]
cg = Bridge(python)
print(cg.selection())
~~~

The bridge finds the zipapp relative to its own file. With `build.py` at the
root it checks `bin` first, otherwise it checks `scripts` first. To use another
trusted archive, pass `Bridge(python, pyz=absolute_zipapp_path)`. An explicit
path takes precedence and a missing explicit file stops the query.

Each query takes a fresh selection snapshot. Use the exact editor label for
a unique subject, or the full `path` returned by `selection()` for a duplicate.
Only numerical jobs with temporary point IDs go to the local worker over
stdin. Actor identities are joined back in the editor. A query waits for a
single child process with a 20-second timeout. Run it on demand.

## Frame everything, including the middle of the shot

Select one **Cine Camera Actor** and the subjects. For a 16:9 active image with
240 pixels reserved for captions, try the following. Choose the near limit
from your project and a far limit appropriate to the shot. Both are in cm.

~~~python
shot = cg.frame(viewport=(1920, 1080), near_cm=10, far_cm=100000, insets=(0, 0, 0, 240))
print(shot)
~~~

- `distance_cm` through `max_distance_cm` is the entire closed interval of
  backward moves. A non-central safe area may impose a maximum, even when
  the far plane is distant. `eye_world_cm` is the proposed **component**
  location at minimum retreat. An attached component can have a different
  origin from its actor.
- In Python, test `shot["distance_cm"] is None` for an impossible shot.
  A zero distance means the current position works. Inspect `reason`,
  `limiting` and `blocking` before changing the shot. The witnesses identify
  the actor, corner, edge and time in seconds. A fixed edge cannot be cleared
  by retreat. Disjoint bounds require more retreat than the shot allows.
  On failure, `minimum_needed_cm` and `maximum_allowed_cm` are diagnostic
  limits only. A fixed edge can prevent a shot even when these limits overlap.
- A regular preview sends one world-aligned box per subject, including
  non-colliding components and Child Actor components. Each box supplies a
  centre, half extents and optional motion once. With `pivots=True` only actor
  origins are protected. Either mode accepts up to 4,096 subjects.
- `explain=True` adds `subjects` and a pixel projection for each point in
  a feasible shot. For boxes it requests all eight corners explicitly,
  limiting a detailed query to 512 actors. In `a0:-++`, the signs select
  low X, high Y and high Z in UE space. `uv` starts at the upper left.
  A tie can name different corners touching the same plane in the two modes.

To include motion, supply **world** velocities in cm/s and accelerations in
cm/s². For an actor labelled `Ball`, the path below rises 200 cm in half a
second and returns to its starting height after one second.

~~~python
arc = cg.frame(viewport=(1920, 1080), near_cm=10, far_cm=100000, duration_s=1, velocities_cm_s={"Ball": (0, 0, 800)}, accelerations_cm_s2={"Ball": (0, 0, -1600)}, explain=True)
print(arc["limiting"], arc["blocking"])
~~~

The [framing solver](https://github.com/qiyao3335-rgb/cuegraph-engine/blob/HEAD/docs/framing.md)
checks the whole continuous path.
The optional start and end projections help inspect the result. The bridge
does not read Sequencer curves. It assumes constant translation acceleration,
fixed extents and a fixed camera direction. Avoid rotating or deforming
subjects unless their supplied bounds cover the motion.

Use square pixels. Measure only the active image inside any black bars.
The bridge reads both FOVs and rejects an incompatible aspect ratio. It also
rejects look-at tracking, orthographic projection, lens offsets, active crop,
overscan and anamorphic squeeze. `near_cm` is the requested minimum depth.
With an enabled custom camera near plane, the bridge takes the larger of
the two values. Otherwise enter the project's near distance yourself.
The bridge cannot infer the global near setting. The far limit is a planning
constraint. All positions and distances here use cm, even if the editor
displays metres. The worker uses the input's world unit without rescaling.
Lens distortion, occlusion and render-pipeline overrides require a visual check.

## Find a contact and pick the sound sample

Select the mover and at least one other actor. Selected Cine Camera Actors
are ignored for this query. For a cart moving 1,000 cm/s towards a gate
moving 40 cm/s along UE +X, starting at timeline second 1/2, run

~~~python
hit = cg.sweep(mover="Cart", velocity_cm_s=(1000, 0, 0), target_velocities_cm_s={"Gate": (40, 0, 0)}, duration_s=1, fps=24, hz=48000, origin_s="1/2")
print(hit["collider"], hit["time_exact"], hit["clock"], hit.get("nearest"))
~~~

Unspecified targets are stationary. The exact clock fields `fps`, `hz` and
`origin_s` take integers or exact decimal or fraction strings. Use `24`
and `"0.5"` or `"1/2"` instead of the Python floats `24.0` and `0.5`.
The sample rate must be a positive integer in value. For a fractional UE
frame rate use `f"{rate.numerator}/{rate.denominator}"`, for example
`"24000/1001"`. A rounded `"23.976"` defines a different clock.
`duration_s` is a length in seconds and also accepts a finite decimal number.

`time_exact` and `exit_exact` are relative to the query start. `clock.at_s`
includes the timeline origin. Frame and sample indices start at zero.
`next` can fall after the collision has ended. Check `count_inside` and
`first_inside` to see which instants actually recorded contact. On a miss,
`nearest` identifies the closest box and its separation.

### Check the open shutter between frame starts

Supply a global shutter angle and an optional phase in degrees from the
frame start. Use integers or exact strings, with `0 < shutter_degrees <= 360`
and `0 <= phase_degrees <= 360 - shutter_degrees`. An omitted phase is zero.
The exposure includes the opening instant and excludes the closing instant.

~~~python
view = cg.sweep(mover="Cart", velocity_cm_s=(1000, 0, 0), target_velocities_cm_s={"Gate": (40, 0, 0)}, duration_s=1, fps=24, hz=48000, origin_s="1/2", shutter_degrees=180, phase_degrees=135)
print(view["clock"]["exposure"] if view["clock"] is not None else "No contact")
~~~

For a contact lasting from 1/2 to 3/4 of a frame,
an unshifted 180° shutter closes just as contact begins. Phase 135° moves the
opening to 3/8 of a frame and the closing to 7/8. The whole contact then
falls inside the exposure. `frames` counts intersecting exposures,
`exposed_s` is their total overlap and `fraction` is the covered portion
of the contact in the playback window. A point contact has no duration
fraction. Without `shutter_degrees` the original clock schema is unchanged.
These values model the supplied shutter. The bridge neither reads nor
changes Movie Render Queue or Sequencer settings.

The [contact solver](https://github.com/qiyao3335-rgb/cuegraph-engine/blob/HEAD/docs/contact.md)
uses the mover's half extents and the other actors' world bounds.
Frame and contact queries use the same
component inclusion policy. This is a conservative geometric estimate.
It does not evaluate Chaos collision channels, contact manifolds or impulses.
The first path in lexical order wins an exact tie. Positions, normals,
faces and separation vectors stay in UE XYZ. Positions and sizes use cm.
Keep sweep input magnitudes within the worker's limit of one billion.

## Verify and reproduce

From a **source checkout** with the built archive present, run
`python -I -B qa/test_unreal.py -v`. The tests stub the editor-facing API,
exercise the real zipapp and check the returned geometry and clocks. A
temporary copy reproduces the extracted ZIP layout under a path with spaces.
Without the archive the suite reports a skip.

The 16-panel moving fixture uses 16 box records in a standard preview.
Serializing its request with the same `explain=false` flag in both versions
took 1,418 UTF-8 bytes with boxes and 8,552 bytes with 128 explicit corners.
These are input JSON byte counts for that fixture only.

For a first editor check, use a scratch level with a stationary perspective
camera looking along +X, +Z up, a square image and both FOVs at 90 degrees.
Place an actor pivot 100 cm forward and 200 cm to the camera's right.
Call `cg.frame(viewport=(800,800), near_cm=10, far_cm=1200, pivots=True, explain=True)`.
Expect 100 cm retreat and a projected pivot at approximately (800, 400).
Verify that the camera transform and the level's dirty state remain unchanged.

## Implementation sources

- Epic documents [selection](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/EditorActorSubsystem),
  [actor bounds and origins](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/Actor)
  and [object paths and property reads](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/_ObjectBase).
- The adapter reads the [Cine Camera Actor](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/CineCameraActor),
  [camera component and lens](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/CineCameraComponent)
  and [world-space component axes](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/SceneComponent?application_version=5.7).
  In the [UE coordinate system](https://dev.epicgames.com/documentation/en-us/unreal-engine/coordinate-system-and-spaces-in-unreal-engine),
  X points forward, Y right and Z up. For framing, the adapter subtracts the
  optical origin and maps (X,Y,Z) to (Y,Z,−X) to preserve screen handedness.
- Epic's [Python samples](https://github.com/EpicGames/PythonSamples) are
  archived. The bridge uses the public editor API directly. No sample code,
  Unreal Engine source or third-party executable is bundled. The original
  adapter follows the repository's [MIT license](https://github.com/qiyao3335-rgb/cuegraph-engine/blob/HEAD/LICENSE).

## 给创作助手

下载源码后先在根目录运行 `python -B build.py`。如果拿到本地 ZIP，完整解压，
把同时包含 `integrations` 和 `scripts` 的 `cuegraph` 目录填进示例的 `root`。
两种方式都要指定独立的 Python 3.12 程序，桥接脚本会自动找到计算程序。
脚本面向 UE 5.8 编辑器。位置、速度和加速度的单位分别为 cm、cm/s 和 cm/s²。
帧率、采样率和时间原点用整数或精确字符串，例如 `"24000/1001"`、`48000`、`"0.5"`。

先看 `cg.selection()` 确认演员和机位。取景时看清是哪一个角、在第几秒越界。
退镜距离为零表示原机位可用，返回 `None` 才表示无解。
如果两个边界给出的距离没有交集，就把冲突的物体和留白要求交给导演判断。
接触时先看画面有几帧能采到，再查音频第一个可用采样。脚本只给建议，
不会移动镜头、修改轨道或保存关卡。本机已用模拟编辑器选区和真实引擎计算核对，
尚未在 UE 编辑器内实测。

默认预览每个物体传一个包围盒。要看哪个角碰到字幕边界，打开 `explain=True` 查看八角投影。
碰撞落在两帧之间时，可传入快门角度 `shutter_degrees` 和相位 `phase_degrees`，
再看 `clock.exposure` 里实际覆盖了多长时间。这两个参数不会改变工程设置。
