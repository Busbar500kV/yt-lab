import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from providers import cached_call, cost, validate_translation
from run_lab import check_font, deliver, render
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

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("fc-list"), "needs FFmpeg and fontconfig")
    def test_approved_portrait_dub_and_caption_render_with_no_paid_calls(self):
        try:
            check_font()
        except RuntimeError as exc:
            self.skipTest(str(exc))
        bundle = self.root / "source"
        bundle.mkdir()
        picture = bundle / "picture.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=180x320:r=24:d=3",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(picture)], check=True)
        script = {"segments": [{"id": "turn1", "character_id": "alex", "text": "It starts here."},
                               {"id": "turn2", "character_id": "maya", "text": "Why here?"}]}
        timeline = {"format": {"duration_seconds": 3}, "audio": {"narration_segments": [
            {"segment_id": "n-turn1", "start_seconds": .15, "end_seconds": 1.3, "transcript": "It starts here."},
            {"segment_id": "n-turn2", "start_seconds": 1.55, "end_seconds": 2.8, "transcript": "Why here?"},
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
            stream.writeframes((b"\x01\x00\xff\xff" * 1200) * 6)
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
        self.assertIn("මෙතැනින්ම ඇයි?", (self.root / "sinhala.srt").read_text(encoding="utf-8"))
        self.assertEqual(read(self.root / "build.json")["source"]["release_id"], "rc-001")
        self.assertEqual(read(self.root / "build.json")["output_sha256"], digest(self.root / "sinhala-short.mp4"))
        write(bundle / "script.json", {"segments": []})
        with self.assertRaisesRegex(ValueError, "script.json"):
            load_bundle(bundle)


if __name__ == "__main__":
    unittest.main()
