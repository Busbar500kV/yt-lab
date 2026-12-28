# Footage overlay benchmark handoff

Run on **busbar**, in a detached worktree of `Busbar500kV/yt-lab` at the exact
commit supplied with the task. Preserve local changes and keep the run
within that lab checkout. This handoff covers a private lab benchmark.

Read the [runbook](../../tools/footage-overlay-benchmark/README.md). Use the
normal yt-lab cleanup and run the smoke test. Then stage one four- to six-second
map reveal and one four- to six-second object-outline shot using authorized
local media. Use the same staged input for each matched pair, use the
default two threads, and run both pairs on an idle host. If suitable local
footage is unavailable, keep the smoke results and state which input is
missing.

Inspect the clean masters and each language's label placement and timing.
Return a compact table of both paired timings, the median added seconds
and percent, peak FFmpeg RSS, and English/Sinhala render times. Include
manual preparation time if measured, the visual findings, and local
paths to the masters, localized copies, and `report.json`. Keep the detailed
report and media in ignored runtime storage. Record results before making
any production proposal.
