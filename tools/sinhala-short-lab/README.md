# Sinhala episode lab

One private test for **සාමා අමර කතා**. Dub the selected Maya & Alex Short in spoken Sri Lankan Sinhala. Preserve the approved story and portrait picture timeline. Maya becomes **සාමා** and Alex becomes **අමර**. Build and mail from **busbar** using the existing Busbar Codex session. Read the English source from **busbar2** using the existing authorized read-only access.

## Verify and copy the selected English source

1. Use the exact Short identified in the yt-lab task. Capture or reuse its read-only snapshot from busbar2 with the source revision, original project record, release ID and full SHA-256. Review-ready, owner-approved or already-published source material can be used when Yasas selects that exact cut for a private lab test and the required files are available. Keep the source's actual state in the snapshot. Production dashboard approval and publication are outside this lab.
2. Pull the selected release's archived production manifest, the manifest-bound script and validated timeline, and the separate storyboard and conversation audio plan if they exist. Pull only the required picture/audio assets and their rights/source evidence. Use existing read-only SSH or SFTP/rsync. Use the artifact paths and digests in the pinned manifest and project record, including the work root referenced by the installed setup. Keep the original JSONs byte-for-byte. Keep sources and any supporting reference clips on busbar under ignored runtime.
3. Prefer the exact retained clean picture assembly. Otherwise use the matching production renderer in an isolated local copy on busbar to replay the validated timeline with the same bytes, positions, trims, duration, and frame clock. Remove the English captions and English show watermark before rendering the clean picture. Preserve source visuals and graphics. Review any English text integral to source footage or images. Keep the approved non-host audio (music, effects, and deliberate news/archive bites) in a separate timeline-aligned PCM WAV bed; use the retained music stem only if it accounts for the whole non-host soundtrack, or rebuild the bed locally from the original lanes. Do not reuse the English host mix. Inspect the approved cut against the clean picture for matching shot order/crops, identify any asset unavailable for authorized reuse, and verify that no English overlay is left behind by mistake. Report any unavoidable fallback before dubbing.
4. Use `runtime/sinhala-short-lab/<run-id>/source/` for the files below. The tool checks the production manifest's internal and record-bound hash and verifies the actual script and timeline file hashes. It maps script turns to the exact approved narration intervals and checks that the rendered English transcript matches the accepted script. If a real record uses a variant in its approved representation, build the smallest readback adapter on busbar and add a fixture for it. Do not hand-edit the English source records or reinterpret missing evidence.

| Name | Contents |
| --- | --- |
| `project.json` | Exact original Episode project record, including any null approval |
| `manifest.json` | Exact archived production manifest referenced by the selected release |
| `timeline.json` | Exact validated timeline referenced by the manifest |
| `script.json` | Exact accepted English dialogue referenced by the manifest |
| `picture.mp4` | Video-only clean portrait picture at the approved clock |
| `bed.wav` | Aligned non-host audio if the approved timeline uses music, effects or source speech |
| `storyboard.<ext>` | Exact separate storyboard when one exists, with the verified timeline always copied |
| `snapshot.json` | Full `source_commit`, exact `source_release_id` and `source_release_sha256`, `picture_mode` (`retained-clean-picture` or `replayed-approved-timeline`), `picture_sha256`, `bed_sha256` when present, and `storyboard_file` plus `storyboard_sha256` when present |

Store the trace from the retained picture or locally rebuilt cut to the approved visuals, any extra storyboard/audio-plan evidence, and the production state observed during the pull. Keep that trace private on busbar. Verify applicable rights for reuse in an owner-only trial.

## Run and review

Requires Linux on busbar, Python 3.11+, FFmpeg/ffprobe with H.264 and libass, fontconfig, Noto Sans Sinhala, and stage-specific lab provider and mail credentials. Check the host's normal cleanup and disk reserve before and after. Use a fresh test worktree on busbar if needed and preserve existing local work.

```sh
PYTHONPATH=tools/sinhala-short-lab python3 -m unittest discover -s tools/sinhala-short-lab/tests -v
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py preflight <run-id>
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py translate <run-id>
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py render <run-id> --azure-usd-per-million-characters <speech-rate>
```

- Use the existing owner-authorized busbar OpenAI API key in `OPENAI_API_KEY`. The Responses API pins `gpt-5.4-mini-2026-03-17`, structured output and `store:false`. It receives the approved dialogue, event roles, and timing only. Check usage and retained outputs locally. Translation and human-language review can run while the speech credential is being sourced.
- Use an existing authorized Azure Speech resource available to busbar. Set `AZURE_SPEECH_REGION` and `AZURE_SPEECH_KEY` locally. Confirm that both `si-LK-ThiliniNeural` and `si-LK-SameeraNeural` are offered by that resource via the Speech voice list. Use its current effective USD per-million-character price, recording the pricing basis and any free tier. Report missing credentials or unavailable voices if you cannot use existing authorized access.
- After translation, save `reviewed.json` from `draft.json` after checking each line side by side. Check dates, country names, quantities, facts, original sources, host names, and audience CTA. Prefer conversational Sinhala familiar in Sri Lanka. Keep the approved turn order and timings. Adjust inappropriate literal phrasing, date and proper-name pronunciation, and caption phrase breaks locally. Preserve the API draft and write a brief local review note. Do not make unmetered API calls for revisions.
- Render synthesizes a separate natural take per host turn and keeps archive voices in the copied bed. Each Sinhala subtitle phrase is timed within the corresponding actual voiced turn using approximate proportional timing. Listen and inspect those cue transitions. Adjust the Sinhala wording or phrase breaks if timing or legibility is poor. A line that would need more than 1.12× tempo stops the run. Revise only that line while preserving meaning, keep the same run and cached work, and retry. Count all completed takes, including retakes. Keep the original footage order and timing.
- Verify the whole build before delivery. Check Sinhala letters and ligatures at phone size and for fit/safe margins over the actual picture. Listen for natural pronunciation, correct voices, sync, balanced levels, and no English host bleed. Check title, opening, visual references, and closing against the approved cut. Record verified checks and the output digest locally in `review.json`. The status is `pass` only when `language`, `picture_alignment`, `captions_on_phone`, `audio`, and `tailnet_http` are all true. Include `output_sha256` and `private_url`.

## Local Sinhala speech when Azure is unavailable

Use CPU Piper in the existing busbar lab run. Keep the cache, voice files and
environment under ignored `runtime/`. Select a Python 3.11+ interpreter with
a wheel for the host. This installs one optional runtime dependency and
downloads two pinned ONNX voice models (about 127 MB combined) and their
configurations. Each weight file is checked against the publisher's SHA-256.
The reviewed text remains on busbar during synthesis.

```sh
venv=runtime/sinhala-short-lab/piper-env
python3 -m venv "$venv"
"$venv/bin/python" -m pip install 'piper-tts==1.9.2'
PYTHONPATH=src "$venv/bin/python" tools/sinhala-short-lab/run_lab.py audition <run-id> --speech-backend piper
PYTHONPATH=src "$venv/bin/python" tools/sinhala-short-lab/run_lab.py render <run-id> --speech-backend piper
```

The first audition produces a WAV for actual dialogue from each host. Add
`--audition-turn <event-id>` for the most representative question and the
most pronunciation-sensitive names, locations, or dates. සාමා uses
[Dilu](https://huggingface.co/chaturadilan/dilu-tts) and අමර uses
[UNICEF's Ashoka](https://huggingface.co/unicef/piper-si_LK-ashoka-medium).
Use familiar spoken Sri Lankan Sinhala and clear, natural question intonation
and pauses. Listen for stiff phrasing, mispronounced proper names, dropped
words, and whether both voices are easy to distinguish. Retake individual
lines locally after correcting wording while keeping the approved meaning.
The same audio takes are reused from audition to render when the text and
voice are unchanged. Use the existing exact picture and full-preview checks.

If the exact final voices pass listening review, record `natural_sinhala: true`
and a concrete `natural_sinhala_notes` finding in the hash-bound `review.json`.
If the lab cannot listen or has a voice quality concern, record the status
honestly. The authorized private email can deliver the technically verified
preview for owner listening, with the voice review status in the message. The locally rendered take
count, characters and synthesis time are tracked separately from paid API
requests. The cached OpenAI translation and its receipt stay in the same run.

## Private owner delivery and measured cost

Use the existing owner-accessible Tailscale Serve setup on busbar, or add a run-specific route without replacing other routes. Serve only the verified preview MP4 from a dedicated folder. Check the route, tailnet access, HTTPS MIME and playback byte ranges, and confirm that Funnel is disabled for the route. Keep the original episode, transcript receipts and keys outside the served directory. Use the resulting `https://busbar.<tailnet>.ts.net/<run-path>/sinhala-short.mp4` in `review.json` and the command below. Send once through authorized lab SMTP to the configured owner. Email includes the URL, captions, transcript, and incremental estimated API cost.

```sh
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py email <run-id> \
  --link '<verified private HTTPS link>' --mail-config '<owner-only lab SMTP JSON>' \
  --owner-config '<owner configuration JSON>'
```

`cost.json` totals actual provider-reported input, cached input, output and reasoning-token subset, and Azure synthesis characters (including completed retakes). Costs use documented OpenAI standard list rates and the Azure resource’s supplied rate. The sum estimates incremental API spend, excluding production’s existing English work, taxes and any unmetered cost. Compare with actual provider billing when available. Reconcile uncertain request or SMTP outcomes before retrying. Preserve per-run readback and receipts privately. Record only compact non-private test status, timings and cost in GitHub.

Provider references: [OpenAI model and rates](https://developers.openai.com/api/docs/models/gpt-5.4-mini), [Azure Sinhala voices](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support), [Azure REST speech](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-text-to-speech), [Azure text-to-speech billing units](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/text-to-speech), [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve).

## Test 2 — Radio adaptation of the same Short

The comparison uses the same English release, picture timeline and background
audio. The first private video, route, transcript and receipt remain where
they are. Create a second run from the first preview. Copy the source
snapshot and save the first preview's digest and link as comparison metadata.
The request cache, Sinhala materials, preview and send receipt belong to the new run.

```sh
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py fork <test-2-run> --baseline-run <test-1-run>
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py translate <test-2-run>
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py audition <test-2-run> --speech-backend eleven --audition-turn <question-id> --audition-turn <name-or-date-id>
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py render <test-2-run> --speech-backend eleven
```

A comparison run sends the complete timed English exchange to OpenAI
`gpt-6.3-astra` in one Responses request with [standing character and
direction notes](radio-direction.md). Review the Sinhala as one conversation.
Verify relationships between turns and keep the same events, speakers,
factual meaning, visual cues and closing invitation. The structured output
keeps the two hosts separate by speaker and turn ID. Tone markers and an
optional intentional interior break go to the speech API separately from
plain caption and transcript text. Update the local `reviewed.json` before
audition if any Sinhala slips into a literary or translated register.

### Voice selection and audition

- **Eleven v4** is the first choice for this test. Use an authorized
  `ELEVENLABS_API_KEY` on busbar and choose two distinct Sinhala-capable voices
  from the account's voice library. Set `ELEVENLABS_SAAMA_VOICE_ID` and
  `ELEVENLABS_AMARA_VOICE_ID`. Audition on this dialogue. For සාමා choose
  crisp articulation, a brighter tone and a natural question melody.
  For අමර choose clear, warm and relaxed explanation and ask for careful
  delivery of the difficult name and year. Use voices with rights for this
  private test and avoid custom surcharges unless the effective price is
  recorded. The wrapper uses the current official `eleven_v4` Create Speech
  route with `si` and surrounding turns for context.
- **Gemini 3.8 Flash TTS** is an alternative where busbar already has an
  authorized, billed Google Agent Platform project. Use
  `--speech-backend gemini` for audition and render, an existing gcloud
  application-default login, `GEMINI_TTS_PROJECT`, and distinct
  `GEMINI_SAAMA_VOICE` and `GEMINI_AMARA_VOICE` names. The wrapper uses
  Agent Platform `generateContent` and sends performance directions separately
  from the target transcript within the request.
- **Dialog / University of Moratuwa SinhalaVITS** is the local candidate to
  audition if expressive APIs are unavailable. The lab's original Piper
  Dilu/Ashoka pairing is the comparison baseline. For a local model
  comparison, pin weights, record the license and listen to the same actual
  Sinhala lines. Keep external credentials, model weights and samples out
  of Git. Report the best authorized candidate actually available on busbar.

Review the actual audio for sharpness without harshness, question intonation,
pauses within and between turns, pronunciation, omitted words, and sync.
Keep natural spaces within the frozen cut. Use the last recorded draft as
a comparison, not as a script template. If using an authorized audio-review
API, log its provider receipt and any separate cost. Disclose whether the
voice assessment was by ear, model-assisted, or reserved for the owner.

Finish to a separate owner-only Serve route. Confirm playback, picture and
audio duration, early and late dialogue, and caption fit before sending one
**Test 2** email through the existing email command. It can include both
links when both are on the same owner-only host. Share two or three
timestamps for the comparison. Meter Test 2 independently and include a
short comparison with Test 1's cost when known. Never replace or remove the
first preview's files, receipt, or route.

## Test 4 — Sinhala documentary

Use a fresh run with the selected English documentary's hash-bound source
bundle. Pin its exact release, manifest, script, picture, and validated
timeline using the same snapshot procedure. A documentary also needs the
actual UTF-8 storyboard and its digest. If the production shot plan is embedded
in a larger record, use its verified storyboard section and keep its provenance
with the source copy. Stage a clean 16:9 picture and a timeline-aligned non-host
soundtrack. The original host audio is a timing reference for the new speech.

The documentary is detected from the project record. The `translate` stage
sends the complete English dialogue and storyboard in one Responses request
with the [documentary system direction](documentary-direction.md). Review the
draft as a continuous Sinhala conversation before saving `reviewed.json`.
Check natural name use in both directions, the facts and references to the
picture, and the final spoken and captioned CTA. Fix individual timing
overruns locally while preserving meaning and the turn's visual cues.

Use the auditioned Gemini voice IDs in `GEMINI_SAAMA_VOICE` and
`GEMINI_AMARA_VOICE`. The documentary defaults to the Gemini Developer API
backend, `gemini-developer`. It accepts `GEMINI_API_KEY` or the path to an
authorized local key file in `GEMINI_TTS_KEY_FILE`. It uses Gemini 3.8 Flash
TTS, a separate WAV per turn, and a metered cache shared by audition and render.

```sh
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py preflight <run-id>
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py translate <run-id>
# Complete the local dialogue review and save reviewed.json before auditioning.
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py audition <run-id> --audition-turn <closing-host-turn-id>
PYTHONPATH=src python3 tools/sinhala-short-lab/run_lab.py render <run-id>
```

The output is `sinhala-documentary.mp4`. Verify the landscape captions on a
phone, the spoken and captioned CTA, intact archive speech where present, and
full-duration playback and seeking, including late dialogue. Use a dedicated
owner-only route ending in `/sinhala-documentary.mp4`. Add optional review
cues as `listening_timestamps` in the hash-bound `review.json`, then use the
existing `email` command. It sends one Test 4 documentary review email with
that link, the Sinhala SRT and transcript, and incremental estimated API usage.

[Gemini Developer API speech generation](https://aistudio.google.com/docs/speech-generation)

### Research references

[OpenAI GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra),
[Eleven v4 Sinhala support](https://elevenlabs.io/docs/overview/models),
[Eleven audio tags](https://elevenlabs.io/docs/help-center/product/core-capabilities/text-to-speech/how-do-audio-tags-work-with-eleven-v3-and-v4),
[Eleven voice search](https://elevenlabs.io/docs/api-reference/voices/voice-library/get-shared),
[Eleven pricing](https://elevenlabs.io/pricing/api),
[Gemini 3.8 Flash TTS](https://docs.cloud.google.com/gemini/platform/models/text-to-speech),
[Google pricing](https://cloud.google.com/model-garden/pricing),
[Dialog / University of Moratuwa release](https://dialog.lk/news/dialog-and-university-of-moratuwa-mobile-communications-research-lab-launch-sinhalavits?language=en).
