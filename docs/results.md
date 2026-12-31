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

| Group | Valid paired jobs | One-call wins | Joint wins | Median ratios for elapsed, cycles, peak working set | Resident time ratio |
| --- | ---: | ---: | ---: | --- | ---: |
| [T · FFmpeg](../evidence/raw-T.csv) | 20/20 | 20 | 0 | 0.377 / 0.264 / 0.205 | unavailable |

Each ratio divides the CueGraph case median by the reference case median.
Then we take the median of those ratios within the group. Lower is better.
Rows not yet measured earn zero. The process counters do not measure
electricity, model tokens or end-to-end editing speed.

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

## Repeat an experiment

Measurements here use Windows 11 x64 and a trusted local copy of TinyCC
0.9.27 for the optional native programs. The [runner](../bench/runner.py) uses
direct process counters, an isolated directory and fresh generated inputs.
Run one group at a time on an otherwise idle machine. Supply a fresh results
folder. Published reports will never be overwritten by the runner.

~~~powershell
python -B build_native.py PATH_TO_TCC.EXE
python -B bench/runner.py T --host PATH_TO_FFMPEG.EXE --out my-run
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

每题用相同输入对照。先核对每次输出，再比单次调用的耗时、CPU 周期、峰值工作集和程序已启动时的连续计算。评分程序保留全部 100 题作分母。测不到的项目不计分。原始表中的 T 是字幕与音频，D 是连续碰撞，C 是取景，S 是录音定位，P 是图层合成。

这里比较的是具体操作和调用方式。专用工具省掉启动大型宿主的成本，对多次短调用有用。能否在长时间连续工作时保持优势，另看常驻计算一栏。测试不涉及大型关卡渲染或整套剪辑软件的全部能力。
