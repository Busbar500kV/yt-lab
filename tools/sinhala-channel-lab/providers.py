"""Provider calls for the separate Sinhala channel pilot."""

import json
import mimetypes
import uuid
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

    def thumbnail(self, video_id, file):
        from googleapiclient.http import MediaFileUpload

        media = MediaFileUpload(str(file), mimetype=mimetypes.guess_type(file.name)[0])
        result = self.service.thumbnails().set(videoId=video_id, media_body=media).execute(num_retries=0)
        variants = [item["url"] for group in result.get("items", [])
                    for item in group.values() if isinstance(item, dict) and item.get("url")]
        if not variants:
            raise ValueError("YouTube did not return a custom-thumbnail receipt")
        return variants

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

    def upload_request(self, fields, *, attachment=None):
        boundary = uuid.uuid4().hex
        parts = []
        for key, value in fields.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        if attachment:
            field, mime, data = attachment
            parts.extend([
                f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="upload"\r\nContent-Type: {mime}\r\n\r\n'.encode(),
                data, b"\r\n",
            ])
        parts.append(f"--{boundary}--\r\n".encode())
        request = urllib.request.Request(
            f"https://graph-video.facebook.com/{self.version}/{self.page}/videos",
            b"".join(parts), headers={
                "Authorization": "Bearer " + self.key,
                "Content-Type": "multipart/form-data; boundary=" + boundary,
            },
        )
        try:
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=120) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Facebook video API returned HTTP {error.code}") from None

    def start_video(self, size):
        result = self.upload_request({"upload_phase": "start", "file_size": size})
        video_id = str(result.get("video_id", ""))
        session = str(result.get("upload_session_id", ""))
        if not video_id.isdecimal() or not session.isdecimal():
            raise ValueError("Facebook video upload session has no valid identities")
        return {"video_id": video_id, "session": session,
                "start": int(result["start_offset"]), "end": int(result["end_offset"])}

    def transfer_video(self, session, media, persist):
        length = media.stat().st_size
        with media.open("rb") as stream:
            while session["start"] != session["end"]:
                start, end = session["start"], session["end"]
                if not 0 <= start < end <= length or end - start > 64 * 1024**2:
                    raise ValueError("Facebook returned unsupported upload offsets")
                stream.seek(start)
                data = stream.read(end - start)
                result = self.upload_request({
                    "upload_phase": "transfer", "upload_session_id": session["session"], "start_offset": start,
                }, attachment=("video_file_chunk", "video/mp4", data))
                next_start, next_end = (int(result[name]) for name in ("start_offset", "end_offset"))
                if not start < next_start <= length or not next_start <= next_end <= length:
                    raise ValueError("Facebook returned non-progressing upload offsets")
                session = {**session, "start": next_start, "end": next_end}
                persist(session)
        if session["start"] != length:
            raise ValueError("Facebook did not acknowledge the complete MP4")
        return session

    def finish_video(self, session, job, thumbnail):
        data = thumbnail.read_bytes()
        result = self.upload_request({
            "upload_phase": "finish", "upload_session_id": session["session"],
            "title": job["title"], "description": job["facebook_message"], "published": "true",
        }, attachment=("thumb", mimetypes.guess_type(thumbnail.name)[0], data))
        if result.get("success") is not True:
            raise ValueError("Facebook did not confirm the native video publish request")

    def verify_video(self, video_id, title, description):
        if not video_id.isdecimal():
            raise ValueError("Invalid Facebook video identity")
        item = self.request(video_id, {"fields": "id,from,title,description,status,picture,permalink_url"})
        if item.get("id") != video_id or (item.get("from") or {}).get("id") != self.page:
            raise ValueError("Facebook video readback does not belong to the Sinhala Page")
        status = item.get("status") or {}
        phase = status.get("publishing_phase") or {}
        if status.get("video_status") == "error" or phase.get("publish_status") in ("error", "failed"):
            raise ValueError("Facebook reported a video processing or publication failure")
        if status.get("video_status") != "ready" or phase.get("publish_status") != "published":
            return None
        if item.get("title") != title or item.get("description") != description or not item.get("picture"):
            raise ValueError("Facebook video title, description or thumbnail readback is incomplete")
        permalink = item.get("permalink_url")
        if not isinstance(permalink, str) or not permalink:
            raise ValueError("Facebook did not return a video permalink")
        if permalink.startswith("/") and not permalink.startswith("//"):
            permalink = "https://www.facebook.com" + permalink
        link = urllib.parse.urlsplit(permalink)
        if link.scheme != "https" or link.hostname not in ("www.facebook.com", "facebook.com"):
            raise ValueError("Facebook returned an unexpected video permalink")
        return permalink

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
