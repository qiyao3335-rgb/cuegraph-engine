# CueGraph · Video & audio timing

项目署名 · Project credits　[**luojin × GPT**](CREDITS.json)

**Delay the fall by 12 frames. Make the splash happen 4 frames sooner after the fall. Where does the sound go?**

树影晚倒 12 帧，落水相对倒树提前 4 帧。水声跟着哪一处走？CueGraph 沿事件关系计算每条画面和声音该挪多少，保留锁定的镜头与字幕。可用实测值查出漏改的轨道。[中文上手](#中文上手)

[Download ZIP](https://github.com/qiyao3335-rgb/cuegraph-engine/archive/refs/heads/main.zip) · [Run your own edit](#try-the-example) · [Agent guide](skill/cuegraph/SKILL.md) · [Blender](integrations/blender/README.md) · [Unreal](integrations/unreal/README.md) · [MIT](LICENSE)

![The fall moves 12 frames later. Contact moves 8 frames later. Its sound moves 16,000 samples at 48 kHz.](docs/example-timing.svg)

**Try it offline.** Unzip, open the repository folder and run this with Python 3.12. The example needs only the standard library and includes its own scene.

~~~sh
python -I -B src demo solve
~~~

At **24 fps**, the splash lands **8 frames later** on the original timeline. Both splash sounds move **16,000 samples** at 48 kHz. The result includes `world_steps.touch = 8`, **572 feasible choices out of 949** and four locked cues. The command returns a plan and leaves the media untouched.

解压后在仓库根目录运行上面一行即可。要改数字，打开 [solve.json](example/solve.json)，调整两个 `prefer`，再运行 `python -I -B src run example/solve.json`。算完计划，还能[抽查导出的两版成片](skill/cuegraph/references/review.md)。

### Choose a tool · 按任务选

- **Timing** · Use CueGraph to plan a change, align recordings or check the export.
- **Captions** · Use [CueLane](https://github.com/qiyao3335-rgb/cuelane-engine) to keep subtitles clear of moving subjects after the timing is set.

[Report a result or problem](https://github.com/qiyao3335-rgb/cuegraph-engine/issues/new) · 欢迎告诉我们你用它做了什么、预期和实际结果。请用最小示例替换私有素材。

## CueGraph 0.3

| Ask the agent | Operation | Details |
| --- | --- | --- |
| Which cues must follow an edit? | solve, craft, check | [Timestamp constraints and evidence](docs/timing.md) |
| Did the rendered shot really change? | review.py | [Compare picture regions and mix transients](skill/cuegraph/references/review.md) |
| Will the shutter catch a contact between frames? | sweep | [Contact, exposure and sample timing](docs/contact.md) |
| How far can a camera back up before losing the subject? | frame | [Continuous framing and moving boxes](docs/framing.md) |
| Which recorder was late? | align | [PCM and WAV, polarity and ambiguity](docs/alignment.md) |
| What pixel will this overlay produce? | over | [PNG and raw RGBA, stored or linear light](docs/over.md) |

[Agent instructions](skill/cuegraph/SKILL.md) · [Blender background queries](integrations/blender/README.md) · [Read-only Unreal Editor bridge](integrations/unreal/README.md) · [Measurement details](docs/results.md)

**本机对照**　预先固定的 100 道任务中，原生命令单次调用 100 题达标，连同常驻计算共 80 题达标。另 20 题缺常驻对照，综合计零。题目由本项目设计，结果限于这五类操作和给出的调用方式。[原始数据、失分与复现](docs/results.md)

The native tools met both the process-cost and resident-speed criteria on **80 of 100** fixed jobs. The other 20 have no equivalent resident test. These numbers are specific to the supplied workflows, adapters and hardware.

The Unreal bridge targets the UE 5.8 Python Editor API. The tests exercise a simulated editor selection and the actual CueGraph worker. Live editor verification is pending.

### Build a portable agent folder · 打包带走

~~~shell
python -I -B bundle.py
~~~

Extract **cuegraph-portable.zip**. It includes a [skill guide](docs/portable.md), the Python worker, the export checker and both host bridges. No compiler or host application is required for the built-in examples. The bundle excludes media, measurements, third-party programs and the optional Windows executables. Use a new output name for a subsequent build.

In this build the portable worker is **55,568 bytes**. The archive with the export checker and both bridges is **92,212 bytes**. The six optional Windows executables plus the same worker total **210,704 bytes**. These are file lengths, excluding the Python interpreter, host applications and filesystem allocation overhead. Compression and compiler versions may change the size.

解压后进入 cuegraph 文件夹，执行 `python -I -B scripts/cuegraph.pyz demo shutter` 即可试用。便携包保留两个宿主的只读接入脚本，计时所用的原生命令按需另编译。

### Check the exported cut · 直接抽查成片

An old timing report can still look correct when the movies are reversed.
The [review command](skill/cuegraph/scripts/review.py) derives target offsets from
an edit or a chosen two-anchor solution. It independently searches both sides of
zero in selected picture regions and first differences of the mixed audio.
The result separates prior evidence, fresh probes and unprobed cue IDs.
Only the selected signals are checked. Individual stems, text accuracy and the
rest of the movie still need review.

~~~shell
python -I -B build.py
python -B -m unittest discover -s qa -p "test_review.py" -v
~~~

With trusted FFmpeg and ffprobe on PATH the [integration test](qa/test_review.py)
creates a tiny two-second movie pair in a temporary folder. It checks both
directions with the same evidence. Without a decoder, only that test skips.
To check your own exports, use the [job format](skill/cuegraph/references/review.md)
with two short constant-rate MP4 or MOV files. No sample film is distributed.

在同一段的前后两版中，选一个确实会动的区域，再选一个应保持原位的对象。
程序会分开报告已有记录和本次实测。可用同一份回执交换新旧片，验证能否发现方向错误。
另有[字幕三方比较与计分条件复算](docs/results.md)，均可在本地运行。

### Solve two timing changes in one call

The fall moves 12 frames later. The splash should be 4 frames earlier relative to the fall. How many alternatives fit the shot, which sounds need to move, and can the camera and caption stay put? Run this from the repository root with Python 3.12. No network or renderer is needed.

~~~shell
python -B build.py
python -I -B bin/cuegraph.pyz run example/solve.json
python -I -B bin/cuegraph.pyz demo shutter
python -I -B bin/cuegraph.pyz demo frame
~~~

树倒下延后 12 帧，落水相对倒树提前 4 帧。引擎会告诉你落水相对原片应晚 8 帧，水声晚 16,000 个采样。949 组候选中有 572 组满足全部条件。命令只返回计划，原素材保持不变。

[How the solver works · 时序与写回](docs/timing.md) · [100-job protocol](docs/benchmark.md) · [Full task manifest](bench/manifest.json) · [Measurements and raw data · 实测](docs/results.md)

The original single-edit CLI below remains available. The new executable is built from the files under src. The native Windows helpers are optional.

### Continuous contact · 捕捉两帧之间的碰撞

A spark crosses a thin pane between frame starts. Find its exact entry, exit, contact faces and the first usable audio sample. Add a moving target or an axis-aligned body. On a miss, ask for the nearest distance. [Run the example](docs/contact.md) · [C99 / C++ header](native/cg_sweep.h)

~~~shell
python -I -B bin/cuegraph.pyz run example/sweep.json
~~~

### Frame a full shot · 确保运动中途也不出框

Fit a fixed perspective camera to moving points. Leave space for titles, find the tightest moment along a parabolic path and report conflicting edges if no position works. [Geometry and Blender checks](docs/framing.md) · [C99 / C++ header](native/cg_frame.h)

~~~shell
python -I -B bin/cuegraph.pyz run example/frame.json
~~~

### A contact you can hear but miss on camera · 有声无影

In **demo shutter** a spark touches a pane at exactly 1/48 s, audio sample 1000 at 48 kHz. The 180° shutter has just closed. Change **phase_degrees** to the returned **"7209/80"** in a copy of [the job](example/shutter.json) to cover the whole contact without moving the event or its sound.

**demo shutter** 中，火花碰到玻璃时，第一帧的快门刚好关上，下一帧又来不及。把开启相位改成 90.1125° 就能让整段接触落进曝光时间。这里核对的是几何和时间，实际成像还受遮挡、亮度和渲染采样影响。

## Try the example

A tree's reflection should start falling **12 frames later**. The splash and ripples follow the reflection. The axe strike, shoreline, camera, caption and ambience stay put. Ordinarily you would trace those links yourself, convert frames to samples and make a list of cues to check.

Use Python 3.12 from the repository root. The timing core runs offline with the standard library.

~~~sh
python -B timeline.py plan example/scene.json example/edit.json
~~~

One entry in the [edit](example/edit.json) drives the change. At 24 fps and 48 kHz, a delay of `12f` equals `1/2` second or `24000samples` per channel.

| What to look for | Result for this shot |
| --- | --- |
| Which events follow the edit? | Two anchors, four picture cues and four sound cues move. |
| Does the splash still follow the ripples? | The ripples start at 134.32 s and contact occurs at 134.37 s. The 50 ms lead is intact. |
| Which parts need attention? | Picture frames `[3131, 3353)` and audio samples `[6264480, 6557760)` including the reserved mix tail. |
| What must stay put? | Four locks protect `axe`, `bank`, `caption` and `bed`. |

Compare the plan with the supplied measurements.

~~~sh
python -B timeline.py check example/scene.json example/edit.json --evidence example/observed.json
~~~

Expect `"ok": true`, `"checked": 12` and `"issues": []`. These are eight moved cues and four locks. For a failure you can reproduce, change `"wash": 24000` to `"wash": 0` in a **copy** of the evidence and pass that file to `--evidence`. The checker exits with code 2 and identifies the missed sound.

~~~json
{"id":"wash","expected_ticks":24000,"observed_ticks":0,"code":"MISMATCH"}
~~~

The repository includes a recorded measurement set from one shot. Replaying it exercises the checker. For your own footage you supply event bindings, rendering, mixing and measurements. This original timeline.py entry point reads JSON. The 0.3 worker can also check motion in an explicitly supplied video region with a local FFmpeg and ffprobe.

## Connect an agent

The portable 0.3 agent can use **run -** for one UTF-8 JSON job or **stream** for read-only JSON lines. Use **help** to list operations. Check **ok** and the operation-specific result, including infeasible bounds or a refused match, before acting. See [the command reference](skill/cuegraph/references/commands.md).

For the original single-edit interface below, bind event relationships once and reuse them across revisions. For a one-off trim in an unstructured video, setting up the event map may take longer than editing directly.

| Task | CLI arguments after `python -B timeline.py` | Read from stdout |
| --- | --- | --- |
| List cue IDs and the current revision | `inspect example/scene.json` | `events`, `revision` |
| Trace why a cue moves | `query example/scene.json rings` | `event.path` gives `axe → fall → touch → rings` |
| Preview without writing | `plan example/scene.json example/edit.json` | `changed`, `locked`, `frame_ranges`, `dry_sample_ranges`, `sample_ranges` |
| Save a revised scene separately | `commit example/scene.json example/edit.json --out next.json` | Plan plus a new file. An existing destination is never overwritten. |
| Compare observed and planned offsets | `check example/scene.json example/edit.json --evidence example/observed.json` | `ok`, `checked`, `issues` for a matching revision pair |

1. Set the edit's `base` to the current revision. Set `shift` to a map of cue IDs and signed time deltas. Avoid editing an ancestor and its child in the same change.
2. Give each cue an absolute time or one parent and a relative offset. Use integers or exact strings such as `"0.5s"`, `"12f"` and `"24000samples"`. Fractional frame rates such as `"24000/1001"` work. A shift that cannot land on the required sampling grid fails with `OFF_GRID`.
3. Use absolute, half-open ranges, with the end excluded. Let your renderer and mixer add any further handles for temporal effects. Measure the actual output independently.
4. Supply `base`, target `revision` and `measured` integer offsets keyed by cue ID. For valid invocations, read the JSON result and exit code. Success exits 0. A rejected edit or failed check exits 2. On `STALE_REVISION`, inspect the scene again before replanning. Missing observations fail the check.

Run the [original tests](test_core.py) with `python -B -m unittest -v test_core`. After building the 0.3 worker, run `python -B -m unittest discover -s qa -p "test_*.py" -q`. Optional host probes and their dependencies are documented separately.

## 中文上手

**适合反复改同一段镜头的人和 AI。** 先在[场景文件](example/scene.json)里写清画面和声音跟随哪个事件，再改[一处时间](example/edit.json)。工具会沿着事件关系计算偏移，省去逐层找关键帧、换算音频采样点、手列复查清单的步骤。

示例里，水中的倒影晚倒下半秒。水纹、落叶、落水声一起推迟，斧响、岸上的树和镜头、字幕、环境底声保持原位。先运行上面的 `plan` 看改动范围，再运行 `check` 比对 12 条记录。若漏改了 `wash`，它会指出这条声音应延后 24,000 个采样点，实际位移为零。

先在源码根目录运行 `python -B build.py`，再用 `python -I -B bin/cuegraph.pyz demo shutter` 看快门能否捕捉两帧之间的碰撞。用 `demo solve` 试两个时间一起改，`demo frame` 检查抛球中途会不会出框。这些示例只需 Python 3.12 标准库。

接入自己的工程，需要把事件绑定到实际绘图和混音程序，再从成片测量位移。读视频区域要提供 FFmpeg 和 ffprobe。[Blender 后台查询](integrations/blender/README.md)和 [UE 5.8 只读接入](integrations/unreal/README.md)只给建议。Blender 做过实际宿主验证，UE 目前只验证了模拟选区和真实计算程序。

## License

[MIT](LICENSE).
