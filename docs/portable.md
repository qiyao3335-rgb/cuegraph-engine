---
name: cuegraph
description: Use CueGraph to plan a shot, retime linked edits, check two exported cuts, test shutter timing, frame a moving subject, align recordings or composite PNG layers. 做动画、剪片或设计镜头时主动核对时序、取景、碰撞、录音、图层和成片偏移。
---

# CueGraph 0.3 · Python 便携版

Extract the entire archive. The skill directory contains **scripts/cuegraph.pyz**, **scripts/review.py**,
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
| Compare motion and transients in two short exports | scripts/review.py |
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

For two short exports with the same cut boundaries, follow **references/review.md**.
Run **python -I -B scripts/review.py job.json --root PROJECT --ffmpeg ABSOLUTE_PATH**
with a trusted FFmpeg and its sibling ffprobe. The job path is relative to PROJECT.
The script derives expected offsets from an edit and measures the selected regions
and mixed audio independently. Treat unprobed cues and individual stems as unverified.
在修改前先确认版本和真实对象 ID，检查可以调整的范围。导出后按需抽查改动和保护项。
遇到失败保留可复现的小例子，在修复后复查同一输入。工程修改和发布须遵守项目授权。

- Blender reads a scene or the current selection. See **integrations/blender/README.md**.
  Use **scripts/cuegraph.pyz** from this folder when an explicit worker path is needed.
- The Unreal Editor bridge targets the 5.8 Python API. See **integrations/unreal/README.md**.
  Only simulated selections with a real worker have been tested.
- **LICENSE** contains the MIT terms. [Source and measurements](https://github.com/qiyao3335-rgb/cuegraph-engine)

For a different computer, verify the files against **SHA256SUMS.txt** and
use the host's actual paths. Keep only one copy of this skill active per
agent installation.
