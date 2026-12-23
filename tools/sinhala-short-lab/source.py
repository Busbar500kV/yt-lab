"""Read a frozen English episode from a local, isolated snapshot."""

import hashlib
import json
import re
import subprocess
from pathlib import Path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical_digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")) + "\n"
    return hashlib.sha256(data.encode()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def words(text):
    return re.findall(r"\w+(?:'\w+)*", text.casefold().replace("’", "'"))


def probe(path):
    return json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]
    ))


def dialogue(script, timeline):
    audio = timeline["audio"]
    lanes = [turn for lane in audio["narration_segments"] for turn in (lane.get("script_turns") or [lane])]
    sources = audio.get("source_speech_segments", [])
    used_hosts = set()
    used_sources = set()
    result = []
    for event in script["segments"]:
        kind = event.get("event_type", "speech")
        if kind not in ("speech", "source-playback"):
            continue
        identity = event["id"]
        if kind == "source-playback":
            part = [row for row in sources if row["segment_id"] == identity or row.get("script_segment_id") == identity]
            if len(part) != 1:
                raise ValueError(f"Cannot bind original source playback {identity} to a single approved interval")
            role = "source"
            used_sources.add(part[0]["segment_id"])
        else:
            role = event["character_id"]
            aliases = {identity, f"speech-{identity}", f"{identity}-lane", f"narration-{identity}", f"n-{identity}"}
            part = [row for row in lanes if row["segment_id"] in aliases or row.get("script_segment_id") == identity]
            if role not in ("maya", "alex") or not part:
                raise ValueError(f"Could not bind Maya/Alex turn {identity} to approved audio timing")
            part.sort(key=lambda row: row["start_seconds"])
            if words(" ".join(row["transcript"] for row in part)) != words(event["text"]):
                raise ValueError(f"Narration and approved script differ on {identity}")
            if any(follow["start_seconds"] - prior["end_seconds"] > 0.5 for prior, follow in zip(part, part[1:])):
                raise ValueError(f"Timing for {identity} has a long internal gap that needs a lab adapter")
            used_hosts.update(row["segment_id"] for row in part)
        result.append({
            "id": identity, "speaker": role, "english": event["text"],
            "start_ms": round(part[0]["start_seconds"] * 1000),
            "end_ms": round(part[-1]["end_seconds"] * 1000),
        })
    if set(row["segment_id"] for row in lanes) != used_hosts or set(row["segment_id"] for row in sources) != used_sources:
        raise ValueError("Unmapped approved narration or source speech")
    duration = round(timeline["format"]["duration_seconds"] * 1000)
    if not result or len({row["id"] for row in result}) != len(result):
        raise ValueError("The English conversation must have distinct ordered events")
    previous = 0
    for row in result:
        if not 0 <= previous <= row["start_ms"] < row["end_ms"] <= duration:
            raise ValueError(f"Approved dialogue overlaps or is out of order at {row['id']}")
        previous = row["end_ms"]
    return result


def load_bundle(root: Path):
    snapshot = read(root / "snapshot.json")
    commit = snapshot["source_commit"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Pin the full production readback commit")
    record = read(root / "project.json")
    production_format = record["production_contract"]["format"]["production_format"]
    if production_format not in ("short-reel", "documentary"):
        raise ValueError("This lab requires a Short or documentary")
    documentary = production_format == "documentary"
    selected_id = snapshot.get("source_release_id")
    selected_sha = snapshot.get("source_release_sha256")
    if documentary or selected_id is not None or selected_sha is not None:
        if not (
            isinstance(selected_id, str) and selected_id
            and isinstance(selected_sha, str) and re.fullmatch(r"[0-9a-f]{64}", selected_sha)
        ):
            raise ValueError("Pin both the lab-selected release ID and its full SHA-256")
    else:
        # Existing approved snapshots can still use their recorded selection.
        recorded = record.get("approval") or {}
        if recorded.get("decision") != "approve":
            raise ValueError("Pin the Short selected for the lab in snapshot.json")
        selected_id, selected_sha = recorded["release_id"], recorded["release_sha256"]
    releases = [
        item for item in record["releases"]
        if (item["release_id"], item["sha256"]) == (selected_id, selected_sha)
    ]
    if len(releases) != 1:
        raise ValueError("The lab selection does not identify exactly one frozen English release")
    release = releases[0]
    manifest = read(root / "manifest.json")
    claimed = manifest.pop("manifest_sha256")
    if claimed != canonical_digest(manifest) or claimed != release["production_manifest"]["sha256"]:
        raise ValueError("The copied manifest does not match the selected release")
    bindings = {
        "timeline.json": manifest["production_timeline"]["sha256"],
        "script.json": manifest["conversation_production"]["script"]["sha256"],
        "picture.mp4": snapshot["picture_sha256"],
    }
    # The separate storyboard may have its own binding. Keep its exact copied bytes either way.
    storyboard_file = snapshot.get("storyboard_file")
    if documentary and not storyboard_file:
        raise ValueError("Copy and bind the English documentary storyboard in snapshot.json")
    if storyboard_file:
        if not re.fullmatch(r"storyboard\.[a-z0-9]+", storyboard_file):
            raise ValueError("Copy the separate storyboard as storyboard.<extension>")
        bindings[storyboard_file] = snapshot["storyboard_sha256"]
    bed = root / "bed.wav"
    if snapshot.get("bed_sha256"):
        bindings["bed.wav"] = snapshot["bed_sha256"]
    elif bed.exists():
        raise ValueError("Bind the extra audio bed in snapshot.json")
    for filename, expected in bindings.items():
        if digest(root / filename) != expected:
            raise ValueError(f"Changed or incorrect approved snapshot input {filename}")
    if snapshot.get("picture_mode") not in ("retained-clean-picture", "replayed-approved-timeline"):
        raise ValueError("Provide a clean copy of the approved cut before English caption/wordmark burn")
    timeline = read(root / "timeline.json")
    cue_rows = dialogue(read(root / "script.json"), timeline)
    audio = timeline["audio"]
    if any(audio.get(key) for key in ("source_speech_segments", "music_segments", "sound_effects")) and not bed.exists():
        raise ValueError("Copy or rebuild the approved non-host soundtrack as bed.wav")
    duration = float(timeline["format"]["duration_seconds"])
    picture = probe(root / "picture.mp4")
    streams = picture["streams"]
    if len(streams) != 1 or streams[0]["codec_type"] != "video":
        raise ValueError("The clean picture must be video-only and have no English caption track")
    video = streams[0]
    if documentary:
        if video["width"] * 9 != video["height"] * 16 or not duration > 0:
            raise ValueError("Expected a landscape 16:9 documentary")
    elif video["width"] * 16 != video["height"] * 9 or not 0 < duration <= 180:
        raise ValueError("Expected a portrait 9:16 Short of no more than three minutes")
    rate = video["avg_frame_rate"].split("/")
    fps = int(rate[0]) / int(rate[1])
    if abs(float(picture["format"]["duration"]) - duration) > 1 / fps + .015:
        raise ValueError("Clean picture duration does not match the approved timeline")
    if bed.exists():
        bed_probe = probe(bed)
        if [s["codec_type"] for s in bed_probe["streams"]] != ["audio"] or abs(
            float(bed_probe["format"]["duration"]) - duration
        ) > .1:
            raise ValueError("The narration-free bed must be audio-only and match the approved duration")
    result = {
        "video_id": record["video_id"], "release_id": release["release_id"],
        "release_sha256": release["sha256"], "source_commit": commit,
        "manifest_sha256": claimed, "source_files": bindings, "picture_mode": snapshot["picture_mode"],
        "duration": duration, "fps": fps, "width": video["width"], "height": video["height"],
        "dialogue": cue_rows,
    }
    if documentary:
        result.update(production_format=production_format, storyboard_file=storyboard_file)
    return result
