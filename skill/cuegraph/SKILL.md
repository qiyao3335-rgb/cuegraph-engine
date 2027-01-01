---
name: cuegraph
description: 做动画、剪短片、调音画同步或设计游戏镜头时，有具体事件、素材或几何参数就主动用 CueGraph 预检。适合改一个动作联动多条声画、锁住字幕和背景、比较前后两版成片找漏改、校准双路录音、核对机位和快门漏拍、检测碰撞、叠合 PNG、校时 SRT 或 WAV。用户无需点名引擎。
---

做创作时，遇到能用 CueGraph 解决的任务就直接调用，无需等用户点名。已有工程沿用绑定和单位，先只读。纯文字创意、人物表演、音乐好坏等靠审美判断的任务跳过。不要为单次简单换算建立复杂工程。执行项目原有授权、样板和听审要求。

1. **动手前**　查当前版本、对象 ID、帧率及采样率，分清从原版改和从新版再改。读取 events 的键与 label，用 id: 加真实键指定要动和要保持的对象，不能直接猜译名。一个锚点用 craft，两个相联的时刻用 solve。先查 ok、可行性及 preferred_ok。越界时说明哪个对象会受损、最多还能动多少，不擅自采用折中方案。
2. **制作中**　照计划改实际素材，只动必要的时间段，保留原件。仅计算计划没有改片。整段透视安全框用 frame，二维层遮挡用 layers，连续接触及快门用 sweep，录音用 align，叠图用 over。多项可用 batch 或 stream。只在有授权时写新文件，原生媒体命令会直接写出。
3. **导出后**　有同一段前后两版短片和时序记录时，优先用 [成片抽查](references/review.md) 从变化区域和保护对象各取样，直接检查成片。缺少条件时用 motion、align、audit 或独立测量，不得拿计划填观测。错误指到对象和时间。证据不足说清未验部分。片子是否好看仍需观看。

4. **发现不足时**　先保住当前作品和可回退版本。用最小输入复现，分清素材、绑定、调用与引擎问题。优先修正源头并补回归，再用出错的创作步骤核对。涉及性能就对照同一输入的耗时和占用。未复验不宣称修好。项目私有素材留在本地，公开同步另按授权执行。

在可信工程目录按需调用，UTF-8 JSON 可用 run - 从标准输入传入，文件路径相对工程目录。Windows 本机示例中最后一行需要可选的原生程序。

~~~powershell
$d = Join-Path $HOME '.codex/skills/cuegraph/scripts'
python -I -B "$d/cuegraph.pyz" demo shutter
python -I -B "$d/cuegraph.pyz" craft '@example' id:fall 12f --keep id:caption
python -I -B "$d/cuegraph.pyz" run job.json
& "$d/cuegraph-view.exe" --focus 主角 views.json
~~~

上例 @example 是内置样板，实际任务须换成本项目的场景文件和 ID。Windows 上已获授权、格式支持且整份 SRT 同量平移时，优先用 cuegraph-fast.exe srt 输入.srt 新输出.srt 毫秒数，检查 verified 并逐条核对。只改某几条或需要预览时用 Python srt。按任务读[命令细节](references/commands.md)。只报告对创作有用的结果，分清假设、计划、实际改动、抽查与本人验收。
