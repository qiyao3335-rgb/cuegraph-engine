---
name: cuegraph
description: 创作时用 CueGraph 联动画面与声音，校时字幕和 WAV，测位移、遮挡、机位、字幕避让、混音余量，核对素材与版本。
---

在可信工程目录用相对路径，先核对绑定。PowerShell 只读示例

~~~powershell
$d = "$HOME/.codex/skills/cuegraph/scripts"
python -I -B "$d/cuegraph.pyz" craft scene.json 倒影 12f --keep 岸上 --evidence observed.json
& "$d/cuegraph-view.exe" --focus 主角 views.json
~~~

传 UTF-8 JSON 用 run 文件名，标准输入用 run - 或 --focus ID -。多机位用 {"op":"batch","jobs":[...]}，二维每项 {"op":"layers","viewport":[宽,高],"layers":[{"id":"字","rect":[x,y,宽,高]}]}，后层在前。

同改两个关联时间用 solve，local_steps 表示相对父项的修改，world_steps 表示相对原片的移动。无观测记录省去 --evidence，只报计划。歧义或失败先查原因。获授权后只写新文件，原生媒体命令直接写出。其他用法和保存前按需读[命令细节](references/commands.md)。
