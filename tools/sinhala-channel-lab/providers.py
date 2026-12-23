"""Provider calls for the separate Sinhala channel pilot."""

import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


SHOW = "සාමා අමර කතා"
GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
)


def secret_file(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("Provider credential file is missing or is not owner-only")
    return path


def handle(value):
    text = urllib.parse.unquote(value or "")
    return unicodedata.normalize("NFC", text.removeprefix("@")).casefold()


def channel_identity(service, expected_id, expected_handle):
    args = {"part": "id,snippet,contentDetails,statistics"}
    owned = service.channels().list(**args, mine=True).execute().get("items", [])
    matching = service.channels().list(part="id", forHandle=expected_handle).execute().get("items", [])
    if (
        len(owned) != 1 or owned[0].get("id") != expected_id
        or [item.get("id") for item in matching] != [expected_id]
        or handle(expected_handle) == handle("HiddenOrder-j18")
    ):
        raise ValueError("The YouTube token and configured Sinhala handle do not identify the same channel")
    channel = owned[0]
    if unicodedata.normalize("NFC", channel["snippet"]["title"]) != SHOW:
        raise ValueError("The authenticated channel title differs from the configured Sinhala show")
    return {
        "id": expected_id, "handle": expected_handle, "name": SHOW,
        "uploads": channel["contentDetails"]["relatedPlaylists"]["uploads"],
        "statistics": {
            key: channel.get("statistics", {}).get(key)
            for key in ("subscriberCount", "videoCount", "viewCount")
        },
    }


def connect_youtube(credentials):
    from googleapiclient.discovery import build

    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


class YouTube:
    def __init__(self, cfg):
        from google.oauth2.credentials import Credentials

        token = secret_file(cfg["token_file"])
        self.service = connect_youtube(Credentials.from_authorized_user_file(str(token), GOOGLE_SCOPES))
        self.identity = channel_identity(self.service, cfg["channel_id"], cfg["handle"])

    def upload(self, job, media):
        from googleapiclient.http import MediaFileUpload

        req = self.service.videos().insert(
            part="snippet,status", notifySubscribers=False,
            body={
                "snippet": {
                    "title": job["title"], "description": job["description"],
                    "categoryId": str(job["category_id"]), "defaultLanguage": "si",
                    "defaultAudioLanguage": "si", "tags": [job["marker"]],
                },
                "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": job["made_for_kids"]},
            },
            media_body=MediaFileUpload(str(media), mimetype="video/mp4", chunksize=8 * 1024**2, resumable=True),
        )
        result = None
        while result is None:
            _, result = req.next_chunk(num_retries=2)
        return result["id"]

    def video(self, video_id, marker):
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            raise ValueError("Invalid YouTube video ID")
        items = self.service.videos().list(
            part="snippet,status,processingDetails", id=video_id,
        ).execute().get("items", [])
        if (
            len(items) != 1 or items[0]["snippet"]["channelId"] != self.identity["id"]
            or marker not in items[0]["snippet"].get("tags", [])
        ):
            raise ValueError("The remote video is not the exact upload for this Sinhala job")
        return items[0]

    def find_upload(self, marker):
        uploads = self.service.playlistItems().list(
            part="contentDetails", playlistId=self.identity["uploads"], maxResults=50,
        ).execute().get("items", [])
        ids = [v["contentDetails"]["videoId"] for v in uploads]
        if not ids:
            return None
        items = self.service.videos().list(part="snippet,status", id=",".join(ids)).execute().get("items", [])
        matches = [v["id"] for v in items if marker in v["snippet"].get("tags", [])
                   and v["snippet"]["channelId"] == self.identity["id"]
                   and v["status"]["privacyStatus"] == "private"]
        if len(matches) > 1:
            raise ValueError("Multiple private uploads match this job")
        return matches[0] if matches else None

    def find_caption(self, video_id, name):
        items = self.service.captions().list(part="snippet", videoId=video_id).execute().get("items", [])
        matches = [c for c in items if c["snippet"].get("name") == name
                   and c["snippet"].get("language") == "si" and not c["snippet"].get("isDraft")]
        if len(matches) > 1:
            raise ValueError("Multiple Sinhala caption tracks match this job")
        return matches[0] if matches else None

    def caption(self, video_id, name, file):
        from googleapiclient.http import MediaFileUpload

        self.service.captions().insert(
            part="snippet",
            body={"snippet": {"videoId": video_id, "language": "si", "name": name, "isDraft": False}},
            media_body=MediaFileUpload(str(file), mimetype="application/octet-stream"),
        ).execute(num_retries=0)

    def publish(self, video_id, current, made_for_kids):
        status = {name: current[name] for name in (
            "license", "embeddable", "publicStatsViewable", "containsSyntheticMedia",
        ) if name in current}
        status.update(privacyStatus="public", selfDeclaredMadeForKids=made_for_kids)
        self.service.videos().update(part="status", body={"id": video_id, "status": status}).execute(num_retries=0)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class Facebook:
    def __init__(self, cfg):
        self.version = cfg["graph_version"]
        self.page = cfg["page_id"]
        self.key = secret_file(cfg["page_token_file"]).read_text(encoding="utf-8").strip()
        if not self.key:
            raise ValueError("Sinhala Facebook Page token is empty")
        result = self.request("me", {"fields": "id,name"})
        if result.get("id") != self.page or result.get("name") != cfg["page_name"]:
            raise ValueError("Facebook token does not match the pinned Sinhala SignalBrief Page")
        self.identity = {"id": self.page, "name": result["name"]}

    def request(self, endpoint, fields, *, post=False):
        params = urllib.parse.urlencode(fields)
        url = f"https://graph.facebook.com/{self.version}/{endpoint}"
        headers = {"Authorization": "Bearer " + self.key}
        if post:
            req = urllib.request.Request(url, params.encode(), headers=headers)
        else:
            req = urllib.request.Request(url + "?" + params, headers=headers)
        try:
            with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Facebook API returned HTTP {error.code}") from None

    def post(self, message, *, link=None):
        fields = {"message": message, "published": "true" if link else "false"}
        if link:
            fields["link"] = link
        return self.request(f"{self.page}/feed", fields, post=True)["id"]

    def verify(self, post_id, message, *, public):
        if not re.fullmatch(r"[0-9_]+", post_id) or not post_id.startswith(self.page + "_"):
            raise ValueError("Facebook did not return a post belonging to the Sinhala Page")
        item = self.request(post_id, {"fields": "id,from,message,is_published,permalink_url"})
        if (
            item.get("id") != post_id or (item.get("from") or {}).get("id") != self.page
            or item.get("message") != message or item.get("is_published") is not public
        ):
            raise ValueError("Facebook readback has a different Page, text, or publication status")
        return item
