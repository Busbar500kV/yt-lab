# සාමා අමර කතා channel pilot · 0.2.0

Run this on **busbar**, in the existing Busbar Codex lab workflow. This pilot
covers destination setup, private YouTube upload, timed Sinhala captions,
a Sinhala SignalBrief Facebook Page draft, and schedule-to-release with a
verified YouTube-to-Facebook handoff. The read-only dashboard shows connected
identities, current channel counters, scheduled releases and per-episode
processing results. It uses its own local state, credentials, worker and
Tailscale route. Production integration is a future task.

## Setup and connection checks

Use Python 3.11+ on busbar. Preserve the existing lab work and Test 4 preview.

```bash
umask 077
mkdir -p runtime/sinhala-channel-lab
python3 -m venv runtime/sinhala-channel-lab/venv
runtime/sinhala-channel-lab/venv/bin/pip install -r tools/sinhala-channel-lab/requirements.txt
p=runtime/sinhala-channel-lab/venv/bin/python
PYTHONPATH=tools/sinhala-channel-lab "$p" -m unittest discover -s tools/sinhala-channel-lab/tests -v
```

Use an owner-only
`runtime/sinhala-channel-lab/config.json` with this shape and real values:

```json
{
  "youtube": {
    "channel_id": "UC_REPLACE_WITH_SINHALA_CHANNEL_ID",
    "handle": "@REPLACE_WITH_THE_EXACT_SINHALA_HANDLE",
    "token_file": "youtube-si-token.json"
  },
  "facebook": {
    "page_id": "REPLACE_WITH_SINHALA_PAGE_ID",
    "page_name": "REPLACE_WITH_THE_EXACT_PAGE_NAME",
    "graph_version": "v27.0",
    "page_token_file": "signalbrief-si-page-token.txt"
  }
}
```

- Resolve the YouTube channel's immutable `UC…` ID from the new channel's
  official settings or authenticated YouTube API. Use a Desktop OAuth client
  that the owner has authorized for this lab, with YouTube Data API enabled.
  Keep separate channel credentials even when both channels belong to the
  same Google account. Reuse an authorized Desktop OAuth client if appropriate,
  with a **new Sinhala-channel token file** and a fresh owner consent when
  a correct one is missing. Keep the client JSON and token owner-only. Do not
  copy or overwrite the Maya & Alex refresh token.
- With the Google-issued Desktop client JSON, run the following on busbar.
  Use an SSH local forward for port 8766 if opening consent on the owner's
  iPhone. The forwarded redirect must reach the busbar loopback listener.
  Yasas selects **සාමා අමර කතා** in Google's authorization flow. Keep any
  OAuth callback details private. The command checks both `channels.list(mine)`
  and `forHandle` before writing the refresh token. If the browser or account
  chooser makes this ambiguous, report the exact mismatch.

```bash
"$p" tools/sinhala-channel-lab/run.py authorize \
  --client runtime/sinhala-channel-lab/google-desktop-client.json --port 8766
```

- Resolve the Sinhala Facebook Page from the owner's SignalBrief setup. Use
  only the existing authorized Sinhala Page token or a newly granted token
  for that Page. Save the token locally with mode 0600. Facebook checks
  `/me` for the pinned ID and name. Select a supported Graph API version
  for the owner's app. The Page access token needs the Page publishing and
  read permissions for post creation and readback.
- Run `"$p" tools/sinhala-channel-lab/run.py check`. This tests both identities
  independently and updates the dashboard. Report missing credentials or
  capabilities precisely. A Facebook identity check does not prove that the
  token can publish. The unpublished draft tests that permission.

## First live test and private dashboard

Stage only a copy of the successful Test 4 MP4 and timed Sinhala SRT under
`runtime/sinhala-channel-lab/jobs/test4/`. Preserve the earlier review
video and its URL. Verify the staged MP4 SHA-256 against the successful
Test 4 build. Prepare `episode.json` in that job directory with fields
`title`, `description`, `category_id`, `made_for_kids`, `media`,
`captions`, `release_sha256` and `facebook_message`. Use the actual intended
Sinhala metadata and audience classification. The Facebook draft is
text-only in the test because it cannot promote a private YouTube link.
The scheduled public Page post promotes the verified public YouTube link
with the Sinhala text.

```bash
"$p" tools/sinhala-channel-lab/run.py queue test4 --facebook-draft
"$p" tools/sinhala-channel-lab/run.py tick
"$p" tools/sinhala-channel-lab/run.py status
"$p" tools/sinhala-channel-lab/run.py dashboard
```

Run the dashboard in a dedicated window in the existing busbar Codex
session. The backend only binds on 127.0.0.1:8796. Use an SSH local forward
or the existing owner-only Tailnet configuration. When using Tailscale,
inspect current Serve routes and confirm a unique `/saama-amara-lab` path
with owner-only access, no Funnel, and existing preview routes preserved.
If the existing host's access rules give broader access, use SSH forwarding.
Test successful retrieval before handing Yasas the private link.

Use `run.py watch` in a separate window during the test. Each cycle updates
both connections and advances jobs. It reuses remote readback after an
uncertain upload or caption insertion, and stops before repeating an
uncertain Facebook creation. Dashboard and publication processes use no
production token, project file, or service.

The first live pilot completes when the intended channel shows the exact
private video, the Sinhala track is serving, and SignalBrief shows the
same Sinhala text as an unpublished draft on the correct Page. No public
job exists at this point. Don't send private links or raw provider records
to GitHub. Report proof of identity, test results, privacy and the caption
state there. Provide the owner dashboard URL privately.

## Release test after owner selection

Use only when Yasas selects the exact private upload, time, and public
destinations. This is separate from a private canary. The busbar worker
records all three bindings before publication. For example:

```bash
"$p" tools/sinhala-channel-lab/run.py schedule test4 \
  --release-sha '<exact MP4 sha256>' --at '<ISO-8601 timestamp with UTC offset>' --facebook
```

Omit `--facebook` for a YouTube-only decision. `unschedule test4` withdraws
a schedule while it is still local. Continue `watch` through the scheduled
time. The worker publishes YouTube only when due and checks public
readback before creating the SignalBrief link post. It publishes no public
post if the video is still private. If a provider result is ambiguous,
inspect YouTube Studio or the Page and report the exact job and state before
considering a retry. This pilot doesn't remove content or change channel
settings.

References: [YouTube channel identity](https://developers.google.com/youtube/v3/docs/channels/list),
[private upload and subscriber notifications](https://developers.google.com/youtube/v3/docs/videos/insert),
[YouTube captions](https://developers.google.com/youtube/v3/docs/captions/insert),
[Google Desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app),
[Facebook Page feed](https://developers.facebook.com/docs/graph-api/reference/page/feed/),
[Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve).

## Public Test 4 on both platforms

The owner's public-test request authorizes promotion of the existing private
Test 4 upload and **one native documentary upload** to the pinned Sinhala
SignalBrief Facebook Page. The text-only Facebook draft remains as the
private canary record. Reuse the same job and private YouTube video ID.

Select a representative, rights-cleared frame from Test 4 and a short
Sinhala headline. Either stage a known 16:9 thumbnail in the job directory
and bind it, or generate the cover from the exact documentary with Noto Sans
Sinhala:

```bash
"$p" tools/sinhala-channel-lab/run.py thumbnail <existing-job> \
  --seconds <selected-frame-time> --headline '<short Sinhala title>' --filename cover.jpg
"$p" tools/sinhala-channel-lab/run.py tick
```

Inspect the cover at phone size. If using an existing inspected JPEG or PNG,
run the same thumbnail command with `--filename` and no frame options. The
worker attaches the verified cover while YouTube is still private, records
the thumbnail API response and checks readback. Check actual rendered
Sinhala, crop and title before scheduling. If the channel cannot set a custom
thumbnail yet, report that provider blocker and keep the upload private.

After the private state and cover both verify, schedule the authorized
public test for the next immediate local worker opportunity:

```bash
"$p" tools/sinhala-channel-lab/run.py schedule <existing-job> \
  --release-sha '<verified Test 4 SHA-256>' --at '<near-future timestamp with UTC offset>' \
  --facebook-native
```

Restart only the lab watcher on the reviewed code before scheduling and run it
through completion. It verifies public YouTube
playback eligibility first, then uploads the same MP4 to the Sinhala Page
and supplies the identical thumbnail at Facebook finish. It records
Facebook's upload offsets before advancing, preserves the video ID during
processing, and never initiates a fresh public creation to resolve an
uncertain finish. The original draft is preserved. Report the public URLs
only after public/ready readback on the exact destinations. Confirm the
YouTube thumbnail and Sinhala caption track, then check the native Facebook
video's published status, duration and cover on the Page. Record partial
success on exactly the provider that completed. No links to private
previews or secrets belong in GitHub.

[YouTube custom thumbnails](https://developers.google.com/youtube/data/reference/rest/v3/thumbnails/set) ·
[Meta native Page videos and thumbnail field](https://developers.facebook.com/docs/graph-api/reference/page/videos/).
