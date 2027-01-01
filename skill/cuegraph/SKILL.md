---
name: cuegraph
description: 创作时用 CueGraph 联动画面和声音，测录音偏移、连续碰撞与快门曝光，求整段安全取景，叠合 PNG，校时字幕和 WAV，核对素材与版本。
---

在可信工程目录用相对路径，先核对绑定。PowerShell 只读示例

~~~powershell
$d = "$HOME/.codex/skills/cuegraph/scripts"
python -I -B "$d/cuegraph.pyz" demo shutter
python -I -B "$d/cuegraph.pyz" craft scene.json 倒影 12f --keep 岸上 --evidence observed.json
& "$d/cuegraph-view.exe" --focus 主角 views.json
~~~

传 UTF-8 JSON 用 run 文件名，标准输入用 run - 或 --focus ID -。多机位用 {"op":"batch","jobs":[...]}，二维每项 {"op":"layers","viewport":[宽,高],"layers":[{"id":"字","rect":[x,y,宽,高]}]}，后层在前。

双时间修改用 solve，整段构图用 frame，碰撞和快门用 sweep，双路对齐用 align，图层合成用 over。未实测只报计划。先看 ok，再看有无可行解。获授权后只写新文件，原生媒体命令直接写出。按需读[命令细节](references/commands.md)。
