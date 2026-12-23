import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from dashboard import dashboard
from pilot import bind_thumbnail, progress, queue, read, save, schedule, sha
from providers import SHOW, channel_identity


class PilotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = self.root / "jobs" / "test4"
        self.job.mkdir(parents=True)
        self.cfg = {
            "youtube": {"channel_id": "UC" + "a" * 22, "handle": "@සාමාඅමරකතා"},
            "facebook": {"page_id": "54321", "page_name": "SignalBrief Sinhala"},
        }
        self.now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        (self.job / "video.mp4").write_bytes(b"synthetic fixture")
        (self.job / "sub.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nහරි.\n", encoding="utf-8")
        save(self.job / "episode.json", {
            "title": "සාමා අමර කතා", "description": "සිංහල කතාවක්", "category_id": "22",
            "facebook_message": "අලුත් කතාව බලන්න.", "made_for_kids": False,
            "release_sha256": sha(self.job / "video.mp4"), "media": "video.mp4", "captions": "sub.srt",
        })
        self.yt = Mock()
        self.yt.identity = {"id": self.cfg["youtube"]["channel_id"]}
        self.yt.upload.return_value = "aaaaaaaaaaa"
        self.yt.video.return_value = {
            "snippet": {"title": "සාමා අමර කතා", "description": "සිංහල කතාවක්"},
            "status": {"privacyStatus": "private", "uploadStatus": "processed"},
        }
        self.yt.find_caption.return_value = None
        self.fb = Mock()
        self.fb.identity = {"id": self.cfg["facebook"]["page_id"]}
        self.fb.post.side_effect = ["54321_10", "54321_11"]

    def tick(self, delta=0):
        return progress(self.job, self.cfg, self.yt, lambda: self.fb, self.now + timedelta(minutes=delta))

    def prepare(self):
        state = queue(self.job, self.cfg, facebook_draft=True)
        self.assertEqual(self.tick()["state"], "caption_wait")
        self.yt.find_caption.return_value = {"id": "si-track", "snippet": {"status": "serving"}}
        self.assertEqual(self.tick()["facebook_draft"], "verified")
        return state

    def test_private_canary_and_one_scheduled_public_release(self):
        state = self.prepare()
        self.assertEqual(self.fb.post.call_count, 1)
        self.assertIs(self.fb.verify.call_args.kwargs["public"], False)
        self.yt.publish.assert_not_called()
        self.assertEqual(self.yt.upload.call_count, 1)
        self.assertEqual(self.yt.caption.call_count, 1)
        with self.assertRaisesRegex(ValueError, "exact verified release"):
            schedule(self.job, "bad", (self.now + timedelta(minutes=5)).isoformat(), facebook=True, now=self.now)
        schedule(self.job, state["media_sha256"], (self.now + timedelta(minutes=5)).isoformat(),
                 facebook=True, now=self.now)
        self.tick(4)
        self.yt.publish.assert_not_called()
        self.yt.publish.side_effect = lambda *_args: self.yt.video.return_value["status"].update(privacyStatus="public")
        self.assertEqual(self.tick(5)["state"], "done")
        self.tick(6)
        self.yt.publish.assert_called_once()
        self.assertEqual(self.fb.post.call_count, 2)
        self.assertIn("https://www.youtube.com/watch?v=aaaaaaaaaaa", self.fb.post.call_args.kwargs["link"])
        self.assertIs(self.fb.verify.call_args.kwargs["public"], True)

    def test_native_publication_reuses_private_video_and_waits_for_facebook(self):
        from PIL import Image

        state = self.prepare()
        Image.new("RGB", (1280, 720), "black").save(self.job / "cover.jpg")
        bind_thumbnail(self.job, "cover.jpg")
        cover = "https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg"
        self.yt.thumbnail.return_value = [cover]
        self.yt.video.return_value["snippet"]["thumbnails"] = {"high": {"url": cover}}
        self.assertEqual(self.tick()["thumbnail_status"], "verified")
        self.yt.thumbnail.assert_called_once()
        schedule(self.job, state["media_sha256"], (self.now + timedelta(minutes=1)).isoformat(),
                 facebook=True, facebook_native=True, now=self.now)
        session = {"video_id": "900", "session": "123", "start": 0, "end": 12}
        self.fb.start_video.return_value = session
        self.fb.transfer_video.return_value = session
        self.fb.verify_video.return_value = None
        self.assertEqual(self.tick(1)["state"], "publish_started")
        self.fb.start_video.assert_not_called()
        self.yt.video.return_value["status"]["privacyStatus"] = "public"
        self.assertEqual(self.tick(2)["state"], "facebook_video_processing")
        self.fb.finish_video.assert_called_once()
        self.assertEqual(self.fb.finish_video.call_args.args[-1].name, "cover.jpg")
        self.fb.verify_video.return_value = "https://www.facebook.com/watch/?v=900"
        result = self.tick(3)
        self.assertEqual(result["state"], "done")
        self.assertIn("v=900", result["facebook_video_url"])
        self.assertEqual(self.fb.post.call_count, 1)  # Only the existing draft.
        self.yt.upload.assert_called_once()
        self.fb.finish_video.assert_called_once()

    def test_native_release_stops_when_bound_thumbnail_changes(self):
        from PIL import Image

        state = self.prepare()
        cover = self.job / "cover.jpg"
        Image.new("RGB", (1280, 720), "black").save(cover)
        bind_thumbnail(self.job, "cover.jpg")
        url = "https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg"
        self.yt.thumbnail.return_value = [url]
        self.yt.video.return_value["snippet"]["thumbnails"] = {"high": {"url": url}}
        self.tick()
        schedule(self.job, state["media_sha256"], (self.now + timedelta(minutes=1)).isoformat(),
                 facebook=True, facebook_native=True, now=self.now)
        Image.new("RGB", (1280, 720), "red").save(cover)
        with self.assertRaisesRegex(ValueError, "thumbnail changed"):
            self.tick(1)
        self.yt.publish.assert_not_called()
        self.fb.start_video.assert_not_called()

    def test_upload_unknown_reconciles_without_repeating(self):
        queue(self.job, self.cfg)
        self.yt.upload.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.tick()
        self.yt.find_upload.return_value = None
        self.assertEqual(self.tick()["state"], "upload_started")
        self.yt.find_upload.return_value = "aaaaaaaaaaa"
        self.assertEqual(self.tick()["state"], "caption_wait")
        self.yt.upload.assert_called_once()

    def test_ambiguous_facebook_draft_is_not_duplicated(self):
        queue(self.job, self.cfg, facebook_draft=True)
        self.tick()
        self.yt.find_caption.return_value = {"id": "si-track", "snippet": {"status": "serving"}}
        self.fb.post.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.tick()
        self.assertEqual(self.tick()["facebook_draft"], "started")
        self.fb.post.assert_called_once()

    def test_wrong_channel_and_modified_media_do_not_upload(self):
        queue(self.job, self.cfg)
        self.yt.identity["id"] = "UC" + "b" * 22
        with self.assertRaisesRegex(ValueError, "destinations changed"):
            self.tick()
        self.yt.identity["id"] = self.cfg["youtube"]["channel_id"]
        (self.job / "video.mp4").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.tick()
        self.yt.upload.assert_not_called()

    def test_public_readback_precedes_page_post(self):
        state = self.prepare()
        schedule(self.job, state["media_sha256"], (self.now + timedelta(minutes=2)).isoformat(),
                 facebook=True, now=self.now)
        self.assertEqual(self.tick(2)["state"], "publish_started")
        self.tick(3)
        self.yt.publish.assert_called_once()
        self.assertEqual(self.fb.post.call_count, 1)

    def test_dashboard_escapes_provider_content_and_shows_owner_status(self):
        queue(self.job, self.cfg)
        path = self.job / "state.json"
        save(path, {**read(path), "title": "<script>unsafe</script>"})
        result = dashboard(self.root)
        self.assertIn(SHOW, result)
        self.assertIn("&lt;script&gt;unsafe", result)
        self.assertNotIn("<script>", result)
        self.assertIn("Sinhala SignalBrief", result)

    def test_oauth_token_and_handle_must_resolve_to_one_target(self):
        service = Mock()
        expected = self.cfg["youtube"]["channel_id"]
        mine = {"id": expected, "snippet": {"title": SHOW},
                "contentDetails": {"relatedPlaylists": {"uploads": "test-playlist"}}, "statistics": {}}
        request = service.channels.return_value.list.return_value
        request.execute.side_effect = [{"items": [mine]}, {"items": [{"id": "other-channel"}]}]
        with self.assertRaisesRegex(ValueError, "same channel"):
            channel_identity(service, expected, "@සාමාඅමරකතා")
        request.execute.side_effect = [{"items": [mine]}, {"items": [{"id": expected}]}]
        self.assertEqual(channel_identity(service, expected, "@සාමාඅමරකතා")["id"], expected)


if __name__ == "__main__":
    unittest.main()
