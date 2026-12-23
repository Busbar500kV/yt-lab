"""Prepare, dub, and privately deliver a frozen episode on busbar."""

import argparse
import fcntl
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unicodedata
import wave
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit

from providers import NAMES, SHOW, cost, synthesize, translate, validate_translation
from expressive import ExpressiveSpeech, GeminiDeveloperSpeech, GeminiSpeech
from piper_local import LocalSpeech
from source import digest, load_bundle, probe, read, write


ROOT = Path(__file__).resolve().parents[2]
MAX_TEMPO = 1.12


def preview_name(documentary):
    return "sinhala-documentary.mp4" if documentary else "sinhala-short.mp4"


def ffmpeg(cwd, *args):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
                   cwd=cwd, check=True)


def stamp(ms, separator):
    seconds, milli = divmod(ms, 1000)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{milli:03}"


def display_width(text):
    return sum(not unicodedata.category(char).startswith("M") and char not in "\u200c\u200d" for char in text)


def caption_lines(phrase, width=26):
    lines = [""]
    for word in phrase.split():
        joined = (lines[-1] + " " + word).strip()
        if lines[-1] and display_width(joined) > width:
            lines.append(word)
        else:
            lines[-1] = joined
    if len(lines) > 2 or any(display_width(line) > width for line in lines):
        raise ValueError(f"Caption phrase needs a shorter split: {phrase}")
    return lines


def subtitle_rows(phrases, start, end, width=26):
    weights = [max(1, display_width(text)) for text in phrases]
    total = sum(weights)
    elapsed = 0
    rows = []
    for text, weight in zip(phrases, weights):
        at = start + round((end - start) * elapsed / total)
        elapsed += weight
        until = start + round((end - start) * elapsed / total)
        if until <= at:
            raise ValueError("A caption phrase has no display time")
        rows.append((at, until, "\n".join(caption_lines(text, width))))
    return rows


def check_font():
    fonts = subprocess.check_output(["fc-list", ":lang=si", "family"], text=True).splitlines()
    if "Noto Sans Sinhala" not in fonts:
        raise RuntimeError("Install Noto Sans Sinhala on busbar before synthesis or rendering")
    filters = subprocess.check_output(["ffmpeg", "-hide_banner", "-filters"], text=True)
    if not re.search(r"\bass\s+V", filters):
        raise RuntimeError("The busbar FFmpeg build needs the libass filter")


def check_translation(source, reviewed, *, radio=False):
    documentary = source.get("production_format") == "documentary"
    translations = validate_translation(source["dialogue"], read(reviewed), radio=radio, documentary=documentary)
    for row in translations:
        for phrase in row["phrases"]:
            caption_lines(phrase, 50 if documentary else 26)
    return translations


def ass_time(ms):
    hours, rest = stamp(round(ms / 10) * 10, ".").split(":", 1)
    return f"{int(hours)}:{rest[:-1]}"


def captions(directory, rows, duration, *, documentary=False):
    srt = "".join(f"{index}\n{stamp(start, ',')} --> {stamp(end, ',')}\n{text}\n\n"
                  for index, (start, end, text) in enumerate(rows, 1))
    (directory / "sinhala.srt").write_text(srt, encoding="utf-8")
    resolution = (1920, 1080) if documentary else (1080, 1920)
    caption_margins = "150,150,68" if documentary else "84,140,285"
    brand_top = 52 if documentary else 110
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {resolution[0]}
PlayResY: {resolution[1]}
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Noto Sans Sinhala,48,&H00FFFFFF,&H00FFFFFF,&H00222222,&H70000000,0,0,0,0,100,100,0,0,1,4,1,2,{caption_margins},1
Style: Brand,Noto Sans Sinhala,39,&H00FFFFFF,&H00FFFFFF,&H00222222,&H70000000,0,0,0,0,100,100,0,0,1,3,1,7,64,70,{brand_top},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = [f"Dialogue: 0,0:00:00.00,{ass_time(round(duration * 1000))},Brand,,0,0,0,,{SHOW}"]
    for start, end, text in rows:
        multiline = text.replace("\n", r"\N")
        events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Caption,,0,0,0,,{multiline}")
    (directory / "sinhala.ass").write_text(header + "\n".join(events) + "\n", encoding="utf-8")


AUDIO_RATE = 48000


def pcm(path):
    return subprocess.check_output([
        "ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path),
        "-map", "0:a:0", "-ac", "1", "-ar", str(AUDIO_RATE), "-f", "s16le", "-",
    ])


def verify_audio_timestamps(path):
    packets = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "packet=pts,duration",
        "-of", "csv=p=0", str(path),
    ], text=True)
    end = None
    for row in packets.splitlines():
        if not row.strip():
            continue
        pts, duration = map(int, row.split(",")[:2])
        if duration <= 0 or (end is not None and pts != end):
            raise RuntimeError("Muxed audio timestamps are discontinuous")
        end = pts + duration
    if end is None:
        raise RuntimeError("Muxed preview has no audio packets")


def tempo_pcm(data, speed):
    if speed == 1:
        return data
    return subprocess.run([
        "ffmpeg", "-nostdin", "-loglevel", "error", "-f", "s16le", "-ac", "1",
        "-ar", str(AUDIO_RATE), "-i", "pipe:0", "-af", f"atempo={speed:.6f}",
        "-f", "s16le", "-",
    ], input=data, stdout=subprocess.PIPE, check=True).stdout


def write_narration(path, samples):
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, AUDIO_RATE, 0, "NONE", "not compressed"))
        stream.writeframes(samples)


def fork_run(baseline, directory):
    preview = baseline / "sinhala-short.mp4"
    build = read(baseline / "build.json")
    if digest(preview) != build["output_sha256"]:
        raise ValueError("Original comparison preview differs from its build record")
    source = load_bundle(baseline / "source")
    if source["release_sha256"] != build["source"]["release_sha256"]:
        raise ValueError("Baseline preview and frozen source identify different releases")
    if directory.exists():
        raise ValueError("The second test needs its own new run ID")
    directory.parent.mkdir(parents=True, exist_ok=True)
    source_bytes = sum(p.stat().st_size for p in (baseline / "source").rglob("*") if p.is_file())
    if shutil.disk_usage(directory.parent).free < source_bytes + 2 * 1024**3:
        raise RuntimeError("Insufficient disk space to copy the baseline without using the render reserve")
    with tempfile.TemporaryDirectory(dir=directory.parent) as working:
        staged = Path(working) / "run"
        staged.mkdir()
        # Isolate the files as well as the receipts and the Serve route.
        shutil.copytree(baseline / "source", staged / "source")
        review = read(baseline / "review.json")
        write(staged / "comparison.json", {
            "baseline_run": baseline.name, "baseline_sha256": build["output_sha256"],
            "baseline_url": review.get("private_url"), "source_release_sha256": source["release_sha256"],
        })
        staged.rename(directory)


def render(bundle, directory, source, translations, *, speech=None, backend="azure"):
    speech = speech or synthesize
    check_font()
    documentary = source.get("production_format") == "documentary"
    output = directory / preview_name(documentary)
    if output.exists():
        raise ValueError("This run already has a rendered preview")
    duration = source["duration"]
    narration = bytearray(round(duration * AUDIO_RATE) * 2)
    cue_report = []
    subtitle_cues = []
    transcript = []
    for event_index, (event, translation) in enumerate(zip(source["dialogue"], translations), 1):
        phrases = translation["phrases"]
        text = " ".join(phrases)
        role = event["speaker"]
        start, end = (event[key] for key in ("start_ms", "end_ms"))
        slot_ms = end - start
        speed = 1.0
        if role != "source":
            take = speech(directory / "requests", event_index, role, text)
            recorded = pcm(take)
            ms = math.ceil(1000 * len(recorded) / (2 * AUDIO_RATE))
            if ms < 100 or not any(recorded):
                raise ValueError(f"No usable narration for {event['id']}")
            speed = max(1.0, ms / max(1, slot_ms - 20))
            if speed > MAX_TEMPO:
                raise ValueError(f"{event['id']} needs {speed:.2f}x playback. Shorten the Sinhala naturally before another render.")
            voiced = tempo_pcm(recorded, speed)
            if len(voiced) > slot_ms * AUDIO_RATE * 2 // 1000:
                raise RuntimeError(f"Voice take does not fit the approved interval for {event['id']}")
            offset = start * AUDIO_RATE * 2 // 1000
            narration[offset:offset + len(voiced)] = voiced
            end = min(end, start + round(1000 * len(voiced) / (2 * AUDIO_RATE)))
        subtitle_cues.extend(subtitle_rows(phrases, start, end, 50 if documentary else 26))
        cue_report.append({"id": event["id"], "speaker": role, "start_ms": start, "end_ms": end,
                           "tempo": round(speed, 4)})
        transcript.append(f"{NAMES[role]}\n{text}")
    host_audio = directory / "host-voice.wav"
    write_narration(host_audio, narration)
    args = ["-i", str(bundle / "picture.mp4"), "-i", str(host_audio)]
    bed = bundle / "bed.wav"
    if bed.exists():
        args.extend(["-i", str(bed)])
        mix = (
            "[1:a]aformat=sample_rates=48000:channel_layouts=stereo[voice];"
            "[2:a]aformat=sample_rates=48000:channel_layouts=stereo[bed];"
            "[voice][bed]amix=inputs=2:normalize=0:duration=first"
        )
    else:
        mix = "[1:a]aformat=sample_rates=48000:channel_layouts=stereo"
    mix += ",loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000"
    if documentary:
        mix += ",asetpts=N/SR/TB"
    mix += "[a]"
    captions(directory, subtitle_cues, duration, documentary=documentary)
    (directory / "sinhala-transcript.txt").write_text(SHOW + "\n\n" + "\n\n".join(transcript) + "\n", encoding="utf-8")
    temporary = directory / "preview-building.mp4"
    ffmpeg(directory, "-filter_threads", "2", "-filter_complex_threads", "2", *args,
           "-filter_complex", mix, "-map", "0:v:0", "-map", "[a]",
           "-vf", "ass=sinhala.ass", "-t", f"{duration:.6f}", "-c:v", "libx264", "-threads", "2",
           "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
           "-movflags", "+faststart", "-map_metadata", "-1", str(temporary))
    meta = probe(temporary)
    streams = meta["streams"]
    if [(stream["codec_type"], stream["codec_name"]) for stream in streams] != [("video", "h264"), ("audio", "aac")]:
        raise RuntimeError("Preview must contain one H.264 picture and one AAC audio stream")
    if (streams[0]["width"], streams[0]["height"]) != (source["width"], source["height"]) or abs(
        float(meta["format"]["duration"]) - duration
    ) > 1 / source["fps"] + .04:
        raise RuntimeError("Preview geometry or duration moved away from the approved episode")
    ffmpeg(directory, "-xerror", "-i", str(temporary), "-f", "null", "-")
    if len(pcm(temporary)) / (2 * AUDIO_RATE) < duration - .08:
        raise RuntimeError("Muxed audio ended early")
    if documentary:
        verify_audio_timestamps(temporary)
    temporary.replace(output)
    write(directory / "build.json", {
        "version": "0.2.0", "speech_backend": backend, "source": {key: val for key, val in source.items() if key != "dialogue"},
        "reviewed_translation_sha256": digest(directory / "reviewed.json"),
        "voice_durations": cue_report, "output_sha256": digest(output),
        "caption_sha256": digest(directory / "sinhala.srt"),
        "transcript_sha256": digest(directory / "sinhala-transcript.txt"),
    })


def deliver(directory, link, mail_config, owner_config):
    url = urlsplit(link)
    if (
        url.scheme != "https" or not url.hostname or not url.hostname.startswith("busbar.")
        or not url.hostname.endswith(".ts.net") or url.username or url.password or url.query or url.fragment
        or not re.fullmatch(r"/[A-Za-z0-9/_-]+/sinhala-(short|documentary)\.mp4", url.path)
    ):
        raise ValueError("Use an owner-accessible HTTPS Tailscale Serve URL for busbar’s Sinhala MP4")
    if (directory / "mail.json").exists():
        previous = read(directory / "mail.json")
        if previous["status"] == "accepted":
            return previous
        raise RuntimeError("Earlier SMTP result is uncertain. Reconcile it before sending again.")
    build = read(directory / "build.json")
    documentary = build["source"].get("production_format") == "documentary"
    filename = preview_name(documentary)
    if url.path.rsplit("/", 1)[-1] != filename:
        raise ValueError("The playback URL does not match the preview format")
    qa = read(directory / "review.json")
    if (qa.get("status"), qa.get("output_sha256"), qa.get("private_url")) != ("pass", build["output_sha256"], link):
        raise ValueError("Bind the offline Sinhala review and tested private URL to the exact preview")
    if not all(qa.get(key) is True for key in ("language", "picture_alignment", "captions_on_phone", "audio", "tailnet_http")):
        raise ValueError("Complete Sinhala, visual, caption, audio and Tailnet playback QA first")
    voice_notes = qa.get("natural_sinhala_notes")
    voice_notes = voice_notes.strip() if isinstance(voice_notes, str) else ""
    if qa.get("natural_sinhala") is True and voice_notes:
        listening_status = f"Sinhala listening check passed. {voice_notes}"
    else:
        listening_status = "Voice naturalness is for your listening review."
        if voice_notes:
            listening_status += f" {voice_notes}"
    if digest(directory / filename) != build["output_sha256"]:
        raise ValueError("The preview changed after review")
    from feature_highlighter.mail import SMTPTransport, resolve_owner_recipient

    if mail_config.stat().st_mode & 0o077:
        raise ValueError("The lab SMTP config must be owner-only")
    config = read(mail_config)
    if any(digest(directory / name) != build[field] for name, field in (
        ("sinhala.srt", "caption_sha256"), ("sinhala-transcript.txt", "transcript_sha256"),
    )):
        raise ValueError("The Sinhala captions or transcript changed after rendering")
    usage = read(directory / "cost.json")
    if usage["unmetered_requests"]:
        raise ValueError("Reconcile incomplete provider usage before delivering the preview")
    message = EmailMessage()
    message["From"] = config["from_addr"]
    message["To"] = resolve_owner_recipient(owner_config)
    comparison_path = directory / "comparison.json"
    comparison = read(comparison_path) if comparison_path.exists() else None
    if documentary:
        message["Subject"] = f"[yt-lab] {SHOW} — Documentary Test 4 (Gemini)"
    else:
        message["Subject"] = f"[yt-lab] {SHOW} — Sinhala Short test" + (" 2" if comparison else "")
    comparison_text = ""
    if comparison:
        baseline_url = comparison.get("baseline_url")
        if isinstance(baseline_url, str) and baseline_url != link:
            previous = urlsplit(baseline_url)
            if previous.scheme == "https" and previous.netloc == url.netloc:
                comparison_text = f"Test 1 comparison:\n{baseline_url}\n\n"
    listening_cues = qa.get("listening_timestamps", "")
    if documentary and isinstance(listening_cues, str) and listening_cues.strip():
        listening_status += "\nListening timestamps: " + listening_cues.strip()
    episode = "documentary" if documentary else "Short"
    message.set_content(
        f"Watch the Sinhala {episode} on Tailscale:\n{link}\n\n"
        f"{comparison_text}{listening_status}\n\n"
        f"Source: {build['source']['video_id']} / {build['source']['release_id']}\n"
        f"Additional translation: {usage['input_tokens']} input tokens ({usage['cached_input_tokens']} cached), "
        f"{usage['output_tokens']} output tokens.\n"
        f"Sinhala voices used {build.get('speech_backend', 'azure')}. "
        f"Azure: {usage['speech_characters']} characters. "
        f"Eleven v4: {usage.get('eleven_billable_characters', 0)} billable characters. "
        f"Gemini speech: {usage.get('gemini_input_tokens', 0)} input tokens, "
        f"{usage.get('gemini_output_audio_tokens', 0)} audio tokens. "
        f"Local Piper: {usage.get('local_speech_characters', 0)} characters, no speech API charge.\n"
        f"Estimated incremental API cost: USD {usage['total_estimated_usd']}.\n"
    )
    message.add_attachment((directory / "sinhala.srt").read_text(encoding="utf-8"),
                           subtype="plain", filename="sinhala.srt")
    message.add_attachment((directory / "sinhala-transcript.txt").read_text(encoding="utf-8"),
                           subtype="plain", filename="sinhala-transcript.txt")
    write(directory / "mail.json", {"status": "sending", "output_sha256": build["output_sha256"]})
    receipt = SMTPTransport().send(message, config)
    result = {**receipt, "status": "accepted", "output_sha256": build["output_sha256"]}
    write(directory / "mail.json", result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("fork", "preflight", "translate", "audition", "render", "email"))
    parser.add_argument("run_id")
    parser.add_argument("--baseline-run")
    parser.add_argument("--azure-usd-per-million-characters", type=Decimal)
    parser.add_argument("--speech-backend", choices=("azure", "piper", "eleven", "gemini", "gemini-developer"))
    parser.add_argument("--audition-turn", action="append", default=[],
                        help="include a specific event ID in addition to the first turn from each voice")
    parser.add_argument("--link")
    parser.add_argument("--mail-config", type=Path)
    parser.add_argument("--owner-config", type=Path)
    args = parser.parse_args()
    if socket.gethostname().split(".")[0] != "busbar":
        parser.error("This lab command runs only on busbar")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", args.run_id):
        parser.error("Use a simple lowercase lab run ID")
    os.umask(0o077)
    directory = (ROOT / "runtime" / "sinhala-short-lab" / args.run_id).resolve()
    if not directory.is_relative_to((ROOT / "runtime" / "sinhala-short-lab")):
        parser.error("Run directory must be within the ignored lab runtime")
    if args.stage == "fork":
        baseline_id = args.baseline_run or ""
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", baseline_id):
            parser.error("Name the original test with --baseline-run")
        baseline = (directory.parent / baseline_id).resolve()
        if baseline.parent != directory.parent or baseline == directory:
            parser.error("Use distinct baseline and comparison run IDs within the lab runtime")
        fork_run(baseline, directory)
        print(f"Comparison run prepared: {args.run_id}")
        return
    radio = (directory / "comparison.json").exists()
    with (directory / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.stage == "email":
            if not (args.link and args.mail_config and args.owner_config):
                parser.error("Email requires the private link and lab mail/owner configuration")
            print(deliver(directory, args.link, args.mail_config, args.owner_config))
            return
        check_font()
        bundle = directory / "source"
        source = load_bundle(bundle)
        documentary = source.get("production_format") == "documentary"
        backend = args.speech_backend or ("gemini-developer" if documentary else "eleven" if radio else "azure")
        if shutil.disk_usage(directory).free < 2 * 1024**3:
            raise RuntimeError("Busbar needs the lab’s 2 GiB free-space reserve")
        preflight = directory / "source-readback.json"
        if preflight.exists() and read(preflight) != source:
            raise ValueError("The approved source snapshot changed during the lab run")
        write(preflight, source)
        if args.stage == "preflight":
            print(f"Selected episode verified: {source['video_id']} / {source['release_id']}")
            return
        rate = args.azure_usd_per_million_characters
        report = directory / "cost.json"
        if rate is None and report.exists():
            previous_rate = read(report).get("azure_usd_per_million_characters")
            if previous_rate is not None:
                rate = Decimal(previous_rate)
        if rate is not None and (not rate.is_finite() or rate < 0):
            parser.error("The Speech rate must be a finite, non-negative USD price")
        if args.stage in ("audition", "render") and backend == "azure" and rate is None:
            parser.error("Supply the lab Speech resource’s effective USD price per million characters")
        cache = directory / "requests"
        try:
            if args.stage == "translate":
                storyboard = (bundle / source["storyboard_file"]).read_text(encoding="utf-8") if documentary else None
                translate(source["dialogue"], cache, directory / "draft.json", radio=radio, storyboard=storyboard)
            else:
                reviewed = directory / "reviewed.json"
                translations = check_translation(source, reviewed, radio=radio)
                speech = synthesize
                if backend == "eleven":
                    speech = ExpressiveSpeech(translations)
                elif backend == "gemini":
                    speech = GeminiSpeech(translations)
                elif backend == "gemini-developer":
                    speech = GeminiDeveloperSpeech(translations)
                elif backend == "piper":
                    speech = LocalSpeech(ROOT / "runtime" / "sinhala-short-lab" / "piper-models")
                if args.stage == "audition":
                    heard = set()
                    requested = set(args.audition_turn)
                    host_events = {event["id"] for event in source["dialogue"] if event["speaker"] != "source"}
                    if not requested <= host_events:
                        raise ValueError("Audition turn IDs must be events spoken by a Sinhala host")
                    for index, (event, localized) in enumerate(zip(source["dialogue"], translations), 1):
                        role = event["speaker"]
                        if role in ("maya", "alex") and (role not in heard or event["id"] in requested):
                            take = speech(cache, index, role, " ".join(localized["phrases"]))
                            print(f"{NAMES[role]} — {event['id']}: {take}")
                            heard.add(role)
                else:
                    render(bundle, directory, source, translations, speech=speech, backend=backend)
        finally:
            write(report, cost(cache, rate))



if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"sinhala-short-lab: {exc}", file=sys.stderr)
        sys.exit(1)
