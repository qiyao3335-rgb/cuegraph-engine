---
name: cuegraph
description: Use CueGraph offline to plan and verify linked timing edits, contact and shutter timing, camera framing, dual-recorder offsets and PNG layers. 用于创作前的时序、取景、碰撞、录音和图层核对。
---

# CueGraph 0.3 · Python 便携版

Extract the entire archive. The skill directory contains **scripts/cuegraph.pyz**,
two optional read-only host bridges and the license. Use a trusted Python 3.12.
No network service, compiler or native worker is required.

~~~shell
python -I -B scripts/cuegraph.pyz demo shutter
python -I -B scripts/cuegraph.pyz demo solve
python -I -B scripts/cuegraph.pyz demo frame
python -I -B scripts/cuegraph.pyz help
~~~

For a real job, run from the project folder. Give the absolute path to
the zipapp, then **run -** with one UTF-8 JSON object on stdin, **run job.json**
for a file or **stream** for read-only JSON lines. Use project-relative paths
inside a job. Check **ok** and feasibility before acting. A plan cannot verify
a render. Use **--write** only when authorized, and always select a new output.

| Goal | Command or JSON operation |
| --- | --- |
| Move a linked event and preserve locks | craft |
| Solve for two offsets and count legal alternatives | solve |
| Check observations or a file manifest | check, audit |
| Find contact time, frame, sample and exposure | sweep |
| Fit moving objects inside the safe area | frame |
| Estimate a constant time offset between recordings | align |
| Layer PNG files and inspect pixels before saving | over |
| Retime subtitles or a PCM stem | srt, wav |
| Check one subject across views | focus |

先完整解压，进入 cuegraph 文件夹运行上面的示例。用在自己的工程时，
先核对实际对象、镜头坐标与采样率。便携包只含 Python 版。
包内 references/commands.md 中涉及 Windows 原生 EXE 的指令可跳过。
原生命令的计时结果不代表这个便携版的速度。解码视频做 motion 检查时，
需要另外指定可信的 FFmpeg 与 ffprobe。

- Blender reads a scene or the current selection. See **integrations/blender/README.md**.
  Use **scripts/cuegraph.pyz** from this folder when an explicit worker path is needed.
- The Unreal Editor bridge targets the 5.8 Python API. See **integrations/unreal/README.md**.
  Only simulated selections with a real worker have been tested.
- **LICENSE** contains the MIT terms. [Source and measurements](https://github.com/qiyao3335-rgb/cuegraph-engine)

For a different computer, verify the files against **SHA256SUMS.txt** and
use the host's actual paths. Keep only one copy of this skill active per
agent installation.
