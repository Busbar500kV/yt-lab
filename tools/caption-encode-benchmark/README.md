# Caption encode benchmark 0.1.0

Measure one optional change after an episode cut is locked. Both arms receive
the same ordered normalized scene plates, finished PCM mix, exact adaptive ASS
captions, frame rate, and authored frame count. A control run assembles picture,
muxes the mix, then burns in captions. The fused run applies the same continuous
frame clock and libass burn-in before the final H.264 encode. It removes the
intermediate picture encode and uncaptioned mux. Both final encoders use x264
`slow` at CRF 17 with the same delivery settings. Frame pixels can differ because
the fused arm removes a lossy generation.

This experiment measures only finishing time. Scene rendering, clip sourcing,
research, writing, host performances, editing, and QA are upstream controls.
The harness matches the reviewed two-pass finishing sequence for inputs that
already carry their watermark in the scene plates and have no separate caption
watermark overlay. It does not launch the production Episode workflow.

## Run on the test host

Use Python 3.10+ and FFmpeg with libx264 and libass. Run the self-contained smoke
test before reading any episode data.

```bash
python3 -m unittest discover -s tools/caption-encode-benchmark/tests -v
```

For a real comparison, freeze one freshly authored cut in the lab workflow.
Use rights-cleared online footage, the approved script and audio, and the same
placements, captions, and watermark for both renders. Supply the original
silent scene plates in timeline order, clipped to the authored boundaries, plus
the mixed WAV *before* its final AAC encode and the compiled adaptive ASS. Use
the cut's exact frame rate and total frame count. Put the inputs under ignored
`runtime/`, with any private authorization handled outside this repository.

```bash
python3 tools/caption-encode-benchmark/bench.py \
  --scene runtime/your-cut/0001.mp4 \
  --scene runtime/your-cut/0002.mp4 \
  --mix runtime/your-cut/mix.wav --captions runtime/your-cut/captions.ass \
  --fps 24 --frames 48 --out runtime/caption-encode-benchmark/run-01
```

The command uses an example two-second cut. Repeat `--scene` for each plate.
For the second run use a fresh output directory and `--fused-first`. Use the
same checkout, FFmpeg build, fonts, inputs, and host load for both repetitions.
Record both trials separately. Keep cache state and any background work visible
when interpreting a speed difference.

Each run leaves two local `review.mp4` files and `report.json`. The report has
per-stage timings, file sizes, output hashes, an exact decoded PCM comparison,
frame counts, start times, and video SSIM relative to the control. A structural
pass is required for comparison. SSIM is descriptive and does not establish
visual equivalence. Inspect both versions on a phone-sized display, especially
caption changes, cuts, motion, faces, framing, watermark, and the ending CTA.
Use neutral playback labels and reveal the arm identities after scoring.
Provide the owner a compact timing and quality summary only. Keep the masters,
copied inputs, private state, and credentials out of Git. This tool has no
publication, production service, or email path.
