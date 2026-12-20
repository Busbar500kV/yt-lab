---
name: caption-encode-benchmark
description: Compare two finishing paths for the same frozen episode cut on a test host.
---

Use `tools/caption-encode-benchmark/README.md` as the runbook. Freeze the scene
plates, approved PCM mix, adaptive captions, watermark, and frame clock before
running either arm. Run the smoke test and two paired measurements in opposite
orders. Verify the structural results and prepare blinded playback for owner
review. Keep runtime media and private details out of Git.
