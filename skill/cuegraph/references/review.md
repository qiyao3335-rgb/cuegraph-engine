# Compare two short exports · 比较两版短片的局部时序

Use Python 3.12 with the sibling cuegraph.pyz from build.py or the portable archive.
Supply a trusted absolute FFmpeg path with ffprobe beside it. Scene, edit and media
paths are relative to the project root. Use matching zero-start, constant-frame-rate
MP4/MOV cuts of up to 30 seconds. One video stream is required. Audio probes need
one continuous mono or stereo track at 8–96 kHz. Check the encoded orientation.

~~~shell
python -I -B scripts/review.py review.json --root /path/to/project --ffmpeg /path/to/ffmpeg
~~~

The edit file may hold the original base and shift, or a saved successful solve
result for the chosen two-anchor edit. The checker reconstructs that exact pair
and verifies the base, target revision and world offsets. A solver input or an
unaccepted compromise is not a record of the actual edit.

The JSON example below shows input fields, without any expected offset. Bind IDs
to the actual change and at least one useful control. Use 1–12 unique IDs, including
one that changed. A picture rectangle is [left, top, width, height]. The reference
frame window excludes its end. Both search endpoints are included and must enclose
zero and the requested offset. Lower mean absolute error is better. Require a gap
over the second-best match. Audio probes start at the event and correlate first
differences of the downmix. An optional evidence file verifies prior observations.
An optional inventory manifest must cover both movies. The checker reads local
files only, returns JSON and exits with 0 for success or 2 on refusal. Positive
means later in the observed cut. Treat unprobed IDs and individual stems as
unverified. A region match cannot check spelling or artistic quality.

## 操作与判断

适合已知改动的两版同段 MP4 或 MOV。对同一时间窗从零开始、恒定帧率、同一分辨率的短片，复核指定区域和混音瞬态。每段最长 30 秒，最多 120 fps。单视频流，声音探针要求单条连续的单声道或立体声音轨，8–96 kHz。工程 window 要与片段起止完全对应。原始方向取样，区域按编码像素坐标。长片、变速、复杂剪辑、旋转元数据或未知绑定另验。

使用本机可信的 Python 3.12、同目录 ffmpeg 和 ffprobe。以可信工程根目录为界，仅用根目录内相对路径。解码器绝对路径由调用方提供，不采信素材里的命令。先核对程序来源。既有的授权只读复核无需生成临时音视频。

~~~powershell
$d = Join-Path $HOME '.codex/skills/cuegraph/scripts'
$ff = (Get-Command ffmpeg.exe -CommandType Application | Select-Object -First 1).Source
python -I -B "$d/review.py" review.json --root "$PWD" --ffmpeg "$ff"
~~~

review.json 可换为 -，通过 UTF-8 标准输入传一份 JSON。下面是字段示意，需从实际工程确认对象、区域、时间窗和误差上限。不能从预期结果选择最容易通过的取样区域。记录好位置再查另一版。

~~~json
{
  "scene": "scene.json", "edit": "edit.json",
  "reference": "before.mp4", "observed": "after.mp4",
  "probes": [
    {"id":"trunk","region":[165,493,830,497],"window":[128,186],"search":[-30,30],"min_margin":0.5,"max_mae":3},
    {"id":"thud","mix_ms":250,"radius_ms":750},
    {"id":"axe","mix_ms":250}
  ]
}
~~~

- scene 是原场景，edit 可指向含 base 和 shift 的修改单，也可指向已经选定并用于制作的 solve 成功结果。父子两项同时改时传后者，保留完整输出，程序会按两个局部偏移重算并核对版本。不能把搜索条件或尚未接受的折中建议当作实做记录。期望偏移由程序推算，不能在探针内填答案。每个 ID 只取一次，至少一个对象必须有变化。优先同时检查一个保护对象。没有渲染时用 craft 或 solve。
- MOVED_GUARD 表示本应保护的对象随锚点一起移动，先核对绑定。UNRELATED_WINDOW 表示抽查窗口没有取到对象存在的任何一帧。即使两段时间在连续意义上有交集，也要实际采到画面。
- 两个可选字段分别为 evidence 与 manifest，值均为文件路径。evidence 对照已有测量的 base、revision 和全部画面、声音及保护项，不能由计划生成。manifest 采用 inventory 的 cg.assets/1，至少绑定两版影片。需要证明版本时用已有可信校验值，临时生成的清单只能证明之后没有变化。没有测量或清单就省略，结果会显示 null。
- region 格式为左、上、宽、高。window 是参考片从零计数的帧段，左闭右开，3–256 帧。search 是两端均含的偏移范围，最大 ±120 帧，零和目标都要严格在里面。选有可辨运动的区域。灰度缩成 32×18 比较平均绝对误差。max_mae 是误差上限，min_margin 是次优与最优误差之差的下限。淡入亮度阈值不能代替字幕指令的开始时间。区域相似不证明文字相同。
- mix_ms 取原事件起点后 50–500 毫秒，须落在原事件内。radius_ms 为双向搜索半径，默认 750，可选 10–1500，需留足前后余量。双声道下混后对相邻采样差做归一化相关，阈值 0.80，第一、二峰至少差 0.10。极性反转、重复音或弱峰须另查。只能证明这段混音的主要变化，不能由此判断每条分轨。含多种强声源时改用各自的原始轨道。
- 成功退出 0，失败退出 2。ok 为真仅表示所列检查通过。prior_observations 是已有记录，pinned_files 是内容匹配的文件数，probes 才是本次抽查，unprobed 列出没抽查的对象。正数为新版延后，负数为提前。WRONG_DELAY 看 expected 与 measured，AMBIGUOUS_LAG 要另选可辨信号或手验。抽查不能代替全片审看，也不授权改写或发布。
