# Footage overlay benchmark 0.1.0

A busbar-only experiment for two short explanatory shots placed during
storyboarding. One shot reveals a shaded area and a route on real satellite or
map imagery. The other follows a real object using manually marked polygon
keyframes. Python writes vector and timing instructions. FFmpeg/libass draws
them over the footage and encodes the clips. Each scene has a text-free master
and English and Sinhala review copies with independent label cues. No service
credentials or paid generation are required.

## Prepare the trial

Requirements are Linux, Python 3.10+, FFmpeg with libass and libx264, ffprobe,
fontconfig, DejaVu Sans, Noto Sans Sinhala, and 2 GiB of free space under runtime.
From the lab checkout, use its configured feature-highlighter environment and
run the normal cleanup before and after the render. The smoke test uses short
synthetic video for structural checks.

```bash
YT_LAB_PYTHON="${YT_LAB_PYTHON:-.venv/bin/python}"
PYTHONPATH=src "$YT_LAB_PYTHON" -m feature_highlighter cleanup --dry-run
PYTHONPATH=src "$YT_LAB_PYTHON" -m feature_highlighter cleanup
python3 -m unittest discover -s tools/footage-overlay-benchmark/tests -v
```

In a detached worktree, set `YT_LAB_PYTHON` to the existing lab environment's
absolute Python path.

Choose two authorized, locally available shots from one lab storyline. Write
one sentence per shot describing the narration cue and what the viewer should
understand. Place an overlay in the opening ten seconds if it answers a
question raised there. Choose four to six seconds of label-free map or satellite imagery
and four to six seconds of a visible object moving relative to the frame.
Use a local video plate for each scene. An authorized still satellite view may
be staged as a short video plate. Keep required source credit in the episode
credits or an appropriate separate attribution layer if the source permits it.

Keep the inputs and the edited spec below ignored runtime storage. Copy and
adapt [the example spec](fixtures/example.json). Its graphics and labels are
illustrative and must be authored against the actual source.

```bash
mkdir -p runtime/footage-overlay-benchmark/inputs-01
cp tools/footage-overlay-benchmark/fixtures/example.json \
  runtime/footage-overlay-benchmark/inputs-01/spec.json
```

- Use even dimensions up to 1920×1080 or 1080×1920. The render uses the input
  dimensions and the requested frame rate, with two encoding/filter threads
  by default.
- Sources in the spec are relative to its directory. The optional `start`
  is a seek offset in the source in seconds. `seconds` is the clip duration
  and must correspond to a whole number of output frames.
- Coordinates are normalized in displayed frame space, with origin at the
  top left. For the outline, mark frames 0 and the last frame and add
  intermediate points as needed when motion changes. Preserve vertex order.
  Frames are zero-based at the requested output rate.
- Trace the map shade and the route using verified landmarks or geometry.
  Optional six-digit RGB colors control the shade, route and outline.
  Set each language's label interval to the corresponding narration cue.

## Measure

```bash
python3 tools/footage-overlay-benchmark/bench.py \
  --spec runtime/footage-overlay-benchmark/inputs-01/spec.json \
  --out runtime/footage-overlay-benchmark/run-01 --fps 30 --threads 2
PYTHONPATH=src "$YT_LAB_PYTHON" -m feature_highlighter cleanup
```

For each scene, the two sequential baseline/clean pairs reverse render order
and use one staged source and one H.264 profile. Baseline footage has no new
graphics. The clean arm adds only the vector overlay. The localized copies add
their own label layer from the same frozen source and graphics instructions,
so they incur a single encode per copy. Their timings are logged separately.
The two scenes need not share a resolution. Compare each overlay only with its
own baseline.

The run prints one row per render and saves both paired wall-time deltas in
seconds and percent, per-process peak RSS and CPU times, then the localized
render costs, setup and validation times, frame counts and settings in
`report.json`. Source selection, manual geometry authoring, and staging are
outside the timed pairs. Note their elapsed time separately. The peak RSS is
for the measured FFmpeg process. The script also records initial/final host
load and checks every output's frame count, dimensions, clock, and codec.

Review the clean master's geometry against the source across the whole shot.
Check that routes and shading are plausible, the outline follows the object,
English and Sinhala labels are readable and cued correctly, and the clean
master has no language-specific text. Keep both paired results visible.
Treat a reversal or a small timing spread as inconclusive. The measurement
estimates the overhead of these optional shots on busbar, independent of
full-episode render time.

Each scene leaves `clean-1.mp4` as its reusable master, both baseline and clean
trial files, plus `en.mp4`, `si.mp4` and the editable ASS layers. Keep footage,
renders, and detailed local results below ignored `runtime/`.
