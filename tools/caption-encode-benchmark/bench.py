#!/usr/bin/env python3
"""Compare separate and fused caption assembly on one fixed episode cut."""

import argparse
import hashlib
import json
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
FFMPEG = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-n"]
COLOR = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
AUDIO = ["-af", "volume=-0.5dB", "-c:a", "aac", "-b:a", "256k", "-ar", "48000"]
FAST_START = ["-movflags", "+faststart"]


def run(args, cwd):
    try:
        return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        raise ValueError(f"{args[0]} exited {error.returncode}: {error.stderr[-1800:].strip()}") from error


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def concat_record(path):
    value = str(path)
    if "\n" in value or "\r" in value:
        raise ValueError("scene paths cannot contain newlines")
    return "file '" + value.replace("'", "'\\''") + "'\n"


def probe(path, cwd, *, count_frames=False):
    command = ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json"]
    if count_frames:
        command.append("-count_frames")
    return json.loads(run([*command, str(path)], cwd).stdout)


def stream(info, kind):
    streams = [item for item in info["streams"] if item["codec_type"] == kind]
    if len(streams) != 1:
        raise ValueError(f"expected exactly one {kind} stream")
    return streams[0]


def delivery_encoder():
    return [
        "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
        "-g", "48", "-keyint_min", "48", "-sc_threshold", "0",
        "-maxrate", "12M", "-bufsize", "12M", *COLOR,
    ]


def build_commands(fps, frames, mix):
    duration = ["-t", f"{frames / fps:.6f}"]
    concat = ["-f", "concat", "-safe", "0", "-i", "scenes.ffconcat"]
    timed = f"fps={fps},tpad=stop_mode=clone:stop_duration=1,trim=end_frame={frames},setpts=N/({fps}*TB)"
    subtitle = "subtitles=filename=captions.ass"
    gop = str(fps * 2)
    return {
        "control": [
            ("picture", [*concat, "-vf", timed, *duration, "-an", "-c:v", "libx264",
                         "-preset", "veryfast", "-crf", "17", "-g", gop, "-keyint_min", gop,
                         "-sc_threshold", "0", "-profile:v", "high", "-pix_fmt", "yuv420p",
                         *COLOR, "-r", str(fps), "picture.mp4"]),
            ("mux", ["-i", "picture.mp4", "-i", str(mix), "-map", "0:v:0", "-map", "1:a:0",
                     "-c:v", "copy", *AUDIO, *duration, *FAST_START, "uncaptioned.mp4"]),
            ("caption", ["-i", "uncaptioned.mp4", "-vf", subtitle, *delivery_encoder(),
                         "-c:a", "copy", *FAST_START, "review.mp4"]),
        ],
        "fused": [
            ("assemble-and-caption", [*concat, "-i", str(mix), "-map", "0:v:0", "-map", "1:a:0",
                                      "-vf", f"{timed},{subtitle}", *delivery_encoder(),
                                      *AUDIO, *duration, *FAST_START, "review.mp4"]),
        ],
    }


def validate_inputs(scenes, mix, fps, frames, cwd):
    pix = ("codec_name", "width", "height", "pix_fmt", "time_base", "r_frame_rate")
    first = None
    total_seconds = 0.0
    for scene in scenes:
        info = probe(scene, cwd)
        video = stream(info, "video")
        if len(info["streams"]) != 1:
            raise ValueError("scene plates must contain only their video stream")
        if video["r_frame_rate"] != f"{fps}/1":
            raise ValueError("scene plates must have the requested constant frame rate")
        shape = tuple(video.get(key) for key in pix)
        if first is not None and shape != first:
            raise ValueError("scene plates must have the same codec, dimensions, pixel format and clock")
        first = shape
        total_seconds += float(info["format"]["duration"])
    if abs(total_seconds - frames / fps) > 2 / fps:
        raise ValueError("scene plate durations do not match the authored frame count within two frames")
    audio = probe(mix, cwd)
    if not stream(audio, "audio")["codec_name"].startswith("pcm_"):
        raise ValueError("mix must already be the finished PCM soundtrack")
    if abs(float(audio["format"]["duration"]) - frames / fps) > 2 / fps:
        raise ValueError("finished PCM soundtrack does not cover the authored cut")


def fingerprint(scenes, mix, captions):
    return {"scene_sha256": [digest(path) for path in scenes],
            "mix_sha256": digest(mix), "caption_sha256": digest(captions)}


def verify_output(path, fps, frames, cwd):
    info = probe(path, cwd, count_frames=True)
    video = stream(info, "video")
    audio = stream(info, "audio")
    if (video["codec_name"], video["pix_fmt"], video["r_frame_rate"], int(video["nb_read_frames"])) != (
        "h264", "yuv420p", f"{fps}/1", frames
    ) or audio["codec_name"] != "aac" or audio["sample_rate"] != "48000":
        raise ValueError(f"unexpected review encoding or frame count in {path.name}")
    if abs(float(info["format"]["duration"]) - frames / fps) > 1 / fps + 0.002:
        raise ValueError(f"unexpected duration in {path.name}")
    audio_hash = run([*FFMPEG, "-i", str(path), "-map", "0:a:0", "-c:a", "pcm_s16le",
                      "-f", "hash", "-hash", "sha256", "-"], cwd).stdout.strip()
    return {
        "dimensions": [video["width"], video["height"]], "frames": frames,
        "video_start": float(video["start_time"]), "audio_start": float(audio["start_time"]),
        "audio_seconds": float(audio["duration"]), "audio_pcm_sha256": audio_hash.removeprefix("SHA256="),
        "bytes": path.stat().st_size, "sha256": digest(path),
    }


def benchmark(args):
    if args.frames < 1:
        raise ValueError("--frames must be positive")
    if args.captions.suffix.lower() != ".ass":
        raise ValueError("supply the exact compiled adaptive ASS captions")
    if not all(path.is_file() for path in [*args.scene, args.mix, args.captions]):
        raise ValueError("every input must be an existing file")
    scenes = [path.resolve() for path in args.scene]
    mix = args.mix.resolve()
    output = args.out.resolve()
    if REPO_ROOT / "runtime" not in output.parents:
        raise ValueError("--out must be inside this checkout's ignored runtime directory")
    validate_inputs(scenes, mix, args.fps, args.frames, output.parent if output.parent.exists() else REPO_ROOT)
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    input_digests = fingerprint(scenes, mix, args.captions)
    report = {"schema": 1, "status": "incomplete", "host": socket.gethostname(),
              "machine": platform.machine(), "ffmpeg": run(["ffmpeg", "-version"], output).stdout.splitlines()[0],
              "fps": args.fps, "frames": args.frames, "input_digests": input_digests, "arms": {}}
    commands = build_commands(args.fps, args.frames, mix)
    order = ("fused", "control") if args.fused_first else ("control", "fused")
    try:
        for arm in order:
            directory = output / arm
            directory.mkdir()
            shutil.copyfile(args.captions, directory / "captions.ass")
            (directory / "scenes.ffconcat").write_text(
                "ffconcat version 1.0\n" + "".join(map(concat_record, scenes)), encoding="utf-8"
            )
            timings = {}
            report["arms"][arm] = {"stage_seconds": timings}
            for stage, command in commands[arm]:
                start = time.monotonic()
                run([*FFMPEG, *command], directory)
                timings[stage] = time.monotonic() - start
            result = verify_output(directory / "review.mp4", args.fps, args.frames, directory)
            report["arms"][arm].update(result, wall_seconds=sum(timings.values()), intermediate_bytes=sum(
                path.stat().st_size for path in directory.glob("*.mp4") if path.name != "review.mp4"
            ))
        control, fused = (report["arms"][arm] for arm in ("control", "fused"))
        invariants = ["dimensions", "frames", "video_start", "audio_start", "audio_seconds", "audio_pcm_sha256"]
        report["match"] = {name: control[name] == fused[name] for name in invariants}
        report["match"]["inputs_unchanged"] = input_digests == fingerprint(scenes, mix, args.captions)
        report["render_time_ratio"] = control["wall_seconds"] / fused["wall_seconds"]
        similarity = run(["ffmpeg", "-nostdin", "-hide_banner", "-i", "control/review.mp4",
                          "-i", "fused/review.mp4", "-lavfi", "ssim", "-an", "-f", "null", "-"], output)
        scores = re.findall(r"\bAll:([\d.]+)", similarity.stderr)
        report["video_ssim_vs_control"] = float(scores[-1]) if scores else None
        report["status"] = "structural-pass" if all(report["match"].values()) and scores else "failed"
        return report["status"] == "structural-pass"
    finally:
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", type=Path, required=True, action="append", help="ordered, normalized silent plate; repeat")
    parser.add_argument("--mix", type=Path, required=True, help="frozen PCM episode mix")
    parser.add_argument("--captions", type=Path, required=True, help="frozen adaptive ASS captions")
    parser.add_argument("--fps", type=int, choices=(24, 30), required=True)
    parser.add_argument("--frames", type=int, required=True, help="authored total frame count")
    parser.add_argument("--out", type=Path, required=True, help="fresh directory below ignored runtime/")
    parser.add_argument("--fused-first", action="store_true", help="reverse execution order on the repeat run")
    args = parser.parse_args()
    try:
        passed = benchmark(args)
    except (ValueError, OSError, KeyError) as error:
        print(error, file=sys.stderr)
        return 2
    print(args.out / "report.json")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
