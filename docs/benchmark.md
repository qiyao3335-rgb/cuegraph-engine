# Protocol 1 — 100 jobs fixed before measuring the new solvers

This is a test of local tools an agent can call without a UI. There are five
equally weighted groups of twenty authored jobs. They are not a random sample
of the software market. A point represents one job, never an entire application.
The old timeline, extra capabilities and later stress checks score no points.

## Inputs and independent checks

Run `python -B bench/freeze.py` to check the manifest. Hashes cover this protocol,
each generator as UTF-8 with LF line endings, each task descriptor, and the
actual logical input bytes. Tests use no personal media. The harness alone can
see fixtures and expected answers. Neither runner receives a case ID, expected
result, generation seed or access to the answer key as an argument.

| IDs | Work | Reference application or library | Required result |
| --- | --- | --- | --- |
| T01–10 | Whole-track SRT offset | FFmpeg subtitle stream copy with input offset | Every numbered time pair plus complete text in order, ignoring UTF-8 BOM, CRLF and padding between cues |
| T11–20 | PCM WAV delay or advance | FFmpeg adelay or atrim with optional fixed-length trim or pad | Same sample rate, channels, sample width, frame count and all interleaved sample bytes |
| D01–20 | Continuous moving point against translating axis-aligned boxes | Godot AABB segment intersection in relative space | First collider and time within 0.00001 s, closed interval, input order breaks ties, null on miss |
| C01–20 | Smallest backward dolly preserving the entire safe frame | Blender perspective camera and projection matrix, analytic clipping | Correct feasibility and distance within 0.000003 × max(1, absolute expected metres), 0.01 px reprojection tolerance, same axial depth tolerance |
| S01–20 | Dual-recorder alignment | SciPy signal.correlate with method auto and window normalization | Exact lag in samples, or explicit refusal on flat, weak or ambiguous evidence |
| P01–20 | Straight RGBA8 source-over stacks | Pillow Image.alpha_composite | Exact alpha, at most one RGB code value of final deviation per overlay, including hidden colour on zero coverage |

T uses generated source plus integer offsets, digital silence and exact sample slicing as oracle.
D enumerates rational face crossing times. C intersects independent scalar inequalities and
reprojects the selected view. S uses the injected delay and the generation contract
in alignment_cases.py. Compare all complete windows, absolute mean-centred
correlation, minimum score 0.55 and lead 0.10 over every alternative including neighbours.
P uses integer weights. For each overlay let w = 255 As + Ad (255 - As).
Round w / 255 and (255 As Cs + Ad (255 - As) Cd) / w to nearest at each
step, keeping destination RGB if w is zero. This group works in stored values.
Any linear-light render or extra metadata guarantees are separate.

## Two measurements and a conservative count

* **One call.** Direct child process, same local input, normal filesystem caches,
  new output or JSON answer, no fixture creation or referee time. Each case runs
  six paired trials, alternating which runner starts first. Include startup, loading,
  computing and emitting the answer. No GUI, project scan or editor plug-in install.
  Use direct Windows process elapsed time, CPU cycles and peak working set. Also
  disclose peak commit, CPU time and logical I/O. These indicate process cost,
  not power, GPU energy, physical disk activity or a model's bill.
* **Already running.** Prepared in-memory jobs on both sides. Each runner may
  cache input decoding, construction of native vectors, image buffers or camera matrices,
  never a solved answer. Time the solve including materialization of the required
  output but excluding serialization. Reuse the same prepared case, consume its
  result, use a calibration pass and nine measured blocks, targeting at least
  10 ms per block where feasible. Disclose median and slowest block means.
  Windows FFmpeg is a standalone file command in this experiment. No equivalent
  resident FFmpeg test is available here. Its 20 jobs cannot earn joint points.
* **One-call win.** Both answers must meet the same contract in every measured
  trial. CueGraph median elapsed and median cycles must each be at most 90% of
  the reference and median peak working set must be lower. Each of these three
  measures must also be strictly lower in at least five of six matched trials.
* **Joint win.** A one-call win plus correct resident output and a resident
  median at most 90% of the reference, faster in at least seven of nine blocks.
  Require at least **50 joint wins out of all 100** for the stated local target.
  Report both counts by group. Missing measurements, an invalid reference,
  any incorrect result, timeouts, unsupported cases and ties receive zero.
  Show losses as well as wins. Do not extrapolate native versus scripting
  results to all implementations, editor throughput, or an untested platform.

A direct native implementation can benefit heavily from avoiding a host process.
The joint score keeps launch costs alone from establishing a win. Different
hosts expose different levels of native acceleration. A scripting API result
is a measurement of that specific integration. It does not establish a faster
C++ primitive. Publish hardware and builds, host versions, the measured
adapters, raw per-case trials, verification results and reproduction instructions.
If code needs repair, keep the input manifest and thresholds fixed, disclose
the repair, and repeat the affected comparisons in full.
