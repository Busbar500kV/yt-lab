"""Prepare, dub, and privately deliver one frozen Short on busbar."""

import argparse
import fcntl
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import unicodedata
import wave
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit

from providers import NAMES, SHOW, cost, synthesize, translate, validate_translation
from piper_local import LocalSpeech
from source import digest, load_bundle, probe, read, write


ROOT = Path(__file__).resolve().parents[2]
MAX_TEMPO = 1.12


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


def caption_lines(phrase):
    lines = [""]
    for word in phrase.split():
        joined = (lines[-1] + " " + word).strip()
        if lines[-1] and display_width(joined) > 30:
            lines.append(word)
        else:
            lines[-1] = joined
    if len(lines) > 2 or any(display_width(line) > 30 for line in lines):
        raise ValueError(f"Caption phrase needs a shorter split: {phrase}")
    return lines


def subtitle_rows(phrases, start, end):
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
        rows.append((at, until, "\n".join(caption_lines(text))))
    return rows


def check_font():
    fonts = subprocess.check_output(["fc-list", ":lang=si", "family"], text=True).splitlines()
    if "Noto Sans Sinhala" not in fonts:
        raise RuntimeError("Install Noto Sans Sinhala on busbar before synthesis or rendering")
    filters = subprocess.check_output(["ffmpeg", "-hide_banner", "-filters"], text=True)
    if not re.search(r"\bass\s+V", filters):
        raise RuntimeError("The busbar FFmpeg build needs the libass filter")


def check_translation(source, reviewed):
    translations = validate_translation(source["dialogue"], read(reviewed))
    for row in translations:
        for phrase in row["phrases"]:
            caption_lines(phrase)
    return translations


def ass_time(ms):
    return stamp(round(ms / 10) * 10, ".")[1:-1]


def captions(directory, rows, duration):
    srt = "".join(f"{index}\n{stamp(start, ',')} --> {stamp(end, ',')}\n{text}\n\n"
                  for index, (start, end, text) in enumerate(rows, 1))
    (directory / "sinhala.srt").write_text(srt, encoding="utf-8")
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Noto Sans Sinhala,55,&H00FFFFFF,&H00FFFFFF,&H00222222,&H70000000,0,0,0,0,100,100,0,0,1,4,1,2,84,140,285,1
Style: Brand,Noto Sans Sinhala,39,&H00FFFFFF,&H00FFFFFF,&H00222222,&H70000000,0,0,0,0,100,100,0,0,1,3,1,7,64,70,110,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = [f"Dialogue: 0,0:00:00.00,{ass_time(round(duration * 1000))},Brand,,0,0,0,,{SHOW}"]
    for start, end, text in rows:
        multiline = text.replace("\n", r"\N")
        events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Caption,,0,0,0,,{multiline}")
    (directory / "sinhala.ass").write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def render(bundle, directory, source, translations, *, speech=None, backend="azure"):
    speech = speech or synthesize
    check_font()
    output = directory / "sinhala-short.mp4"
    if output.exists():
        raise ValueError("This run already has a rendered preview")
    args = ["-i", str(bundle / "picture.mp4")]
    filters = []
    labels = []
    cue_report = []
    subtitle_cues = []
    transcript = []
    index = 1
    for event_index, (event, translation) in enumerate(zip(source["dialogue"], translations), 1):
        phrases = translation["phrases"]
        text = " ".join(phrases)
        role = event["speaker"]
        start, end = (event[key] for key in ("start_ms", "end_ms"))
        slot_ms = end - start
        speed = 1.0
        if role != "source":
            wav = speech(directory / "requests", event_index, role, text)
            with wave.open(str(wav), "rb") as sample:
                ms = math.ceil(1000 * sample.getnframes() / sample.getframerate())
            speed = max(1.0, ms / max(1, slot_ms - 20))
            if speed > MAX_TEMPO:
                raise ValueError(f"{event['id']} needs {speed:.2f}x playback. Shorten the Sinhala naturally before another render.")
            args.extend(["-i", str(wav)])
            filters.append(
                f"[{index}:a]atempo={speed:.6f},apad,atrim=duration={slot_ms / 1000:.3f},"
                f"aformat=sample_rates=48000:channel_layouts=stereo,adelay={start}:all=1[a{index}]"
            )
            labels.append(f"[a{index}]")
            index += 1
            end = min(end, start + round(ms / speed))
        subtitle_cues.extend(subtitle_rows(phrases, start, end))
        cue_report.append({"id": event["id"], "speaker": role, "start_ms": start, "end_ms": end,
                           "tempo": round(speed, 4)})
        transcript.append(f"{NAMES[role]}\n{text}")
    bed = bundle / "bed.wav"
    if bed.exists():
        args.extend(["-i", str(bed)])
        labels.append(f"[{index}:a]")
    duration = source["duration"]
    filters.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=longest,"
                   f"apad,atrim=duration={duration:.6f},loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[a]")
    captions(directory, subtitle_cues, duration)
    (directory / "sinhala-transcript.txt").write_text(SHOW + "\n\n" + "\n\n".join(transcript) + "\n", encoding="utf-8")
    (directory / "mix.filter").write_text(";\n".join(filters), encoding="utf-8")
    temporary = directory / "preview-building.mp4"
    ffmpeg(directory, "-filter_threads", "2", "-filter_complex_threads", "2", *args,
           "-filter_complex_script", "mix.filter", "-map", "0:v:0", "-map", "[a]",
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
        raise RuntimeError("Preview geometry or duration moved away from the approved Short")
    ffmpeg(directory, "-xerror", "-i", str(temporary), "-f", "null", "-")
    temporary.replace(output)
    write(directory / "build.json", {
        "version": "0.1.2", "speech_backend": backend, "source": {key: val for key, val in source.items() if key != "dialogue"},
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
        or not re.fullmatch(r"/[A-Za-z0-9/_-]+/sinhala-short\.mp4", url.path)
    ):
        raise ValueError("Use an owner-accessible HTTPS Tailscale Serve URL for busbar’s Sinhala MP4")
    if (directory / "mail.json").exists():
        previous = read(directory / "mail.json")
        if previous["status"] == "accepted":
            return previous
        raise RuntimeError("Earlier SMTP result is uncertain. Reconcile it before sending again.")
    build = read(directory / "build.json")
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
    if digest(directory / "sinhala-short.mp4") != build["output_sha256"]:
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
    message["Subject"] = "[yt-lab] සාමා අමර කතා — Sinhala Short test"
    message.set_content(
        f"Watch the Sinhala Short on Tailscale:\n{link}\n\n"
        f"{listening_status}\n\n"
        f"Source: {build['source']['video_id']} / {build['source']['release_id']}\n"
        f"Additional translation: {usage['input_tokens']} input tokens ({usage['cached_input_tokens']} cached), "
        f"{usage['output_tokens']} output tokens.\n"
        f"Sinhala voices used {build.get('speech_backend', 'azure')}. "
        f"Azure: {usage['speech_characters']} characters. "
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
    parser.add_argument("stage", choices=("preflight", "translate", "audition", "render", "email"))
    parser.add_argument("run_id")
    parser.add_argument("--azure-usd-per-million-characters", type=Decimal)
    parser.add_argument("--speech-backend", choices=("azure", "piper"), default="azure")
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
        if shutil.disk_usage(directory).free < 2 * 1024**3:
            raise RuntimeError("Busbar needs the lab’s 2 GiB free-space reserve")
        preflight = directory / "source-readback.json"
        if preflight.exists() and read(preflight) != source:
            raise ValueError("The approved source snapshot changed during the lab run")
        write(preflight, source)
        if args.stage == "preflight":
            print(f"Selected Short verified: {source['video_id']} / {source['release_id']}")
            return
        rate = args.azure_usd_per_million_characters
        report = directory / "cost.json"
        if rate is None and report.exists():
            previous_rate = read(report).get("azure_usd_per_million_characters")
            if previous_rate is not None:
                rate = Decimal(previous_rate)
        if rate is not None and (not rate.is_finite() or rate < 0):
            parser.error("The Speech rate must be a finite, non-negative USD price")
        if args.stage in ("audition", "render") and args.speech_backend == "azure" and rate is None:
            parser.error("Supply the lab Speech resource’s effective USD price per million characters")
        cache = directory / "requests"
        try:
            if args.stage == "translate":
                translate(source["dialogue"], cache, directory / "draft.json")
            else:
                reviewed = directory / "reviewed.json"
                translations = check_translation(source, reviewed)
                speech = synthesize
                if args.speech_backend == "piper":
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
                    render(bundle, directory, source, translations, speech=speech, backend=args.speech_backend)
        finally:
            write(report, cost(cache, rate))



if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"sinhala-short-lab: {exc}", file=sys.stderr)
        sys.exit(1)
