"""Time two optional, text-free overlays on short, local footage clips."""
import argparse
import json
import math
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path


VERSION = "0.1.0"
TOOL = "footage-overlay-benchmark"
RUNTIME = Path(__file__).resolve().parents[2] / "runtime"
FONTS = {"en": "DejaVu Sans", "si": "Noto Sans Sinhala"}


def probe(source, *, count_frames=False):
    count = ["-count_frames"] if count_frames else []
    entries = "width,height,avg_frame_rate,nb_read_frames,pix_fmt,codec_name,start_time"
    result = subprocess.check_output([
        "ffprobe", "-v", "error", *count, "-select_streams", "v:0",
        "-show_entries", f"stream={entries}", "-of", "json", str(source),
    ], text=True)
    streams = json.loads(result)["streams"]
    if not streams:
        raise ValueError(f"No video stream in {source}")
    return streams[0]


def coordinates(raw, minimum):
    points = [tuple(point) for point in raw]
    if len(points) < minimum or any(
        len(point) != 2 or not all(0 <= value <= 1 for value in point)
        for point in points
    ):
        raise ValueError("Use normalized x/y pairs between 0 and 1")
    return points


def ass_time(centiseconds):
    seconds, cs = divmod(centiseconds, 100)
    minutes, sec = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours}:{minute:02}:{sec:02}.{cs:02}"


def ass_event(start, end, body, *, layer=0):
    return f"Dialogue: {layer},{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{body}\n"


def ass_header(width, height, font):
    size = max(16, round(height * 0.046))
    return (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\n"
        "ScaledBorderAndShadow: yes\nYCbCr Matrix: None\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font},{size},&H00FFFFFF,&H00FFFFFF,&H001A1A1A,&H00000000,"
        "-1,0,0,0,100,100,0,0,1,2,0,2,12,12,12,1\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def drawing(points, width, height, tags, *, close=False):
    pixels = [(round(x * (width - 1)), round(y * (height - 1))) for x, y in points]
    if close:
        pixels.append(pixels[0])
    x, y = pixels[0]
    rest = " ".join(f"{px} {py}" for px, py in pixels[1:])
    return r"{\an7\pos(0,0)\p1" + tags + f"}}m {x} {y} l {rest}" + r"{\p0}"


def color(config, key, default):
    rgb = config.get("colors", {}).get(key, default)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", rgb):
        raise ValueError("Overlay colors must use #RRGGBB")
    return f"&H{rgb[5:7]}{rgb[3:5]}{rgb[1:3]}&"


def interpolate(start, end, progress):
    return tuple(a + (b - a) * progress for a, b in zip(start, end, strict=True))


def outline_events(config, width, height, fps, frames):
    anchors = [(item["frame"], coordinates(item["polygon"], 3))
               for item in config["keyframes"]]
    if (len(anchors) < 2 or anchors[0][0] != 0 or anchors[-1][0] != frames - 1
            or any(type(frame) is not int for frame, _ in anchors)
            or any(a[0] >= b[0] for a, b in zip(anchors, anchors[1:]))
            or len({len(points) for _, points in anchors}) != 1):
        raise ValueError("Outline needs increasing keyframes from 0 to the last frame "
                         "with the same number and order of polygon vertices")
    stroke = max(2, round(height / 180))
    tags = rf"\1a&HFF&\3c{color(config, 'outline', '#A6ECFF')}\3a&H00&\bord{stroke}\shad0"
    for (first, begin), (last, finish) in zip(anchors, anchors[1:]):
        stop = last + int(last == frames - 1)
        for frame in range(first, stop):
            progress = (frame - first) / (last - first)
            polygon = [interpolate(a, b, progress) for a, b in zip(begin, finish)]
            yield ass_event(frame * 100 // fps, (frame + 1) * 100 // fps,
                            drawing(polygon, width, height, tags, close=True))


def map_events(config, width, height, fps, frames):
    shade = coordinates(config["shade"], 3)
    route = coordinates(config["route"], 2)
    lengths = [math.dist((a[0] * width, a[1] * height), (b[0] * width, b[1] * height))
               for a, b in zip(route, route[1:])]
    if any(length == 0 for length in lengths):
        raise ValueError("Route vertices must differ from their neighbors")
    total = sum(lengths)
    reveal_frames = frames * 3 // 4
    end = frames * 100 // fps
    shade_tags = rf"\1c{color(config, 'shade', '#3387AD')}\1a&H88&\bord0\shad0"
    yield ass_event(0, end, drawing(shade, width, height, shade_tags, close=True))
    route_tags = rf"\1c{color(config, 'route', '#FFE87B')}\bord0\shad0"
    for frame in range(1, reveal_frames + 1):
        remaining = total * frame / reveal_frames
        for index, length in enumerate(lengths):
            if remaining <= length or index == len(lengths) - 1:
                point = interpolate(route[index], route[index + 1], min(1, remaining / length))
                partial = [*route[:index + 1], point]
                break
            remaining -= length
        stop = end if frame == reveal_frames else (frame + 1) * 100 // fps
        for a, b in zip(partial, partial[1:]):
            dx, dy = (b[0] - a[0]) * width, (b[1] - a[1]) * height
            length = math.hypot(dx, dy)
            if length < 1:
                continue
            radius = max(1.5, height / 320)
            x, y = (dx / length * radius, dy / length * radius)
            # Filled segments preserve bends without closing the route into a polygon.
            offsets = [(-x - y, -y + x), (x - y, y + x),
                       (x + y, y - x), (-x + y, -y - x)]
            corners = [(p[0] + ox / width, p[1] + oy / height)
                       for p, (ox, oy) in zip((a, b, b, a), offsets)]
            yield ass_event(frame * 100 // fps, stop,
                            drawing(corners, width, height, route_tags, close=True), layer=1)


def build_labels(config, width, height, duration, work):
    for language, font in FONTS.items():
        match = subprocess.check_output(["fc-match", "-f", "%{family}", font], text=True)
        if font not in match.split(","):
            raise ValueError(f"Install the label font {font} before running")
        label = config["labels"][language]
        content = label["text"].strip()
        if not content or any(character in content for character in "{}\\\r\n"):
            raise ValueError("Labels must be plain, nonempty, single-line text")
        start = round(label["start"] * 100)
        end = round(label["end"] * 100)
        if not 0 <= start < end <= round(duration * 100):
            raise ValueError("Label cue must start and end inside the clip")
        event = ass_event(start, end, rf"{{\pos({width // 2},{round(height * 0.88)})}}" + content)
        (work / f"{language}.ass").write_text(ass_header(width, height, font) + event,
                                               encoding="utf-8")


def render(source, start, work, name, filters, fps, frames, threads):
    filename = f"{name}.mp4"
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
        "-threads", str(threads), "-ss", str(start), "-i", str(source),
        "-filter_threads", str(threads), "-map", "0:v:0", "-an",
        "-vf", ",".join([f"fps={fps}", "setsar=1", *filters, "format=yuv420p"]),
        "-frames:v", str(frames), "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-threads", str(threads), "-movflags", "+faststart", filename,
    ]
    with tempfile.TemporaryFile() as errors:
        started = time.perf_counter()
        with subprocess.Popen(command, cwd=work, stdout=subprocess.DEVNULL, stderr=errors) as job:
            # Linux reports this child's own maximum RSS in KiB, even for sequential trials.
            _, status, usage = os.wait4(job.pid, 0)
            job.returncode = os.waitstatus_to_exitcode(status)
        wall = time.perf_counter() - started
        if job.returncode:
            errors.seek(0)
            raise RuntimeError(f"{name} failed: {errors.read(8192).decode(errors='replace').strip()}")
    print(f"{work.name} {name}: {wall:.3f} s, {usage.ru_maxrss / 1024:.1f} MiB peak RSS",
          flush=True)
    return {"file": filename, "wall_s": wall, "user_s": usage.ru_utime,
            "system_s": usage.ru_stime, "peak_rss_mib": usage.ru_maxrss / 1024}


def assert_video(path, width, height, fps, frames):
    stream = probe(path, count_frames=True)
    if (stream["width"], stream["height"], Fraction(stream["avg_frame_rate"]),
        int(stream["nb_read_frames"]), stream["pix_fmt"], stream["codec_name"],
        float(stream["start_time"])) != (width, height, fps, frames, "yuv420p", "h264", 0.0):
        raise RuntimeError(f"Unexpected output frame count or video profile in {path}")


def benchmark_scene(spec, scene, work, fps, threads):
    work.mkdir()
    prep_started = time.perf_counter()
    config = spec[scene]
    source = (spec["directory"] / config["source"]).resolve()
    if not source.is_file():
        raise ValueError(f"Local footage is missing: {source}")
    start, duration = config.get("start", 0), config["seconds"]
    if not math.isfinite(start) or start < 0 or not 2 <= duration <= 8:
        raise ValueError("Provide a nonnegative source start and a duration of 2–8 seconds")
    frames = round(fps * duration)
    if not math.isclose(frames, fps * duration, abs_tol=1e-6):
        raise ValueError("Duration must align to a frame at the requested FPS")
    stream = probe(source)
    width, height = stream["width"], stream["height"]
    if (min(width, height) < 96 or width % 2 or height % 2
            or min(width, height) > 1080 or max(width, height) > 1920):
        raise ValueError("Use even-dimensioned footage up to 1080p landscape or portrait")
    make_events = map_events if scene == "map" else outline_events
    (work / "graphics.ass").write_text(
        ass_header(width, height, FONTS["en"])
        + "".join(make_events(config, width, height, fps, frames)), encoding="utf-8")
    build_labels(config, width, height, duration, work)
    prep_seconds = time.perf_counter() - prep_started

    def run(name, filters):
        return render(source, start, work, name, filters, fps, frames, threads)

    results = []
    for number, order in enumerate((("baseline", "clean"), ("clean", "baseline")), 1):
        trial = {}
        for arm in order:
            filters = ["ass=graphics.ass"] if arm == "clean" else []
            trial[arm] = run(f"{arm}-{number}", filters)
        base, clean = (trial[arm]["wall_s"] for arm in ("baseline", "clean"))
        memory = trial["clean"]["peak_rss_mib"] - trial["baseline"]["peak_rss_mib"]
        results.append({"order": order, **trial, "extra_wall_s": clean - base,
                        "extra_wall_pct": (clean - base) / base * 100,
                        "extra_peak_rss_mib": memory})
    localized = {lang: run(lang, ["ass=graphics.ass", f"ass={lang}.ass"]) for lang in FONTS}
    validation_started = time.perf_counter()
    for sample in [*(r[arm] for r in results for arm in ("baseline", "clean")),
                   *localized.values()]:
        assert_video(work / sample["file"], width, height, fps, frames)
    return {
        "width": width, "height": height, "frames": frames, "seconds": duration,
        "setup_wall_s": prep_seconds, "validation_wall_s": time.perf_counter() - validation_started,
        "trials": results, "localized": localized,
        "median_extra_wall_s": statistics.median(trial["extra_wall_s"] for trial in results),
        "median_extra_wall_pct": statistics.median(trial["extra_wall_pct"] for trial in results),
        "clean_master": "clean-1.mp4",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--fps", type=int, choices=(24, 30), default=30)
    parser.add_argument("--threads", type=int, choices=(1, 2, 3, 4), default=2)
    args = parser.parse_args()
    try:
        out = args.out.resolve()
        runtime = RUNTIME.resolve()
        if not out.is_relative_to(runtime / TOOL) or out == runtime / TOOL:
            raise ValueError(f"Choose a fresh run directory below {runtime / TOOL}")
        spec_file = args.spec.resolve()
        spec = json.loads(spec_file.read_text(encoding="utf-8"))
        spec["directory"] = spec_file.parent
        runtime.mkdir(exist_ok=True)
        if shutil.disk_usage(runtime).free < 2 * 1024**3:
            raise ValueError("The lab requires 2 GiB of free runtime storage")
        ffmpeg_version = subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0]
        out.mkdir(parents=True)
        report = {
            "version": VERSION, "started_utc": datetime.now(timezone.utc).isoformat(),
            "ffmpeg": ffmpeg_version, "platform": platform.platform(),
            "load_before": os.getloadavg(), "fps": args.fps, "threads": args.threads,
            "settings": "libx264 fast CRF 18 yuv420p, silent",
            "scenes": {},
        }
        for scene in ("map", "outline"):
            report["scenes"][scene] = benchmark_scene(spec, scene, out / scene, args.fps,
                                                       args.threads)
            result = report["scenes"][scene]
            print(f"{scene} median extra render time: {result['median_extra_wall_s']:+.3f} s "
                  f"({result['median_extra_wall_pct']:+.1f}%)", flush=True)
        report["load_after"] = os.getloadavg()
        report["completed_utc"] = datetime.now(timezone.utc).isoformat()
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    except (KeyError, TypeError, ValueError, OSError, RuntimeError,
            subprocess.CalledProcessError) as error:
        parser.exit(1, f"Benchmark failed: {error}\n")


if __name__ == "__main__":
    main()
