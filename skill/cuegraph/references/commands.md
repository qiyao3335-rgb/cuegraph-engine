# 只取当前任务所需的一节

## 通用入口

在可信的素材共同父目录运行。输入用相对路径或 UTF-8 JSON，先只读预检。以下按本机路径示例，技能迁移后取本文件旁的 scripts。无需联网、服务或新安装的运行库。

~~~powershell
$tools = Join-Path $HOME '.codex/skills/cuegraph/scripts'
$cg = Join-Path $tools 'cuegraph.pyz'
python -I -B $cg demo
python -I -B $cg demo solve
python -I -B $cg demo shutter
python -I -B $cg demo frame
python -I -B $cg craft scene.json 倒影 12f --keep 斧响 --keep 岸上 --evidence observed.json
python -I -B $cg run job.json
& "$tools/cuegraph-view.exe" --focus 主角 views.json
& "$tools/cuegraph-gain.exe" 3 -6 0.8 -12 0.7
~~~

- 优先取完成任务所需的最短回复。已有场景用 craft，已知机位只问一个对象用 --focus，多个预检可发 {"op":"batch","jobs":[...]}。普通入口需要 Python 3.12，用 help 加操作名查字段，run - 接受单份 JSON，stream 接受只读逐行 JSON。
- 先核对事件绑定。歧义列出候选，确认 ID 后可用 id:fall。帧与采样必须精确对齐，建议值须经确认再改。计划和观测记录分开。gate 要求所有画面、声音及保护对象的观测和文件清单。它不控制直播。
- 获得相应授权后才保存。总是给新文件名。普通入口用 --write，craft 还需预检返回的完整 --base。Windows 原生字幕和音频命令一经调用就写新文件。失败看 JSON 的 code，不能跳过安全检查。
- 原生视图遇到不支持、精度或格式问题用 Python 入口重新校验。素材始终保留，涉及新创作仍按当前项目的样板和音乐听评要求执行。

## 时间和证据

- 两个时间一起改时用 {"op":"solve","scene":"scene.json","step":"1f","axes":[{"id":"fall","min":-12,"max":60,"prefer":12},{"id":"touch","min":-6,"max":6,"prefer":-4}],"keep":["caption"]}。两项都填真实 ID，偏移按相对父项的整数步数给出。核对 world_steps 和 offsets 后再动对应的素材，preferred_ok 为假时先交出建议。explain 可列出限制，ledger 可返回完整的 plan。按需传 manifest 和 evidence。写新场景要求 --write、预检返回的 base 与新 out，同时保护现有文件。

- 时间表使用 schema 1、fps、hz、半开秒区间 window 和 events。事件含 kind 与绝对 at，或 parent 和相对 offset，画面 picture、声音 sound、保护项 guard 还需正 length，逻辑锚点为 event。时刻用整数、十进制字符串、分数字符串或带单位的字符串。工程首次使用要将 ID 绑定到实际源对象，不能从计划反推测量。
- 例 {"op":"craft","scene":"scene.json","move":{"fall":"12f"},"keep":["caption"],"evidence":"observed.json"}。先预检，失败查 inspect、query、advise。计划会指出需重做的时间范围。--evidence 核对已有测量，原视频不会因为计划自动变化。
- 核对成片用 motion，另传 --ffmpeg 和本机可信 ffmpeg 的绝对路径，同目录需有 ffprobe。例 {"op":"motion","reference":"before.mp4","observed":"after.mp4","region":[10,10,200,200],"window":[30,80],"search":[-12,24],"expected":12}。用有稳定运动差异的区域，window 左闭右开，search 两端均含。估计单位是解码帧。结合素材选用 max_mae 和 min_margin 拒绝低置信结果，不能证明整片或声音无误。
- inventory 只读文件建清单，audit 对照内容。history.create 用新 .cgh，history.append 或 history.append_many 需最新 base_seq、base。history.get 用 seq 取回内容。不得擅自删除中断后留下的 .pending。

## 整段取景

- 用 {"op":"frame","viewport":[1000,1000],"camera":{"eye":[0,0,0],"target":[0,0,-1],"fov_y":90,"near":0.25,"far":20},"insets":[0,0,0,0],"duration":1.25,"points":[{"id":"ball","xyz":[0,0,-2],"v":[0,10,0],"a":[0,-14,0]}]}。右手坐标系，竖直视场角，默认向上为 Y。insets 按左上右下的像素数。给速度或恒定加速度时必须给正时长，检查整个区间。
- 每项可加 half，如 [1,2,1]，表示以 xyz 为中心、三个世界轴半尺寸分别为 1、2、1 的包围盒。只需传一次中心及速度。含 half 时投影为中心，约束看 corner。包围盒始终平行于世界轴，不能随物体旋转。
- 先查 distance 是否为空。无解时根据 limiting、blocking 给出的对象、边界和时间调整方案。有解用 eye，并留意 max_distance。Python 加 explain 可取投影。Windows 单点或多点数值任务可用 cuegraph-space.exe job.json。带 half 的取景用 Python。只保证输入对象的透视边界，不检查遮挡。

## 连续接触

- 用 {"op":"sweep","p":[-12,1,3],"v":[1200,0,0],"duration":0.0625,"boxes":[{"id":"pane","min":[13,0,2],"max":[13.03125,2,5]}],"clock":{"fps":24,"hz":48000},"explain":true}。同一坐标系，速度按秒。half 可填运动物体的三个轴向半尺寸，目标可同样给 v。只算匀速平移和轴对齐盒。
- 用 time_exact 和 exit_exact 取闭区间。clock 的 window 左闭右开。先看 in_window，frame.count_inside 为零表示帧首没采到。sample.next 是不提前的采样，注意 next_in_window。未碰到时用 nearest 看最近距离和方向。轻量命令 cuegraph-space.exe job.json 只接受数值几何字段，去掉 clock 和 explain。需要分数输入、媒体时钟或未命中解释时用 Python。

- 需要看快门能否覆盖碰撞时，在 clock 加 "shutter_degrees":180 和 "phase_degrees":0。角度使用整数或精确字符串。exposure.frames 是有交集的帧数，exposed_s 是有效秒数。fit_one_frame_phase_degrees 给出能容纳完整接触的单帧快门开启相位，空值表示按当前约束找不到。只适用于全局快门，不保证渲染结果。UE 5.8 只读接入见[运行说明](https://github.com/qiyao3335-rgb/cuegraph-engine/blob/main/integrations/unreal/README.md)，尚未在编辑器内实测。

## 合成 PNG

- 普通入口用 {"op":"over","layers":["base.png",{"src":"mark.png","at":[12,4],"opacity8":192}],"mode":"linear-srgb","probe":[[12,4]]}。左上为原点，前项在下，超出底图的部分裁去。probe_rgba 按顺序给像素，rgba_sha256 可比对预检和另存值。确认后加 out 和 --write。
- 默认 stored 每层在存储值上取整。linear-srgb 在线性光里合成，最后一次量化。限非交错 RGB8 或 RGBA8，未标色视作 sRGB。新文件只保留显示像素和 sRGB 声明。色彩配置、动图和其他格式先核对要求。
- 同尺寸原始 RGBA8 存储值可用 & "$tools/cuegraph-over.exe" 1920 1080 out.rgba base.rgba top.rgba，获准后直接另存。每层都应恰好为宽 × 高 × 4 字节，颜色未预乘透明度。

## 字幕和录音

- align 只测量，不改录音。普通入口用 {"op":"align","reference":"camera.wav","observed":"room.wav","rate":48000,"max_lag":2400}。两段起点相同、等长同采样率、单声道小端 PCM16，每段不超过 1,048,576 个采样。原生命令 & "$tools/cuegraph-align.exe" camera.pcm room.pcm 48000 2400 0.55 0.10 只收无文件头的 .pcm。先看 ok，拒答就换取样片段。lag_samples 为正表示 observed 晚到，实际建议用 shift_observed_samples。例 240 个采样对应前移 5 毫秒。头尾偏差不同须查时钟漂移。

~~~powershell
& "$tools/cuegraph-fast.exe" srt '原字幕.srt' '新字幕.srt' 500
& "$tools/cuegraph-fast.exe" wav '分轨.wav' '新分轨.wav' 24000 resize
~~~

- 这两条直接写出并回读。SRT 是带符号的毫秒，整份平移。局部用普通入口，例 {"op":"srt","src":"in.srt","shift":"100ms","only":[2,2]}，编号按文件内出现次序，从 1 开始，两端包含。遇到会扩大重叠的修改先查看允许范围。
- WAV 位移单位为每声道采样点，先核对原始采样率。例 {"op":"wav","src":"take.wav","shift":"12f","fps":24,"mode":"resize"}。fixed 保长，resize 按位移增减长度。无论哪种模式，只能裁掉数字静音。无信号则实测值为 null。每个独立分轨一个文件。单次增长最多 128,000,000 字节。原生支持普通小端整数 PCM，文件上限 512,000,000 字节。格式不兼容时先用普通入口预检。
- 普通入口需要写文件时加 out 与 --write。用 scene、edit、event 代替 shift 可重新计算联动。外部 plan 只提供时间量，无法证明仍与当前工程一致。verified 核对本次输出，没有检验源素材选取是否恰当。
- cuegraph-gain.exe 第一个参数为目标余量 dB，随后 1 到 64 组推子 dB（−120 到 0）、轨道归一峰值（0 到 1）。attenuation_db 是建议统一降低的正分贝值。这是线性相加的保守峰值上界，未测响度或真峰值。

## 空间和避让

- 二维输入例 {"op":"layers","viewport":[100,100],"layers":[{"id":"字","rect":[10,10,40,20]},{"id":"手","rect":[10,10,20,20]}]}。后项在前，支持 opacity 及矩形 mask。坐标在左上起算，rect 为 x、y、宽、高。
- 三维输入例 {"op":"project","viewport":[1280,720],"camera":{"eye":[0,0,0],"target":[0,0,-5],"fov_y":60,"near":0.1,"far":100},"objects":[{"id":"主角","center":[1,0,-5],"size":[1,2]}]}。仅与相机平行的矩形，近者在前。
- 视图可传 1 至 64 组上述任务组成的 batch。原生每组最多 32 个对象，UTF-8 输入最多 4 MiB。文件名从可信来源自行选取。省略文件时从标准输入读取。完整列表可去掉 --focus 和 ID。Python 等价查询为 python -I -B $cg focus 主角 views.json。
- best.index 是可见率最高的最早机位，下标从 0 开始。best 为 null 表示所有机位都看不见。检查可见率本身，最高也可能很低。incomplete 是看不全的区间，out_of_frame 为出框，depth_clipped 为深度裁剪，masked、faded、missing 和 occluded_by 分别对应遮罩、透明度、对象缺席和遮挡者。区间左闭右开，多个原因可重叠。
- 避让例 {"op":"place","viewport":[1920,1080],"size":[480,90],"prefer":[720,910],"avoid":[[800,850,240,150]],"insets":[64,64,64,64],"gap":12}。insets 顺序为左、上、右、下。所有输入为整数像素，最终需结合实际画面核对。
