# Reproduce the measurements

[Protocol 1](benchmark.md) and the [input manifest](../bench/manifest.json) were
[fixed before developing the new solvers](https://github.com/qiyao3335-rgb/cuegraph-engine/commit/0a81e630c79a2f752c6909afbed90f4e03e335a5).
Each of the 100 jobs has one vote. Check the recorded rows with Python 3.12 on
any machine. No external applications are needed to recalculate the scores.

~~~shell
python -B bench/freeze.py
python -B bench/score.py
python -B bench/score.py --detail
~~~

## Recorded groups

**100/100 one-call wins and 80/100 joint wins** on this Windows machine.
The predeclared joint target was 50. The 20 FFmpeg jobs have no resident
comparison and earn zero joint points. The score covers five sets of
authored operations. It cannot establish how often this tool will win on
an arbitrary project, a different machine, or against an entire editor.

| Group | Valid paired jobs | One-call wins | Joint wins | Median ratios for elapsed, cycles, peak working set | Resident time ratio |
| --- | ---: | ---: | ---: | --- | ---: |
| [T · FFmpeg](../evidence/raw-T.csv) | 20/20 | 20 | 0 | 0.377 / 0.264 / 0.205 | unavailable |
| [D · Godot](../evidence/raw-D.csv) | 20/20 | 20 | 20 | 0.024 / 0.011 / 0.013 | 0.102 |
| [C · Blender](../evidence/raw-C.csv) | 20/20 | 20 | 20 | 0.033 / 0.014 / 0.023 | 0.076 |
| [S · SciPy](../evidence/raw-S.csv) | 20/20 | 20 | 20 | 0.023 / 0.010 / 0.051 | 0.295 |
| [P · Pillow](../evidence/raw-P.csv) | 20/20 | 20 | 20 | 0.317 / 0.175 / 0.343 | 0.132 |

Each ratio divides the CueGraph case median by the reference case median.
Then we take the median of those ratios within the group. Lower is better.
The records contain 600 alternating one-call pairs plus 80 resident pairs
with nine timed blocks per side. All 1,360 final process results passed
the output checks. The slowest relative resident median was S05 at 0.509.
Within this sample all 720 matched resident block means were lower on the
CueGraph side. Independent runs can vary, as the earlier S19 loss below
illustrates.

The measurement is for **native Windows workers**, including host and
adapter costs on the reference side. It does not time portable PNG or WAV
decoding, the UE bridge or the Python zipapp unless explicitly specified.
Process counters do not measure electricity, model tokens, real disk wear
or end-to-end editing speed. For instance, logical writes across the
600 calls per side were slightly **higher** here, 389,754,162 bytes versus
389,750,844. Logical I/O can include pipes and omit memory-mapped reads.
Do not infer a saving on every resource.

### What changes if the cost requirements are stricter?

Run **python -I -B bench/sensitivity.py** against the same files. These are
two independent post-hoc filters on the 80 joint wins. Each retains the
original correctness and repeatability requirements.

| Extra condition | Remaining joint wins out of 100 |
| --- | ---: |
| Median one-call logical writes cannot increase | 40 |
| At least 50% lower median one-call time, CPU cycles and resident time | 79 |

The byte counts include pipe traffic. They cannot measure storage wear or
electricity. These alternative thresholds do not alter the frozen protocol.

### Try a local subtitle file on Windows

The separate [three-way timing check](../bench/compare_srt.py) compares the
native worker, FFmpeg stream copy and the Python CLI. Build the Python worker
and provide the [optional Windows worker](timing.md) and a trusted FFmpeg.
The default fixture is a generated, 33-cue bilingual SRT. To check a personal
file locally, add **--source YOUR_FILE.srt**. Use consecutive numbers from
1, UTF-8, at most 4,096 cues and at most 1 MiB.

~~~powershell
$ff = (Get-Command ffmpeg.exe -CommandType Application | Select-Object -First 1).Source
python -I -B bench/compare_srt.py --ffmpeg "$ff"
~~~

Each trial shifts a temporary copy by 500 ms. All six launch orders run twice.
The common check reads back the numbering, text and both times for every cue.
The JSON includes the duration through verification, process counters, file
lengths and per-round results. Timings include startup. The child counters
exclude the parent verifier. This exercise adds no points to the scored set.

### T · Media timing

[Environment and build identifiers](../evidence/raw-T.json) · [File referee and FFmpeg invocation](../bench/check_media.py)

The 120 paired calls used the same input files and new output names. Both
runners produced the required result in all 240 calls. For T10, a transcript
with 3,600 cues, median elapsed time was 36.75 ms versus 128.74 ms. For T20,
90 seconds of stereo PCM, it was 78.92 ms versus 162.45 ms. Peak working
sets on T20 were 6.12 and 22.98 decimal MB respectively. The native
CueGraph worker checks the output file again before publishing it.

File hashes can differ even with identical samples or captions. The referee
compares exact PCM frame content and declared audio format, or cue order,
text and timing. This measures whole-track operations, including the cost of
starting the programs. There is no resident FFmpeg adapter in this comparison,
so these twenty jobs contribute **zero** joint wins. The comparison does
not cover arbitrary codecs, live capture, resampling or effects.

### D · Continuous contact

[Build identifiers](../evidence/raw-D.json) · [Godot adapter](../bench/godot_sweep.gd) · [Fractional oracle](../bench/check_sweep.py)

Godot 4.8 calls its native AABB segment intersection from GDScript. It prepares
the relative segment and target geometry first. The native CueGraph worker
prepares local extents and speeds. Each solve recomputes actual contact. All
14 hits and six misses were correct in every measured run. D01 resident
medians were 105.27 ns versus 1,047.27 ns. In the three-target D20 case
the medians were 291.14 ns versus 1,411.55 ns. The warm path includes
GDScript dispatch, result construction and consumption. It does not compare
isolated C++ intersection functions or complete physics engines.

### C · Camera framing

[Build identifiers](../evidence/raw-C.json) · [Blender adapter](../bench/blender_frame.py) · [Scalar oracle](../bench/check_frame.py)

Blender 5.2.6 LTS supplies its camera matrix and transforms the world
points through mathutils. Both runners precompute the camera transform
and derive the required retreat analytically on every call. All 17 feasible
and three infeasible cases agreed. For C07, keeping shoes above subtitles,
the resident medians were 193.21 ns and 2,594.71 ns. The measured difference
includes Python iteration over native vectors. These are camera queries,
not renders or a comparison of graphics pipelines.

In a separate [reprojection check](../evidence/reprojection.json), both native
and portable camera positions were assigned to real Blender cameras in
fresh scenes. Each variant gave 146 checks over 22 feasible shots including
five additional moving shots. Worst pixel overrun was 0.000115 px, with no
depth overrun. Four infeasible shots, including one extra, were excluded
from projection. These checks add no points. See [the procedure](framing.md).

The [Blender bridge](../integrations/blender/README.md#independent-checks-in-blender)
has its own additional selection and background-file checks. Neither the
bridge nor any of these extra shots are part of the timed set.
The [separate correctness report](../evidence/host-checks.json) records these
checks with an extracted portable worker and the independent PNG tests
against the corresponding Python source.

### S · Dual-recorder alignment

[Build identifiers](../evidence/raw-S.json) · [SciPy implementation](../bench/scipy_align.py) · [Independent capture design](../bench/alignment_cases.py)

The 20 pairs were equal-length mono PCM16 excerpts. Both tools found
12 exact offsets and declined eight unreliable or out-of-range matches.
The score checks the lag and the decision. Polarity and suggested shifts
have separate tests. SciPy 1.18.1 uses signal.correlate with automatic
method selection and NumPy 2.5.5 for normalization. On S20 (eight seconds
at 48 kHz) the resident medians were 11.36 ms and 38.73 ms. The maximum
block means were 11.57 ms and 39.97 ms.

Three earlier runs are retained outside the scored folder's top level.
No input, target, weight or scoring rule was changed.

1. [Excluded run](../evidence/excluded/raw-S.csv) · [identifiers](../evidence/excluded/raw-S.json).
   Windows had launched a virtual-environment redirector. Process counters
   were for the redirector, so the apparent seven one-call wins were
   unusable. The [Python host preflight](../bench/python_host.py) now checks
   that the process handle and executing interpreter agree on PID and that
   the environment, version and package location match. Both S and P use it.
2. [Direct-child run](../evidence/superseded/raw-S.csv) · [identifiers](../evidence/superseded/raw-S.json).
   All 20 passed. Additional off-suite tests exposed rounding problems
   at exact thresholds and tied peaks. Both solvers now account for
   floating error within 1e−14. The C worker also centres on the nearest
   integer mean. Benchmark thresholds remain 0.55 and 0.10.
3. [Corrected, full-padding run](../evidence/before-wrap/raw-S.csv) · [identifiers](../evidence/before-wrap/raw-S.json).
   S19 lost the resident comparison at 593.625 versus 488.268 microseconds,
   with three of nine blocks faster. Another job of identical length was
   faster, so this loss alone cannot establish a cause. We tested a
   [short-wrap correction](alignment.md#reducing-transform-storage) on
   additional lengths, then reran all 20 jobs with the revised worker.
   S19 now used 8,192 transform bins and measured 132.32 versus 432.45
   microseconds. The table uses only the final complete run.

### P · Source-over compositing

[Build identifiers](../evidence/raw-P.json) · [Pillow adapter](../bench/pillow_over.py) · [Integer referee](../bench/check_over.py)

All layers use straight RGBA8 in stored values. CueGraph matched the
integer reference exactly for all 20 stacks. Pillow 13.0.0 matched alpha
and differed by at most one RGB code, within tolerance, on nine stacks.
P20 combines three 1920 × 1080 layers. Its resident median was 3.93 ms
against 20.90 ms, with slowest block means of 4.43 and 23.89 ms.

The native path may reuse output storage and select AVX2 at runtime.
Pillow's public alpha_composite operation allocates a new image per
overlay and can hold the previous image while creating the next one.
Each solve recomputes pixels. Each timed iteration consumes a sample
of the result. The referee checks the entire final file of each process.
There is no compression, colour conversion, mask editor or Photoshop
host in this comparison. The portable [PNG checks](over.md) are separate.

## Repeat an experiment

Measurements here use Windows 11 x64, an Intel i7-11800H, Python 3.12.9,
TinyCC 0.9.27 for the timeline and spatial workers, and MinGW-w64 GCC
16.2 (w64devkit 2.12.1) for alignment and compositing. For S and P use a
trusted Python installation with the NumPy, SciPy and Pillow versions
above. The [runner](../bench/runner.py) uses
direct process counters, an isolated directory and fresh generated inputs.
Run one group at a time on an otherwise idle machine. Supply a fresh results
folder. Published reports will never be overwritten by the runner.

~~~powershell
python -B build_native.py PATH_TO_TCC.EXE --gcc PATH_TO_GCC.EXE
python -B bench/runner.py T --host PATH_TO_FFMPEG.EXE --out my-run
python -B bench/runner.py D --host PATH_TO_GODOT.EXE --out my-run
python -B bench/runner.py C --host PATH_TO_BLENDER.EXE --out my-run
python -I -B bench/python_host.py S --out my-run
python -I -B bench/python_host.py P --out my-run
python -B bench/score.py my-run
~~~

Each raw CSV contains six pairs per job plus a separate pair of resident runs
where supported. The order column records which program started first.
**cg** means the native worker, **ref** the comparison tool. In resident rows
**warm_ns** lists nine average nanosecond costs per solve, with **loops** calls
per block. Process counters on those rows describe the full measurement
process. Only the block means enter the resident score. **answer** records
the scored answer or the output file digest. Validate the files by rerunning
the independent referee. A digest alone cannot establish correctness.

## 中文读数

这台电脑上，100 题单次调用都通过，80 题同时通过连续计算。另 20 题缺 FFmpeg 常驻对照，综合计零。每题先核对输出，单次调用的耗时和 CPU 周期中位数都要至少低 10%，峰值工作集也要更低，三项分别至少赢 6 对里的 5 对。再要求连续计算中位数至少快 10%，9 对中至少赢 7 对。原始表中的 T 是字幕与音频，D 是连续碰撞，C 是取景，S 是录音定位，P 是图层合成。

这里比较的是具体操作和调用方式。专用工具省掉启动大型宿主的成本，对多次短调用有用。能否在长时间连续工作时保持优势，另看常驻计算一栏。测试不涉及大型关卡渲染或整套剪辑软件的全部能力。
