"""Local exact-release state machine for the Sinhala channel test."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from thumbnail import image_details


JOB_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
DIGEST = re.compile(r"[0-9a-f]{64}")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.chmod(0o600)
    temp.replace(path)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_asset(directory, name):
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError("Use filenames inside this job's staging directory")
    path = directory / name
    if not path.is_file() or path.is_symlink():
        raise ValueError("The job needs a staged, regular media or caption file")
    return path


def time_value(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("The release time must include its timezone or UTC offset")
    return result.astimezone(timezone.utc)


def config(root):
    path = root / "config.json"
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("Use an owner-only config.json in the lab runtime")
    cfg = read(path)
    yt, fb = (cfg[key] for key in ("youtube", "facebook"))
    if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", yt["channel_id"]):
        raise ValueError("Enter the immutable ID of the Sinhala YouTube channel")
    if not yt["handle"].startswith("@"):
        raise ValueError("Enter the exact Sinhala YouTube handle")
    if not re.fullmatch(r"[0-9]{3,40}", fb["page_id"]) or not re.fullmatch(r"v[0-9]{2}\.0", fb["graph_version"]):
        raise ValueError("Pin the Sinhala Page ID and supported Facebook Graph API version")
    for section, key in ((yt, "token_file"), (fb, "page_token_file")):
        file = Path(section[key]).expanduser()
        if not file.is_absolute():
            file = root / file
        if not file.resolve().is_relative_to(root.resolve()):
            raise ValueError("Keep each isolated provider credential in this lab runtime")
        section[key] = str(file)
    return cfg


def targets(cfg):
    return {"channel_id": cfg["youtube"]["channel_id"], "page_id": cfg["facebook"]["page_id"]}


def queue(directory, cfg, *, facebook_draft=False):
    if not JOB_ID.fullmatch(directory.name):
        raise ValueError("Choose a short lowercase job ID")
    dest = directory / "state.json"
    if dest.exists():
        raise ValueError("A record already exists for this job ID")
    manifest = directory / "episode.json"
    raw = read(manifest)
    for key, limit in (("title", 100), ("description", 5000), ("facebook_message", 3000)):
        value = raw.get(key)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit or "<" in value or ">" in value:
            raise ValueError(f"Invalid publishing metadata field: {key}")
    if not re.search(r"[\u0d85-\u0dc6]", raw["facebook_message"]):
        raise ValueError("Prepare a Sinhala message for the Sinhala Page")
    if type(raw.get("made_for_kids")) is not bool:
        raise ValueError("Record the real made-for-kids setting in episode.json")
    if not re.fullmatch(r"[0-9]{1,3}", str(raw.get("category_id", ""))):
        raise ValueError("Set a YouTube category ID")
    media, caption_file = (safe_asset(directory, raw[key]) for key in ("media", "captions"))
    if media.suffix.lower() != ".mp4" or caption_file.suffix.lower() != ".srt":
        raise ValueError("Use the verified MP4 and timed Sinhala SRT")
    captions = caption_file.read_text(encoding="utf-8-sig")
    if not re.search(r"[\u0d85-\u0dc6]", captions) or not re.search(r"\d\d:\d\d:\d\d,\d{3} --> ", captions):
        raise ValueError("The SRT needs timed Sinhala captions")
    media_hash = sha(media)
    if not DIGEST.fullmatch(str(raw.get("release_sha256", ""))) or media_hash != raw["release_sha256"]:
        raise ValueError("Bind the staged MP4 to its verified Test 4 build digest")
    marker = f"ytlab-si-{directory.name}-{media_hash[:16]}"
    state = {
        **{key: raw[key] for key in (
            "title", "description", "facebook_message", "made_for_kids", "category_id", "media", "captions"
        )},
        "job_id": directory.name, "marker": marker, "targets": targets(cfg),
        "media_sha256": media_hash, "caption_sha256": sha(caption_file), "manifest_sha256": sha(manifest),
        "caption_name": f"Sinhala {media_hash[:12]}", "state": "queued",
        "want_facebook_draft": facebook_draft, "facebook_draft": "pending" if facebook_draft else "off",
    }
    save(dest, state)
    return state


def bind_thumbnail(directory, name):
    path = directory / "state.json"
    state = read(path)
    if state["state"] != "private_verified":
        raise ValueError("Bind the cover while the exact YouTube video is private and verified")
    verify_inputs(directory, state)
    asset = safe_asset(directory, name)
    image_details(asset)
    state.update(thumbnail=name, thumbnail_sha256=sha(asset), thumbnail_status="pending")
    state.pop("thumbnail_receipt", None)
    save(path, state)


def thumbnail_asset(directory, state):
    asset = safe_asset(directory, state["thumbnail"])
    if sha(asset) != state["thumbnail_sha256"]:
        raise ValueError("The custom thumbnail changed after selection")
    return asset


def thumbnail_visible(video, receipt):
    def normalized(url):
        parts = urlsplit(url)
        return parts.scheme, parts.netloc, parts.path

    thumbs = video.get("snippet", {}).get("thumbnails", {})
    available = {normalized(data["url"]) for data in thumbs.values() if data.get("url")}
    return bool(available.intersection(normalized(u) for u in receipt))


def schedule(directory, release_sha, publish_at, *, facebook, now, facebook_native=False):
    path = directory / "state.json"
    state = read(path)
    target_time = time_value(publish_at)
    if target_time < now:
        raise ValueError("Choose an explicit future release time")
    if state["state"] != "private_verified":
        raise ValueError("Verify the private upload and caption track first")
    if release_sha != state["media_sha256"]:
        raise ValueError("Approve the exact verified release digest")
    verify_inputs(directory, state)
    if facebook and state["facebook_draft"] != "verified":
        raise ValueError("Verify the Sinhala SignalBrief draft before enabling the public Page post")
    if facebook_native and not facebook:
        raise ValueError("Select the Facebook destination for a native video")
    if state.get("thumbnail"):
        thumbnail_asset(directory, state)
        if state.get("thumbnail_status") != "verified":
            raise ValueError("Verify the custom YouTube thumbnail before scheduling")
    elif facebook_native:
        raise ValueError("Bind and verify the requested thumbnail first")
    state["release"] = {
        "at": target_time.isoformat(), "media_sha256": release_sha,
        "caption_sha256": state["caption_sha256"], "manifest_sha256": state["manifest_sha256"],
        "video_id": state["video_id"], "targets": state["targets"], "facebook": facebook,
        "facebook_native": facebook_native, "thumbnail_sha256": state.get("thumbnail_sha256"),
    }
    state["state"] = "native_scheduled" if facebook_native else "scheduled"
    save(path, state)


def verify_inputs(directory, state):
    media = safe_asset(directory, state["media"])
    captions = safe_asset(directory, state["captions"])
    if (
        sha(directory / "episode.json") != state["manifest_sha256"]
        or sha(media) != state["media_sha256"] or sha(captions) != state["caption_sha256"]
    ):
        raise ValueError("Local media, captions, or publishing metadata changed after queueing")
    return media, captions


def progress(directory, cfg, youtube, get_facebook, now):
    path = directory / "state.json"
    state = read(path)

    def record(**data):
        state.update(data)
        save(path, state)

    if state["targets"] != targets(cfg) or youtube.identity["id"] != state["targets"]["channel_id"]:
        raise ValueError("The pinned pilot destinations changed")
    stage = state["state"]
    if stage in ("done", "held"):
        return state
    if stage == "queued":
        media, _ = verify_inputs(directory, state)
        record(state="upload_started", detail="Private upload started; unknown uploads are reconciled first")
        record(video_id=youtube.upload(state, media), state="uploaded")
        stage = state["state"]
    elif stage == "upload_started":
        video_id = youtube.find_upload(state["marker"])
        if not video_id:
            record(detail="Private upload outcome is unresolved; check YouTube Studio before any new upload")
            return state
        record(video_id=video_id, state="uploaded")
        stage = state["state"]

    video = youtube.video(state["video_id"], state["marker"])
    status = video["status"]
    if (video["snippet"].get("title"), video["snippet"].get("description")) != (state["title"], state["description"]):
        raise ValueError("YouTube title or description differs from the verified lab job")
    privacy = status.get("privacyStatus")
    processing = (video.get("processingDetails") or {}).get("processingStatus")
    if status.get("uploadStatus") in ("failed", "rejected", "deleted") or processing in ("failed", "terminated"):
        record(state="held", detail="YouTube rejected or failed to process this exact upload")
        return state
    if stage in ("uploaded", "caption_started", "caption_wait", "private_verified", "scheduled", "native_scheduled") and (
        privacy != "private" or status.get("publishAt")
    ):
        raise ValueError("The test upload is no longer private and unscheduled")
    if stage in ("uploaded", "caption_started", "caption_wait"):
        if processing != "succeeded" and status.get("uploadStatus") != "processed":
            record(detail="Waiting for YouTube processing")
            return state
        track = youtube.find_caption(state["video_id"], state["caption_name"])
        if track is None:
            if stage != "uploaded":
                record(detail="Waiting for caption readback; an uncertain creation will not be repeated")
                return state
            _, captions = verify_inputs(directory, state)
            record(state="caption_started", detail="Uploading timed Sinhala captions")
            youtube.caption(state["video_id"], state["caption_name"], captions)
            record(state="caption_wait")
            return state
        caption_status = track["snippet"].get("status")
        if caption_status == "failed":
            record(state="held", detail="YouTube could not process the Sinhala caption track")
            return state
        if caption_status != "serving":
            record(state="caption_wait", detail="Waiting for YouTube to serve Sinhala captions")
            return state
        record(state="private_verified", caption_id=track["id"], detail="Private video and Sinhala caption track verified")
        stage = "private_verified"

    if stage == "private_verified" and state.get("thumbnail") and state["thumbnail_status"] != "verified":
        asset = thumbnail_asset(directory, state)
        if state["thumbnail_status"] == "pending":
            record(thumbnail_status="started", detail="Setting the custom cover on the private YouTube upload")
            record(thumbnail_receipt=youtube.thumbnail(state["video_id"], asset), thumbnail_status="readback")
        if not state.get("thumbnail_receipt"):
            record(detail="YouTube thumbnail outcome is uncertain; reconcile it before publishing")
            return state
        current = youtube.video(state["video_id"], state["marker"])
        if not thumbnail_visible(current, state["thumbnail_receipt"]):
            record(detail="Waiting for YouTube to serve the selected thumbnail")
            return state
        record(thumbnail_status="verified", detail="Private video, Sinhala captions and custom cover verified")

    if stage == "private_verified" and state["want_facebook_draft"] and state["facebook_draft"] != "verified":
        facebook = get_facebook()
        if facebook.identity["id"] != state["targets"]["page_id"]:
            raise ValueError("The pinned draft Page changed")
        draft_text = state["facebook_message"]
        if state["facebook_draft"] == "pending":
            verify_inputs(directory, state)
            record(facebook_draft="started", detail="Creating an unpublished Sinhala SignalBrief draft")
            record(facebook_draft_id=facebook.post(draft_text), facebook_draft="readback")
        if state["facebook_draft"] != "readback":
            record(detail="Unpublished Facebook draft outcome is unresolved; check the Page before retrying")
            return state
        facebook.verify(state["facebook_draft_id"], draft_text, public=False)
        record(facebook_draft="verified", detail="Private upload, Sinhala captions and unpublished Page draft verified")
        return state

    if stage in ("scheduled", "native_scheduled", "publish_started", "facebook_started",
                 "facebook_video_starting", "facebook_video_transfer", "facebook_video_processing"):
        release = state["release"]
        if any(release[key] != state[key] for key in (
            "media_sha256", "caption_sha256", "manifest_sha256", "video_id", "targets",
        )):
            raise ValueError("The publication decision differs from this exact release")
        if release.get("thumbnail_sha256") != state.get("thumbnail_sha256"):
            raise ValueError("The release decision differs from the selected thumbnail")
        if now < time_value(release["at"]):
            return state
        if stage in ("scheduled", "native_scheduled"):
            verify_inputs(directory, state)
            track = youtube.find_caption(state["video_id"], state["caption_name"])
            if not track or track["id"] != state["caption_id"] or track["snippet"]["status"] != "serving":
                raise ValueError("The exact Sinhala captions must still be serving before release")
            if state.get("thumbnail"):
                thumbnail_asset(directory, state)
                if not thumbnail_visible(video, state["thumbnail_receipt"]):
                    raise ValueError("The verified custom cover is missing from YouTube readback")
            # Check the second destination before authorizing the first public mutation.
            if release["facebook"] and get_facebook().identity["id"] != state["targets"]["page_id"]:
                raise ValueError("The approved Sinhala Page changed")
            record(state="publish_started", detail="Publishing the scheduled YouTube release")
            youtube.publish(state["video_id"], status, state["made_for_kids"])
            video = youtube.video(state["video_id"], state["marker"])
            privacy = video["status"].get("privacyStatus")
        if privacy != "public":
            record(detail="YouTube publication is not verified; the Page post remains pending")
            return state
        if not release["facebook"]:
            record(state="done", detail="Public YouTube release verified")
            return state
        facebook = get_facebook()
        if facebook.identity["id"] != state["targets"]["page_id"]:
            raise ValueError("The approved Sinhala Page changed")
        if release.get("facebook_native"):
            media, _ = verify_inputs(directory, state)
            cover = thumbnail_asset(directory, state)
            if stage in ("scheduled", "native_scheduled", "publish_started"):
                record(state="facebook_video_starting", detail="Starting the native Sinhala Facebook video upload")
                session = facebook.start_video(media.stat().st_size)
                record(state="facebook_video_transfer", facebook_video_session=session)
                stage = "facebook_video_transfer"
            if stage == "facebook_video_starting":
                record(detail="Facebook video start outcome is unresolved; inspect the Page before any new upload")
                return state
            session = state["facebook_video_session"]
            if stage == "facebook_video_transfer":
                session = facebook.transfer_video(session, media, lambda s: record(facebook_video_session=s))
                record(state="facebook_video_processing", detail="Finishing the native Facebook video with its cover")
                facebook.finish_video(session, state, cover)
            permalink = facebook.verify_video(session["video_id"], state["title"], state["facebook_message"])
            if not permalink:
                record(detail="Waiting for native Facebook video publication readback")
                return state
            record(state="done", facebook_video_url=permalink,
                   detail="Public YouTube and native Sinhala SignalBrief video verified")
            return state
        link = f"https://www.youtube.com/watch?v={state['video_id']}"
        text = f"{state['facebook_message']}\n\n{link}"
        if stage != "facebook_started":
            verify_inputs(directory, state)
            record(state="facebook_started", detail="Posting the verified public YouTube link to Sinhala SignalBrief")
            record(facebook_post_id=facebook.post(text, link=link))
        if not state.get("facebook_post_id"):
            record(detail="Facebook post outcome is unresolved; read the Page before any retry")
            return state
        facebook.verify(state["facebook_post_id"], text, public=True)
        record(state="done", detail="Public YouTube release and Sinhala SignalBrief post verified")
    return state
