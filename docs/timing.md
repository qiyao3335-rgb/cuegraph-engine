# Solve two linked cues in one call

The input is [a real timing problem with a public, media-free scene](../example/solve.json).
Use the repository root and Python 3.12. Build once, then pipe one job at a time or
send one UTF-8 JSON object per line with **stream**. The process exits on EOF.

~~~shell
python -B build.py
python -I -B bin/cuegraph.pyz run example/solve.json
python -I -B bin/cuegraph.pyz demo
python -B -m unittest discover -s qa -p "test_*.py" -q
python -B -m unittest -q test_core
~~~

The demo uses the older single move and its recorded observations. They cannot
validate a different solution. For a selected solution, capture the full successful
**solve** response as UTF-8 JSON and supply that file as **edit** to the
[export review](../skill/cuegraph/references/review.md). The review reconstructs
the two offsets, checks the revision and then measures the exported signals.
The reference 0.1 entry in the repository root was preserved for existing clients.
The worker lives under src and the optional review script under skill/cuegraph/scripts.
The optional Windows x64 helpers cover whole-track subtitles and PCM,
visibility, gain, camera and contact queries, dual-track alignment and raw
RGBA. Build with **python -B build_native.py PATH_TO_TCC.EXE** using a trusted
local TinyCC 0.9.27 installation. To reproduce the numerical workers used
in the comparison, add **--gcc PATH_TO_GCC.EXE** for MinGW-w64 GCC 16.2.
Native tests skip absent binaries. Instructions and raw data are in
[the measurement report](results.md).

For a portable bundle outside the repository, use **demo solve**, **demo
sweep**, **demo frame** or **demo shutter** after the path to the zipapp.
These examples are embedded. They create no files and need no media.

## 阅读结果

假设树倒下比原片晚 12 帧，水花相对树倒下提前 4 帧。两个局部改动相加，落水相对原片要晚 8 帧。按每秒 24 帧、48,000 个采样，树干和木裂声分别移动 12 帧和 24,000 个采样，水波和落水声分别移动 8 帧和 16,000 个采样。斧响、岸上的树、字幕和底噪保持原位。

在 73 × 13 种搭配中，有 273 种违反斧响或字幕的最短间隔。另有 104 种通过这两条限制，却会让水波延续到片尾之后。因此结果为 572 种。示例输入不改任何素材。要查另一条时间线，把 scene 换成工程内相对路径或完整场景对象。

- **axes** 指定两个实际 ID。min 和 max 是局部位移的整数闭区间，prefer 是希望达到的值，三者绝对值上限均为十亿。两个变量共用正步长 step，默认 1f，也可用 1samples 或精确的秒数。用字符串输入分数、十进制或带单位的量。
- **local_steps** 用于修改 at 或 offset，**world_steps** 给出两个锚点相对旧片的位移。其他对象实际移动多少，以 offsets 或完整 plan 为准。旧的 craft 遇到父子同改仍报 AMBIGUOUS_MOVE，防止误解旧请求。
- **keep** 保护世界时刻。已锁定事件不能作为变量。若两个未锁定变量的改动相抵，可让下游锁定项原地不动。原本短到没有采样点的轨道、混音尾部已经被截断的轨道也只能原地不动。
- **preferred_ok** 表示是否恰好满足所求。若为假，返回的是数学上最近的方案。**feasible** 给出同时满足所有时钟和范围的组合数。**explain** 为真时会带出世界时刻与差值受哪些条件限制。无解时返回 NO_SOLUTION。结果为零位移时返回 unchanged，拒绝另存空改动。
- **ledger** 为真时返回完整影响清单。单看计划不能判断文件已改变。测量凭据需给出本次 base、revision、各变动轨道实际测得的帧数或采样数、锁定和保护项实测的零位移。传入 evidence 可查错。传入 manifest 可核对原文件。
- 保存时把预检结果的 **base** 和一个新文件名 **out** 放回请求，再加 **--write** 调用。已存在的路径和过期版本都会被拒绝。它只会另存场景 JSON，不会重渲染影片或覆盖素材。

## Why the solver can skip the grid

Let u and v be the changes to the two world clocks, measured in steps. They
give the local changes x = u and y = v for independent roots. If one cue is
below the other in the dependency forest, use the ancestor first and y = v - u.
Each affected event follows one world clock. Windows and protected events
bound one of u and v. Rules linking the two constrain v - u. Exact media
clocks require a shift to be divisible by the denominator of step × rate.

The solver partitions the shorter traversal into residue classes. Inside one
class the other clock has two moving bounds clipped by constants. Sums of
arithmetic progressions give the exact count. After rounding to its grid, the
closest feasible second coordinate leaves a discrete convex squared error on the
first axis. A binary search locates the minimum. Ties choose smaller x, then
smaller y. The chosen scene is reparsed and its media ledger is checked before
return. No grid of all pairs, floating-point time drift, numerical optimizer
or network call is needed.

The search rejects more than 65,536 residue classes. The scene grammar accepts
at most 48 characters per numeric time token. A best solution that cannot
be encoded exactly raises OUTPUT_TIME_TOO_LONG. Very large counts include a
decimal string with suffix **_exact** for clients with 53-bit integers.
This is an optimizer over two timing terms on a common clock. It does not
infer dramatic intent, solve arbitrary constraint graphs or validate footage.
