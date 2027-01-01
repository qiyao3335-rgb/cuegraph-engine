# Composite PNG layers or raw RGBA8

## Place PNGs and inspect individual pixels

From the common parent of the input files, run a JSON job through the
portable **cuegraph.pyz**. The first layer determines the canvas. Overlay
coordinates start at the top left. Negative positions are clipped.

~~~json
{
  "op": "over",
  "layers": ["background.png", {"src":"mark.png", "at":[24,16], "opacity8":192}],
  "mode": "linear-srgb",
  "probe": [[24,16],[25,16]]
}
~~~

**python -I -B bin/cuegraph.pyz run job.json** returns dimensions, a
SHA-256 digest of the complete straight RGBA result and **probe_rgba** in
request order. The preview writes nothing. To save an authorized edit, add
**"out":"preview.png"** to the job, supply an unused relative file name and
append **--write** to the command. Compare **rgba_sha256** across runs.
The output contains display pixels and an sRGB declaration. It omits
ancillary text and original metadata.

- **stored** is the default. It rounds source alpha × opacity8 / 255
  before each overlay and uses the exact integer rule below.
- **linear-srgb** decodes the [sRGB transfer curve](https://www.w3.org/TR/css-color-4/#predefined-sRGB),
  integrates coverage in linear light, then encodes and rounds once per
  finished pixel. It does not apply a transfer function to alpha. White
  with alpha 128 over opaque black yields 188 here, versus 128 in stored
  values. With zero true coverage the base's hidden colour is retained.
  Very small nonzero coverage can still round to zero output alpha.
- The reader accepts non-interlaced RGB8 or RGBA8 [PNG](https://www.w3.org/TR/png-3/)
  using filters 0–4, with sRGB or untagged samples assumed sRGB.
  It rejects palette and grayscale data, colour keys, APNG, EXIF, ICC,
  incompatible gamma and primaries, unsupported critical chunks and bad
  CRCs. Use a colour-managed conversion first for other inputs.
- Supply 2–16 layers, an integer opacity8 in 0–255 and at most 64 in-bounds
  probe coordinates. Each file is limited to 48 MiB and 8,388,608 pixels,
  each dimension to 16,384 and all layers together to 33,554,432 pixels.
  Previews process scanlines even for invisible inputs. Saving also
  requires memory for the encoded output.

The portable checks use **python -B -m unittest qa.test_plates**. An
additional [Pillow and NumPy check](../qa/probe_png.py) exercises 11
synthetic stacks. Each mode reproduced its own reference on 336,432 pixels
and 176 probes with zero RGB or alpha error. These tests include offsets,
clipping, opacity and actual PNG readback. They do not contribute to the
raw throughput results below.

## Raw input on Windows

Use the optional Windows x64 worker when all layers share one canvas and
already contain straight (unassociated) RGBA bytes. Supply the base first,
then one or more overlays from back to front. The last layer is on top.

```powershell
.\bin\cuegraph-over.exe 1920 1080 out.rgba base.rgba ink.rgba badge.rgba
```

The first two arguments are width and height in pixels. Each input and the
new output has exactly `width * height * 4` bytes, in row order, with no
header, row padding or trailer. Bytes within a pixel are red, green, blue
and alpha. In this example each file occupies 8,294,400 bytes. Rows and
columns align by index. The tool does no resizing or placement.

**Use stored channel values.** The arithmetic operates directly on the
provided bytes. There is no transfer function, colour profile processing,
PNG decoding or premultiplication step. Feeding in premultiplied RGB would
apply the coverage twice. Convert inputs to straight RGBA8 first.

## Files and result

Run inside a trusted project folder. Give relative `.rgba` paths, including
any existing subdirectories. Spaces and Unicode names are supported. Path
traversal, absolute paths, device names, alternate data streams and reparse
points are rejected. The positive integer dimensions must fit a single
Windows file write, at most 1,073,741,823 pixels. Available memory and
filesystem limits can be lower.

The worker maps inputs read-only, reserves one full output buffer and
composites into it. It writes a new temporary file beside the destination
and renames it only after the complete write. Choose a fresh output name
for every run. An existing file, including an input, is never replaced.

Exit code 0 accompanies a single JSON line. A typical result is

```json
{"ok":true,"op":"over","width":1920,"height":1080,"layers":3,"bytes":8294400,"kernel":"avx2"}
```

`layers` counts the base. `kernel` identifies the selected implementation.
Failure returns exit code 2 and a JSON object with `ok=false` and a `code`.

| Code | What to check |
| --- | --- |
| `OVER_ARGS`, `DIMENSIONS` | Supply width, height, a destination, a base and at least one overlay. |
| `LOCAL_INPUT`, `LOCAL_OUTPUT` | Check the project folder, extension, relative path and existing input files. |
| `RGBA_INPUT` | Check read access and the exact raw byte length of each input. |
| `OUTPUT_EXISTS` | Choose an unused name. |
| `STAGE_OPEN`, `OUTPUT_WRITE`, `OUTPUT_CLOSE`, `PUBLISH_FAILED` | Check permissions, available space and destination conflicts. |
| `STAGE_CLEANUP` | A failed write left a temporary file with a `.part` suffix. |

## Exact rounding

For each overlay let `As` and `Ad` be source and destination alpha bytes.
Compute the source weight `s = 255 * As`, the destination weight
`d = Ad * (255 - As)`, and their sum `w = s + d`. Apply the following to
each pixel before taking the next layer.

* Alpha is `floor((w + 127) / 255)`.
* For each colour channel, use `floor((s * Cs + d * Cd + floor(w / 2)) / w)`
  when `w > 0`. Halfway values round up.
* When both alphas are zero, retain the destination's hidden RGB and zero
  alpha. An empty overlay always leaves its destination intact.

For example, putting `[1,254,101,30]` over `[0,255,98,34]` gives both
colours weight 7,650. The result is `[1,255,100,60]`. Rounding once at
the end of a long stack can produce a different result.

## Implementation and verification

The GCC build selects AVX2 at runtime on compatible processors. The
scalar fallback also handles fewer than eight remaining pixels. A TinyCC
build uses the scalar implementation throughout. Transparent runs, opaque
overlays and opaque bases have simpler paths. Deeper stacks pass through
2,048-pixel tiles in layer order.

The AVX2 path uses binary32 division for the general RGB quotient only.
All integer operands are exactly representable. The biased numerator is
at most 16,613,887 and the divisor is at most 65,025. The quotient is
below 256. A non-integral value is at least `1 / 65025` away from an
integer, wider than one binary32 spacing in this range. Correctly rounded
division followed by truncation therefore recovers the integer quotient.
Build with the supplied flags and keep fast-math disabled.

After building, run `python -B -m unittest qa.test_over`. The tests exercise
all 65,536 alpha pairs, exact halfway rounding, hidden colour, odd lengths,
multiple tiles and rejected file operations. They only use synthetic data.

For a resident measurement append `--warm` to the command. The worker
prepares input views once and recomputes all pixels from the original base
on every call. It consumes the first red byte of each fresh result. The
single JSON record adds `loops` per block and nine `warm_ns` block means in
nanoseconds per complete stack. The final file is written once, outside
these blocks. Mapped reads can have different logical I/O counters from
ordinary reads. See the [benchmark protocol](benchmark.md) for the separate
one-call measurements and the [independent integer oracle](../bench/check_over.py)
for the pixel checks.
