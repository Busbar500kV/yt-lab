import base64
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from array import array
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from expressive import GeminiDeveloperSpeech, build_payload
from providers import cached_call, cost, translation_payload, validate_translation
from run_lab import check_font, check_translation, deliver, fork_run, pcm, render
from source import canonical_digest, digest, load_bundle, read, write


class SinhalaLabTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_counts_api_usage_once_and_uses_separate_character_rate(self):
        provider = lambda: (b"response", {
            "provider": "openai", "model": "gpt-5.4-mini-2026-03-17",
            "usage": {"input_tokens": 1200, "output_tokens": 600,
                      "input_tokens_details": {"cached_tokens": 200},
                      "output_tokens_details": {"reasoning_tokens": 30}},
        })
        cached_call(self.root, "translate", "fixed", ".response", provider)
        cached_call(self.root, "translate", "fixed", ".response", lambda: self.fail("Repeated translation"))
        text_only = cost(self.root, None)
        self.assertEqual(text_only["total_estimated_usd"], "0.003465")
        self.assertIsNone(text_only["azure_usd_per_million_characters"])
        cached_call(self.root, "speech", "fixed", ".wav", lambda: (b"pcm", {
            "provider": "azure", "characters": 4000,
        }))
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            def fail():
                raise RuntimeError("ambiguous")
            cached_call(self.root, "speech-unknown", "fixed", ".wav", fail)
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            cached_call(self.root, "speech-unknown", "fixed", ".wav", lambda: self.fail("Uncertain repeated call"))
        outcome = cost(self.root, Decimal("16"))
        self.assertEqual(outcome["unmetered_requests"], 1)
        self.assertEqual(outcome["reasoning_tokens"], 30)
        self.assertEqual(Decimal(outcome["total_estimated_usd"]), Decimal("0.067465"))
        cached_call(self.root, "piper-001", "fixed", ".wav", lambda: (b"pcm", {
            "provider": "piper", "characters": 120, "synthesis_seconds": 0.4,
        }), local=True)
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            cached_call(self.root, "piper-002", "fixed", ".wav", fail, local=True)
        cached_call(self.root, "piper-002", "fixed", ".wav", lambda: (b"pcm", {
            "provider": "piper", "characters": 80, "synthesis_seconds": 0.3,
        }), local=True)
        mixed = cost(self.root, Decimal("16"))
        self.assertEqual(mixed["local_speech_characters"], 200)
        self.assertEqual(mixed["local_speech_takes"], 2)
        self.assertEqual(mixed["request_count"], outcome["request_count"])
        self.assertEqual(mixed["total_estimated_usd"], outcome["total_estimated_usd"])

    def test_translation_rejects_changed_turn_order(self):
        original = [{"id": "alex"}, {"id": "maya"}]
        with self.assertRaisesRegex(ValueError, "order"):
            validate_translation(original, {"events": [
                {"id": "maya", "phrases": ["ඒ මොකද?"]}, {"id": "alex", "phrases": ["අද කතාව මෙන්න."]},
            ]})

    def test_owner_preview_email_without_listening_signoff_sends_only_once(self):
        link = "https://busbar.test.ts.net/lab/sinhala-short.mp4"
        for name in ("sinhala-short.mp4", "sinhala.srt", "sinhala-transcript.txt"):
            (self.root / name).write_text("fixture", encoding="utf-8")
        output_sha = digest(self.root / "sinhala-short.mp4")
        write(self.root / "build.json", {
            "version": "0.1.2", "speech_backend": "piper", "output_sha256": output_sha,
            "caption_sha256": digest(self.root / "sinhala.srt"),
            "transcript_sha256": digest(self.root / "sinhala-transcript.txt"),
            "source": {"video_id": "fixture-short", "release_id": "rc-001"},
        })
        write(self.root / "review.json", {
            "status": "pass", "output_sha256": output_sha, "private_url": link,
            **dict.fromkeys(("language", "picture_alignment", "captions_on_phone", "audio", "tailnet_http"), True),
            "natural_sinhala_notes": "The lab cannot listen to the preview.",
        })
        write(self.root / "cost.json", {
            "unmetered_requests": 0, "input_tokens": 10, "cached_input_tokens": 0,
            "output_tokens": 20, "speech_characters": 0, "total_estimated_usd": "0.01",
        })
        config = self.root / "mail-config.json"
        write(config, {"from_addr": "lab@example.test"})
        config.chmod(0o600)
        sent = []

        def send(message, config):
            sent.append(message)
            return {"accepted": True}

        mail = SimpleNamespace(SMTPTransport=lambda: SimpleNamespace(send=send),
                               resolve_owner_recipient=lambda _: "owner@example.test")
        with patch.dict(sys.modules, {"feature_highlighter.mail": mail}):
            self.assertEqual(deliver(self.root, link, config, config)["status"], "accepted")
            self.assertEqual(deliver(self.root, link, config, config)["status"], "accepted")
        self.assertEqual(len(sent), 1)
        body = sent[0].get_body().get_content()
        self.assertIn("Voice naturalness is for your listening review", body)
        self.assertNotIn("listening check passed", body)

    def test_radio_pass_binds_speakers_and_uses_full_context_and_separate_performance_tags(self):
        source = [{"id": "a", "speaker": "maya", "english": "What happened next?"},
                  {"id": "b", "speaker": "alex", "english": "Here is what happened."}]
        payload = translation_payload(source, radio=True)
        self.assertEqual(json.loads(payload["input"])["complete_conversation"], source)
        self.assertEqual(payload["model"], "gpt-6.3-astra")
        self.assertIn("සාමා (Maya)", payload["instructions"])
        self.assertIn("අමර (Alex)", payload["instructions"])
        rows = [
            {"id": "a", "speaker": "maya", "phrases": ["ඊට පස්සේ", "මොකද වුණේ?"],
             "delivery": "curious", "pause_after": [1]},
            {"id": "b", "speaker": "alex", "phrases": ["සිද්ධ වුණේ මෙහෙමයි."],
             "delivery": "warm", "pause_after": []},
        ]
        self.assertEqual(validate_translation(source, {"events": rows}, radio=True), rows)
        speech = build_payload(rows, 1)
        self.assertEqual(speech["text"], "[curious] ඊට පස්සේ [pause] මොකද වුණේ?")
        self.assertEqual(speech["next_text"], "සිද්ධ වුණේ මෙහෙමයි.")
        self.assertEqual(speech["language_code"], "si")
        self.assertNotIn("[pause]", " ".join(rows[0]["phrases"]))
        rows[0]["speaker"] = "alex"
        with self.assertRaisesRegex(ValueError, "speaker"):
            validate_translation(source, {"events": rows}, radio=True)

    def test_radio_cost_charges_the_reported_speech_usage_and_astra_rates(self):
        for name, receipt in {
            "astra": {"provider": "openai", "model": "gpt-6.3-astra",
                      "usage": {"input_tokens": 1000, "output_tokens": 500}},
            "eleven": {"provider": "eleven", "billable_characters": 1000},
            "gemini": {"provider": "gemini", "input_tokens": 1000, "output_audio_tokens": 2000,
                       "utc_date": "2026-12-23"},
        }.items():
            write(self.root / f"{name}.json", {"status": "completed", **receipt})
        outcome = cost(self.root, None)
        self.assertEqual(Decimal(outcome["total_estimated_usd"]), Decimal("0.1265"))
        self.assertEqual(outcome["eleven_billable_characters"], 1000)
        self.assertEqual(outcome["gemini_output_audio_tokens"], 2000)

    def test_documentary_context_name_address_and_closing_cta(self):
        source = [{"id": "q", "speaker": "maya", "english": "How would it work?"},
                  {"id": "a", "speaker": "alex", "english": "It is still a proposal."}]
        storyboard = "00:03 The map shows the two countries."
        payload = translation_payload(source, storyboard=storyboard)
        self.assertEqual(json.loads(payload["input"]), {
            "complete_conversation": source, "english_storyboard": storyboard})
        self.assertIn("address the other by their spoken name", payload["instructions"])
        self.assertIn("culturally relevant", payload["instructions"])
        self.assertIn("audible Sinhala call to action", payload["instructions"])
        rows = [
            {"id": "q", "speaker": "maya", "phrases": ["අමර, මේක වැඩ කරන්නේ කොහොමද?"],
             "delivery": "curious", "pause_after": []},
            {"id": "a", "speaker": "alex", "phrases": ["සාමා, මේක තාම යෝජනාවක්.",
                "සාමා අමර කතා ෆොලෝ කරන්න."], "delivery": "warm", "pause_after": [1]},
        ]
        self.assertEqual(validate_translation(source, {"events": rows}, documentary=True), rows)
        rows[1]["phrases"][1] = "අපි ආයෙත් හමුවෙමු."
        with self.assertRaisesRegex(ValueError, "CTA"):
            validate_translation(source, {"events": rows}, documentary=True)
        rows[0]["phrases"][0] = "මේක වැඩ කරන්නේ කොහොමද?"
        with self.assertRaisesRegex(ValueError, "address"):
            validate_translation(source, {"events": rows}, documentary=True)

    def test_gemini_developer_synthesis_caches_audio_and_usage(self):
        turns = [{"speaker": "maya", "phrases": ["අමර, පොඩ්ඩක් ඉන්න.", "ඊට පස්සේ මොකද වුණේ?"],
                  "delivery": "curious", "pause_after": [1]}]
        mock_wave = self.root / "take.wav"
        with wave.open(str(mock_wave), "wb") as stream:
            stream.setparams((1, 2, 24000, 0, "NONE", ""))
            stream.writeframes(b"\x01\x00" * 4800)
        response = {"status": "completed", "id": "speech-fixture",
                    "steps": [{"type": "model_output", "content": [
                        {"type": "audio", "mime_type": "audio/wav",
                         "data": base64.b64encode(mock_wave.read_bytes()).decode()}]}],
                    "usage": {"total_input_tokens": 75, "total_output_tokens": 20}}
        settings = {"GEMINI_API_KEY": "test-key", "GEMINI_SAAMA_VOICE": "Kore", "GEMINI_AMARA_VOICE": "Puck"}
        cache = self.root / "requests"
        with patch.dict("os.environ", settings), patch(
            "expressive.request_with_headers", return_value=(json.dumps(response).encode(), {}),
        ) as request:
            speech = GeminiDeveloperSpeech(turns)
            args = (cache, 1, "maya", " ".join(turns[0]["phrases"]))
            self.assertEqual(speech(*args).read_bytes(), mock_wave.read_bytes())
            speech(*args)
        request.assert_called_once()
        url, body, headers = request.call_args.args
        self.assertEqual(url, "https://generativelanguage.googleapis.com/v1beta/interactions")
        self.assertEqual(headers["x-goog-api-key"], "test-key")
        payload = json.loads(body)
        self.assertFalse(payload["store"])
        self.assertEqual(payload["generation_config"]["speech_config"], [{"voice": "Kore"}])
        self.assertIn("<short pause>", payload["input"][0]["content"][0]["text"])
        self.assertEqual(cost(cache, None)["gemini_output_audio_tokens"], 20)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("fc-list"), "needs FFmpeg and fontconfig")
    def test_documentary_render_and_single_review_email(self):
        try:
            check_font()
        except RuntimeError as exc:
            self.skipTest(str(exc))
        bundle = self.root / "source"
        bundle.mkdir()
        picture = bundle / "picture.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=320x180:r=24:d=7",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(picture)], check=True)
        write(bundle / "script.json", {"segments": [
            {"id": "q", "character_id": "maya", "text": "What is it?"},
            {"id": "a", "character_id": "alex", "text": "Here is the answer."}]})
        write(bundle / "timeline.json", {"format": {"duration_seconds": 7}, "audio": {"narration_segments": [
            {"segment_id": "n-q", "start_seconds": .2, "end_seconds": 1.5, "transcript": "What is it?"},
            {"segment_id": "n-a", "start_seconds": 5.5, "end_seconds": 6.9, "transcript": "Here is the answer."},
        ]}})
        manifest = {"production_timeline": {"sha256": digest(bundle / "timeline.json")},
                    "conversation_production": {"script": {"sha256": digest(bundle / "script.json")}}}
        manifest["manifest_sha256"] = canonical_digest(manifest)
        write(bundle / "manifest.json", manifest)
        write(bundle / "project.json", {
            "video_id": "fixture-documentary", "approval": None,
            "production_contract": {"format": {"production_format": "documentary"}},
            "releases": [{"release_id": "rc-001", "sha256": "b" * 64,
                          "production_manifest": {"sha256": manifest["manifest_sha256"]}}],
        })
        (bundle / "storyboard.md").write_text("An opening map and a closing street scene.\n", encoding="utf-8")
        snapshot = {"source_commit": "a" * 40, "source_release_id": "rc-001", "source_release_sha256": "b" * 64,
                    "picture_mode": "retained-clean-picture", "picture_sha256": digest(picture)}
        write(bundle / "snapshot.json", snapshot)
        with self.assertRaisesRegex(ValueError, "storyboard"):
            load_bundle(bundle)
        snapshot.update(storyboard_file="storyboard.md", storyboard_sha256=digest(bundle / "storyboard.md"))
        write(bundle / "snapshot.json", snapshot)
        source = load_bundle(bundle)
        self.assertEqual(source["production_format"], "documentary")
        reviewed = self.root / "reviewed.json"
        write(reviewed, {"events": [
            {"id": "q", "speaker": "maya", "phrases": ["අමර, මේ මොකක්ද?"], "delivery": "curious", "pause_after": []},
            {"id": "a", "speaker": "alex", "phrases": ["සාමා, සාමා අමර කතා ෆොලෝ කරන්න."],
             "delivery": "warm", "pause_after": []},
        ]})
        mock_wave = self.root / "take.wav"
        with wave.open(str(mock_wave), "wb") as stream:
            stream.setparams((1, 2, 24000, 0, "NONE", ""))
            stream.writeframes(array("h", (round(6000 * math.sin(i * .115)) for i in range(12000))).tobytes())
        render(bundle, self.root, source, check_translation(source, reviewed),
               speech=lambda *_: mock_wave, backend="gemini-developer")
        preview = self.root / "sinhala-documentary.mp4"
        video_audio = array("h", pcm(preview))
        self.assertGreater(max(map(abs, video_audio[268800:285000])), 100)
        self.assertIn("PlayResX: 1920", (self.root / "sinhala.ass").read_text(encoding="utf-8"))
        self.assertIn("සාමා අමර කතා ෆොලෝ කරන්න", (self.root / "sinhala.srt").read_text(encoding="utf-8"))
        link = "https://busbar.test.ts.net/test4/sinhala-documentary.mp4"
        write(self.root / "review.json", {
            "status": "pass", "output_sha256": digest(preview), "private_url": link,
            **dict.fromkeys(("language", "picture_alignment", "captions_on_phone", "audio", "tailnet_http"), True),
            "listening_timestamps": "0:05 closing call to action",
        })
        write(self.root / "cost.json", cost(self.root / "requests", None))
        config = self.root / "mail-config.json"
        write(config, {"from_addr": "lab@example.test"})
        config.chmod(0o600)
        sent = []
        mail = SimpleNamespace(SMTPTransport=lambda: SimpleNamespace(send=lambda message, _: sent.append(message) or {}),
                               resolve_owner_recipient=lambda _: "owner@example.test")
        with patch.dict(sys.modules, {"feature_highlighter.mail": mail}):
            self.assertEqual(deliver(self.root, link, config, config)["status"], "accepted")
            self.assertEqual(deliver(self.root, link, config, config)["status"], "accepted")
        self.assertEqual(len(sent), 1)
        self.assertIn("Documentary Test 4 (Gemini)", str(sent[0]["Subject"]))
        self.assertIn("0:05 closing call to action", sent[0].get_body().get_content())
        self.assertEqual([a.get_filename() for a in sent[0].iter_attachments()], ["sinhala.srt", "sinhala-transcript.txt"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("fc-list"), "needs FFmpeg and fontconfig")
    def test_approved_portrait_dub_and_caption_render_with_no_paid_calls(self):
        try:
            check_font()
        except RuntimeError as exc:
            self.skipTest(str(exc))
        bundle = self.root / "source"
        bundle.mkdir()
        picture = bundle / "picture.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=180x320:r=24:d=7",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(picture)], check=True)
        script = {"segments": [{"id": "turn1", "character_id": "alex", "text": "It starts here."},
                               {"id": "turn2", "character_id": "maya", "text": "Why here?"}]}
        timeline = {"format": {"duration_seconds": 7}, "audio": {"narration_segments": [
            {"segment_id": "n-turn1", "start_seconds": .15, "end_seconds": 1.3, "transcript": "It starts here."},
            {"segment_id": "n-turn2", "start_seconds": 5.55, "end_seconds": 6.8, "transcript": "Why here?"},
        ]}}
        write(bundle / "script.json", script)
        write(bundle / "timeline.json", timeline)
        manifest = {"production_timeline": {"sha256": digest(bundle / "timeline.json")},
                    "conversation_production": {"script": {"sha256": digest(bundle / "script.json")}}}
        manifest["manifest_sha256"] = canonical_digest(manifest)
        write(bundle / "manifest.json", manifest)
        release = {"release_id": "rc-001", "sha256": "b" * 64,
                   "production_manifest": {"sha256": manifest["manifest_sha256"]}}
        write(bundle / "project.json", {
            "video_id": "fixture-short", "approval": {"decision": "approve", "release_id": "rc-001",
                                                     "release_sha256": release["sha256"]},
            "production_contract": {"format": {"production_format": "short-reel"}}, "releases": [release],
        })
        write(bundle / "snapshot.json", {"source_commit": "a" * 40,
                                         "picture_mode": "retained-clean-picture", "picture_sha256": digest(picture)})
        mock_wav = self.root / "mock.wav"
        with wave.open(str(mock_wav), "wb") as stream:
            stream.setparams((1, 2, 24000, 0, "NONE", ""))
            stream.writeframes(array("h", (round(6000 * math.sin(i * .115)) for i in range(12000))).tobytes())
        src = load_bundle(bundle)
        # A private lab selection keeps the real review-ready record byte-for-byte.
        record = read(bundle / "project.json")
        record.update(state="review_ready", approval=None)
        write(bundle / "project.json", record)
        with self.assertRaisesRegex(ValueError, "Pin the Short selected"):
            load_bundle(bundle)
        snapshot = read(bundle / "snapshot.json")
        snapshot.update(source_release_id=release["release_id"], source_release_sha256="c" * 64)
        write(bundle / "snapshot.json", snapshot)
        with self.assertRaisesRegex(ValueError, "one frozen English release"):
            load_bundle(bundle)
        snapshot["source_release_sha256"] = release["sha256"]
        write(bundle / "snapshot.json", snapshot)
        before = digest(bundle / "project.json")
        self.assertEqual(load_bundle(bundle), src)
        self.assertEqual(digest(bundle / "project.json"), before)
        review = {"events": [{"id": "turn1", "phrases": ["කතාව මෙතැනින් පටන් ගන්නවා."]},
                             {"id": "turn2", "phrases": ["මෙතැනින්ම ඇයි?"]}]}
        write(self.root / "reviewed.json", review)
        with patch("run_lab.synthesize") as azure:
            calls = []
            def local_speech(cache, index, role, text):
                calls.append((role, text))
                return mock_wav
            render(bundle, self.root, src, validate_translation(src["dialogue"], review),
                   speech=local_speech, backend="piper")
        azure.assert_not_called()
        self.assertEqual([role for role, _ in calls], ["alex", "maya"])
        self.assertEqual(read(self.root / "build.json")["speech_backend"], "piper")
        final_audio = array("h", pcm(self.root / "sinhala-short.mp4"))
        self.assertGreater(max(map(abs, final_audio[268800:285000])), 100)
        self.assertGreaterEqual(len(final_audio), 7 * 48000 - 1024)
        self.assertIn("මෙතැනින්ම ඇයි?", (self.root / "sinhala.srt").read_text(encoding="utf-8"))
        self.assertEqual(read(self.root / "build.json")["source"]["release_id"], "rc-001")
        self.assertEqual(read(self.root / "build.json")["output_sha256"], digest(self.root / "sinhala-short.mp4"))
        write(self.root / "review.json", {"private_url": "https://busbar.test.ts.net/test1/sinhala-short.mp4"})
        comparison = self.root / "test2"
        fork_run(self.root, comparison)
        self.assertFalse((comparison / "sinhala-short.mp4").exists())
        self.assertFalse((comparison / "mail.json").exists())
        self.assertEqual(load_bundle(comparison / "source"), src)
        write(comparison / "source" / "script.json", {"segments": []})
        self.assertEqual(load_bundle(bundle), src)
        write(bundle / "script.json", {"segments": []})
        with self.assertRaisesRegex(ValueError, "script.json"):
            load_bundle(bundle)


if __name__ == "__main__":
    unittest.main()
