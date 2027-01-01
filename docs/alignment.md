# Measure the delay between two recorders

Keep the reference track fixed. If the same clap arrives 240 samples later
on the room microphone at 48 kHz, the room track is **5 ms late**. The
suggested timeline shift is **−240 samples**. Measuring never edits a file.

Pipe this job to **python -I -B bin/cuegraph.pyz run -** from the workspace,
or use **--root** to select the directory containing both recordings.

~~~json
{
  "op": "align",
  "reference": "camera.wav",
  "observed": "room.wav",
  "rate": 48000,
  "max_lag": 2400,
  "min_score": 0.55,
  "min_margin": 0.10
}
~~~

For a reproducible example, take two 24,000-sample mono clips of digital
silence with one positive pulse of value 12,000 at sample 12,000 in the
first clip and 12,240 in the second. Indices start at zero. The answer has
**ok=true**, **lag_samples=240**, **shift_observed_samples=-240**,
**polarity=1**, **score=1** and a margin above 0.9999.

## Use the result

1. Check **ok** before using any shift. Positive **lag_samples** means the
   observed track is late. Negative means early. Divide by **rate** for seconds.
2. Apply **shift_observed_samples** to the observed track's timeline start.
   For zero, leave it in place. **polarity=-1** means the best match is
   inverted. Check the recording chain before changing polarity.
3. For a WAV file with enough digital silence, preview the edit below.
   **wav** refuses to remove non-silent samples. If it reports
   **NON_SILENT_TRIM**, move the clip in the editor or add room on the timeline.
   Keep the original. Recheck the same passage after applying the edit.

~~~json
{"op":"wav","src":"room.wav","shift":"-240samples","hz":48000}
~~~

## Inputs and limits

Use workspace-relative filenames. The [portable implementation](../src/alignment.py)
accepts signed little-endian mono PCM16 (**.pcm**, **.raw**, **.s16le**) and
mono 16-bit PCM RIFF/WAVE (**.wav**, **.wave**). Formats can be mixed.
The WAV reader checks the declared sample rate and uses the same chunk rules
as [wav](../src/media.py). Files containing timed metadata such as cue points
may require a plain PCM export. Raw files have no header to verify their rate.
The optional Windows worker takes two raw PCM16 files as described below.

Both clips need the same sample rate and length **N**, up to 1,048,576
samples per clip. Use a positive integer **rate** in Hz up to 1,000,000,000.
Choose an integer **max_lag** L in samples. The search includes both −L
and +L. At 48 kHz, L=2400 covers ±50 ms. A zero limit tests only zero lag.
Choose corresponding excerpts with enough common signal in the middle.
If they start at different timeline positions, account for those origins
before moving a full track. A single offset cannot correct clock drift,
sample-rate conversion, edits inside the take or fractional-sample delay.

## How the decision works

For each integer lag d, compare reference[i] with observed[i+d] over
**L ≤ i < N−L**. This uses the same reference samples at every lag. At
least two reference samples must remain. Each score is the absolute
Pearson correlation after removing both window means. A constant window
has no timing information. The portable solver uses direct products on
small inputs and a packed FFT on larger ones, then rechecks the two leading
FFT candidates with integer sums.

**score** is the strongest correlation. **margin** is the difference
from the next strongest valid score, including adjacent sample positions.
A missing runner-up counts as zero. Both thresholds are optional numbers
in [0, 1], with defaults shown above. The scores measure similarity and
separation. Neither estimates the probability of correct alignment.

Both cutoffs are inclusive. To allow for floating-point rounding, a score
or margin within **1e-14** of its cutoff meets it. For example, a perfect
match with a runner-up of 0.9 meets the default 0.10 margin even if the
reported difference is 0.09999999999999998. Two valid candidates within
**1e-14** of each other count as tied even when **min_margin** is zero.

| Refusal | What to try |
| --- | --- |
| NO_VARIATION | Select a passage with activity in both recordings. |
| WEAK_MATCH | Check the sample rate, channel and time span. Expand the lag range only if a shared event may lie outside it. |
| AMBIGUOUS_LAG | Use a sharper, less repetitive sound. Exact ties are refused even with a zero margin threshold. |

A refusal has **ok=false**, **lag_samples=null**, a code, score and margin.
It gives no correction. A zero correlation is always weak. Invalid requests
return an input error instead. For numerical feature sequences, use **lag**
with its own scoring rules.

## Optional Windows worker

For headerless signed 16-bit little-endian mono data use relative **.pcm**
paths. The positional thresholds are required on this interface.

~~~powershell
bin\cuegraph-align.exe camera.pcm room.pcm 48000 2400 0.55 0.10
~~~

The worker returns exit 0 for a completed measurement including an
explicit refusal. Read **ok** before using any offset. Exit 2 indicates
an invalid invocation, input or execution error. The portable JSON
command returns exit 2 for any **ok=false**. Neither one modifies audio.
Use the portable interface for WAV containers.

### Reducing transform storage

For a reference excerpt of M samples and an observed track of N samples,
only starts 0 through N − M are valid. An N-point circular correlation
already agrees with linear correlation on that range. For a power of two
P just below N we can go further. Let d = N − P and require d < M ≤ P.
Only the last d windows wrap. For start s = P − M + u, the FFT used the
first u observed samples where the final u were needed. Correct the dot
product by adding

~~~text
sum over 0 <= i < u of (reference[M-u+i] - centre) * (observed[P+i] - observed[i])
~~~

The observed centre cancels. Integer corrections cost d(d+1)/2 products.
Both workers switch only if this is at most 4P. Otherwise they use the
next power of two or direct products for short searches. For 8,351 samples
and a lag radius of 800 this uses 8,192 bins and 12,720 extra products,
instead of 16,384 bins. The native transform's workspace falls from
524,288 bytes to 262,144. Input buffers and other process costs are extra.

[Direct dot tests](../qa/test_wrap.py) compare every valid offset on both
sides of the cutoff. [Native checks](../qa/test_native_align.py) also cover
reversed polarity, negligible variance and ties at the rejection boundaries.
Neither test adds points to the [recorded comparisons](results.md).

## 用在创作里

把相机录音放在 reference，现场录音放在 observed。截取同一时间范围，
让拍板声留在中间。若现场录音晚到 240 个采样，在 48 kHz 下就要把它往前移
5 毫秒。先看 ok，再用 shift_observed_samples，避免把方向反过来。
若开头和结尾测出的偏移不同，先核对两台设备的时钟和中途剪辑。
整轨只平移一次，无法同时消除两处不同的偏差。
