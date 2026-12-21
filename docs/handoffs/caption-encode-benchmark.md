# Caption encode benchmark handoff

Run only on the designated test host from the exact lab commit in the task
assignment. Use a fresh checkout or worktree and preserve local work. Run the
smoke test in the [tool runbook](../../tools/caption-encode-benchmark/README.md).

The full comparison requires one approved frozen lab cut with scene plates,
finished PCM mix, and compiled adaptive ASS captions. If those inputs are
unavailable, report the exact missing items after the smoke test. Preserve all
timing and quality results for the two arms without declaring an end-to-end or
production speedup. This handoff authorizes lab testing only.

For the small Python/Rust matrix, use the [matrix runbook](../../tools/caption-encode-benchmark/README.md#small-pythonrust-matrix).
Use the synthetic portrait smoke and one short historical landscape excerpt.
Read the actual host's memory, CPU affinity, load and GPU availability locally,
then keep the report on timing, quality and any run blockers. Use one arm at a
time and the same installed `libx264` delivery settings in every arm. Detailed
system inventory, media, and raw reports stay local. Report paired timings and
the frame, audio and picture checks after both orders finish.
