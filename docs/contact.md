# Catch a contact that falls between frames

A spark travels 1,200 units per second. A pane is only 0.03125 units thick.
At 24 fps the first two frame starts sample the spark on opposite sides.
The [input](../example/sweep.json) asks for the true contact interval.

~~~shell
python -B build.py
python -I -B bin/cuegraph.pyz run example/sweep.json
~~~

The centre reaches the near face **-x** at **1/48 s** and leaves at
**267/12800 s**. Contact lasts **1/38400 s**. To find out whether a camera
or a microphone would sample the contact, add a clock. Pipe this JSON to
**python -I -B bin/cuegraph.pyz run -** or pass a workspace JSON file.

~~~json
{
  "op": "sweep", "p": [-12, 1, 3], "v": [1200, 0, 0], "duration": 0.0625,
  "boxes": [{"id": "pane", "min": [13, 0, 2], "max": [13.03125, 2, 5]}],
  "clock": {"fps": 24, "hz": 48000},
  "explain": true
}
~~~

The first frame start at or after contact is frame **1**. By then the
spark has passed. The first sample is **1000** with zero timing error,
and two audio sample instants fall within the closed contact interval.
A sound can be placed at sample 1000 even when the frame sampling misses
the collision. Frame labels and samples are zero-based.

## Inputs and results

- Use a single world coordinate frame. **p** is the moving centre and **v**
  its velocity per second. **half** optionally expands the point to an
  axis-aligned moving box with three nonnegative half extents. **duration**
  is the nonnegative length of the search in seconds.
- Give 1–4096 boxes with unique printable IDs, initial **min**, **max**, and
  optional velocity **v**. Omitted target velocity is zero. Each lower
  coordinate must be at most its upper one. Zero thickness is allowed.
- In each moving target's frame the centre has constant relative velocity.
  Expand the target by the mover's half sizes. Each axis admits a closed
  time interval. Their intersection with the search interval determines
  entry and exit. A single shared instant counts. Earlier input order wins
  simultaneous hits. **exit_time** is clipped to the requested duration.
- The winning **collider**, **time** and **exit_time** are null on a miss.
  **time_exact** and **exit_exact** are reduced fractions or integers.
  **position** gives the mover's world centre. **initial** includes a
  boundary touch at time zero. **faces** lists every expanded face at entry.
  **normal** is null for a corner, an edge or the interior. The caller
  decides which direction to use for a multi-face response.
- The Python solver accepts numerical inputs or short decimal and fraction
  strings. For exact decimal intent beyond binary64 JSON precision, use strings.
  With **explain** it also returns the exact centre and contact duration.
  On a miss **nearest** gives the minimum separation from any box. Between
  consecutive face crossings, squared distance is quadratic. Endpoints and
  its stationary point are sufficient. The separation vector points from
  the closest expanded target point to the moving centre.
- **clock** takes a positive exact fps, positive integral hz, optional
  scene origin in seconds and optional half-open window in seconds. Use
  strings for fractional rates such as **30000/1001**. Default window is
  [origin, origin + duration). A contact exactly at the physical end can
  therefore have **in_window** false. **containing** uses floor. **next**
  uses ceiling and **delay_s** gives the precise delay. **first_inside**,
  **last_inside** and **count_inside** cover instants inside both contact and
  playback window. A sample instant is not a finite shutter exposure.

## Will the exposure include the contact?

Use **python -I -B bin/cuegraph.pyz demo shutter** from any working directory
with the correct path to the built program. The [example](../example/shutter.json)
models a global shutter for each frame. A 180° shutter opens for half a frame.
At 24 fps and phase 0°, it closes at exactly 1/48 s. The pane contact then
falls in the closed half, even though the audio cue above is timed correctly.

The result under **clock.exposure** reports zero exposed time. A value of
**7209/80** degrees (90.1125°) for **phase_degrees** would centre the
contact in the first exposure. Copy that exact string into the job and run it
again. The measured geometric overlap becomes 1/38400 s, with the same frame
starts, contact times and sample 1000. CueGraph only calculates this setting.

- **shutter_degrees** is the open angle in (0,360]. **phase_degrees** is
  the delay from a frame start in [0,360 − open angle]. Use integers or
  exact decimal or fraction strings for the clock. Omit both to skip the check.
- Exposures include their opening instant and exclude their closing instant.
  **frames**, **first** and **last** count intersections including isolated
  touches. **exposed_s** is the total duration. **fraction** compares this
  with the contact inside the playback window. It is null for zero duration.
- **fit_one_frame_phase_degrees** suggests a centred phase, constrained
  to the allowed range, only if one opening can contain the full closed
  contact. A clipped event or contact spanning a frame boundary gives null.
- For frame time t, phase p and open fraction a, write k = floor(t − p).
  The integral of the open indicator up to a constant is
  k × a + min(a, t − p − k). Subtract at the two endpoints. Even a very
  long shot uses a constant number of rational operations.

This check excludes rolling shutters, occlusion, brightness, lens effects
and the renderer's temporal sampling. An overlap alone cannot establish
that a particular rendered pixel will show the event. The optional
[UE 5.8 editor bridge](../integrations/unreal/README.md) passes these settings
to the Python worker without changing the scene.

## Native worker and host applications

~~~powershell
python -B build_native.py PATH_TO_TCC.EXE --unit space
bin\cuegraph-space.exe example\sweep.json
~~~

The optional Windows worker accepts a local JSON file or a dash for stdin.
The simple numeric contract uses at most nine decimal places and magnitudes
up to a billion. It rejects unsupported precision. Use the Python entry
for **clock**, **explain**, rational inputs or batch work. A worker can return
an exact order even if two times would round to the same binary64 number.

For a resident host, include [cg_sweep.h](../native/cg_sweep.h). It has no
Windows, Python, graphics or physics dependencies. Fill CgsQuery and CgsBox
arrays using one positive fixed-point scale, supply an equally long CgsLocal
array and call **cgs_prepare**. On success call **cgs_first**. The result
contains the input index or -1. Rebuild the prepared input whenever positions,
time bounds, sizes or velocities change. The host owns all buffers.
[This standalone caller](../qa/sweep_host.c) contains the complete API usage.

~~~shell
gcc -std=c99 -O3 -Wall -Wextra -Werror -Wpedantic qa/sweep_host.c -o sweep-host.exe
python -B qa/probe_sweep.py sweep-host.exe --count 5000
g++ -x c++ -std=c++17 -O3 -Wall -Wextra -Werror -Wpedantic qa/sweep_host.c -o sweep-cpp.exe
python -B qa/probe_sweep.py sweep-cpp.exe --count 5000
~~~

The repeatable probe exercised 1,000 initial contacts, 2,406 later contacts
and 1,594 misses on Windows x64. The independent caller passed with TinyCC
0.9.27, GCC 16.2.0 and G++ 16.2.0. These extra probes do not add points to
the 100 jobs. Compiling this header tests a host interface. Editor-specific
integration and game-engine behaviour require their own checks.

## 给创作助手的读法

先问两个问题。物体在什么时候接触，画面和声音在哪一刻能记录下来。例子里第一次接触在第 1/48 秒。若把声效放到下一帧开头，会晚约 20.83 毫秒。按返回的采样位置放置，声音可以准时出现。窗口末端的物理接触若落在片长之外，先调整镜头或裁切，再落时间线。

擦边没碰到时，加上 **explain** 看最近距离和方向。若有体积，填 **half**，例如宽 2、高 4、深 1 的轴对齐物体用 [1,2,0.5]。本操作只处理匀速平移和轴对齐包围盒，不模拟转动、反弹、网格形状、关节或材质。结果是一次几何查询，不会自动修改工程。
