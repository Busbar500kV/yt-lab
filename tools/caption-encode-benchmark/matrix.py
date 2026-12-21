#!/usr/bin/env python3
"""Benchmark Python and Rust launchers with both existing finishing workflows."""

import argparse
import json
import os
import re
import shutil
import statistics
import sys
import time
from pathlib import Path

import bench


TOOL = Path(__file__).resolve().parent
ORDERS = (
    ("python-control", "python-fused", "rust-control", "rust-fused"),
    ("rust-fused", "rust-control", "python-fused", "python-control"),
    ("python-fused", "python-control", "rust-fused", "rust-control"),
    ("rust-control", "rust-fused", "python-control", "python-fused"),
)
INVARIANTS = ("dimensions", "frames", "video_start", "audio_start", "audio_seconds", "audio_pcm_sha256")


def command_vectors(stages, ffmpeg, threads):
    vectors = []
    for stage, arguments in stages:
        prefix = [ffmpeg, *bench.FFMPEG[1:]]
        if threads is not None:
            prefix.extend(("-filter_threads", str(threads)))
            if "libx264" in arguments:
                arguments = [*arguments[:-1], "-threads:v", str(threads), arguments[-1]]
        vectors.append((stage, [*prefix, *arguments]))
    return vectors


def render(launcher, vectors, directory):
    command = list(launcher)
    for index, (_, argv) in enumerate(vectors):
        if index:
            command.append("--next-stage")
        command.extend(argv)
    start = time.perf_counter_ns()
    result = bench.run(command, directory)
    wall = (time.perf_counter_ns() - start) / 1_000_000_000
    timings = [int(line) / 1_000_000_000 for line in result.stdout.splitlines()]
    if len(timings) != len(vectors) or any(seconds <= 0 for seconds in timings):
        raise ValueError("runner did not return one positive timing per stage")
    return {"wall_seconds": wall, "stage_seconds": dict(zip((name for name, _ in vectors), timings))}


def video_hash(path, cwd):
    return bench.run([*bench.FFMPEG, "-i", str(path), "-map", "0:v:0", "-an", "-c:v", "rawvideo",
                      "-threads:v", "1", "-f", "hash", "-hash", "sha256", "-"], cwd).stdout.strip()


def validate_round(round_data, root, fps, frames, dimensions):
    arms = round_data["arms"]
    outputs = {}
    for cell, result in arms.items():
        path = root / cell / "review.mp4"
        outputs[cell] = path
        result.update(bench.verify_output(path, fps, frames, root), decoded_video=video_hash(path, root))
    baseline = arms["python-control"]
    if baseline["dimensions"] != dimensions or any(baseline[k] != 0 for k in ("video_start", "audio_start")):
        raise ValueError("control output did not preserve source dimensions and zero stream starts")
    if any(result[k] != baseline[k] for result in arms.values() for k in INVARIANTS):
        raise ValueError("outputs differ in geometry, frame count, audio timing, or decoded PCM")
    for workflow in ("control", "fused"):
        if arms[f"python-{workflow}"]["decoded_video"] != arms[f"rust-{workflow}"]["decoded_video"]:
            raise ValueError(f"decoded pixels differ between language runners for {workflow}")
    ssim = bench.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(outputs["python-control"]),
                      "-i", str(outputs["python-fused"]), "-filter_complex_threads", "1", "-lavfi", "ssim",
                      "-an", "-f", "null", "-"], root)
    scores = re.findall(r"\bAll:([\d.]+)", ssim.stderr)
    if not scores:
        raise ValueError("FFmpeg returned no video SSIM score")
    round_data["ssim_control_vs_fused"] = float(scores[-1])
    round_data["structural_pass"] = True


def summarize(rounds):
    pairs = (
        ("rust-savings-control", "python-control", "rust-control"),
        ("rust-savings-fused", "python-fused", "rust-fused"),
        ("fused-savings-python", "python-control", "python-fused"),
        ("fused-savings-rust", "rust-control", "rust-fused"),
    )
    return {
        "median_wall_seconds": {
            cell: statistics.median(row["arms"][cell]["wall_seconds"] for row in rounds) for cell in ORDERS[0]
        },
        "paired_savings_percent": {
            label: [100 * (1 - row["arms"][candidate]["wall_seconds"] / row["arms"][control]["wall_seconds"])
                    for row in rounds] for label, control, candidate in pairs
        },
    }


def benchmark(args, scenes):
    if args.frames < 1 or (args.threads is not None and args.threads < 1):
        raise ValueError("frame and thread counts must be positive")
    if args.captions.suffix.lower() != ".ass" or not scenes:
        raise ValueError("supply ordered scene plates and compiled ASS captions")
    scenes = [path.resolve(strict=True) for path in scenes]
    mix, captions = (path.resolve(strict=True) for path in (args.mix, args.captions))
    output = args.out.resolve()
    if bench.REPO_ROOT / "runtime" not in output.parents:
        raise ValueError("--out must be inside this checkout's ignored runtime directory")
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    report = {"schema": 1, "status": "incomplete", "case": args.case, "fps": args.fps, "frames": args.frames,
              "thread_cap": args.threads, "rounds": []}
    report_path = output / "report.json"

    def checkpoint():
        temporary = report_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        temporary.replace(report_path)

    try:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise ValueError("FFmpeg is required")
        compiler = shutil.which(args.rustc)
        if not compiler:
            raise ValueError("rustc is required; supply a lab-local toolchain with --rustc")
        rust_runner = output / "runner"
        bench.run([compiler, "--edition=2021", "-O", str(TOOL / "runner.rs"), "-o", str(rust_runner)], output)
        launchers = {"python": [sys.executable, str(TOOL / "runner.py")], "rust": [str(rust_runner)]}
        report.update(ffmpeg=bench.run([ffmpeg, "-version"], output).stdout.splitlines()[0],
                      rust=bench.run([compiler, "--version"], output).stdout.strip(), python=sys.version.split()[0],
                      available_cpus=len(os.sched_getaffinity(0)))
        bench.validate_inputs(scenes, mix, args.fps, args.frames, output)
        video = bench.stream(bench.probe(scenes[0], output), "video")
        dimensions = [video["width"], video["height"]]
        hashes = bench.fingerprint(scenes, mix, captions)
        report.update(source_dimensions=dimensions, input_digests=hashes)
        commands = {workflow: command_vectors(stages, ffmpeg, args.threads)
                    for workflow, stages in bench.build_commands(args.fps, args.frames, mix).items()}
        playlist = "ffconcat version 1.0\n" + "".join(map(bench.concat_record, scenes))

        for index, order in enumerate(ORDERS[:args.rounds], 1):
            root = output / f"round-{index}"
            row = {"order": order, "load_average": os.getloadavg(), "arms": {}}
            report["rounds"].append(row)
            for cell in order:
                if shutil.disk_usage(output).free < 2 * 1024 ** 3:
                    raise ValueError("available space fell below the lab's 2 GiB render reserve")
                directory = root / cell
                directory.mkdir(parents=True)
                shutil.copyfile(captions, directory / "captions.ass")
                (directory / "scenes.ffconcat").write_text(playlist, encoding="utf-8")
                language, workflow = cell.split("-")
                result = render(launchers[language], commands[workflow], directory)
                result["intermediate_bytes"] = sum(path.stat().st_size for path in directory.glob("*.mp4")
                                                   if path.name != "review.mp4")
                row["arms"][cell] = result
                print(f"round {index}: {cell} {result['wall_seconds']:.3f} s", flush=True)
                checkpoint()

        for index, row in enumerate(report["rounds"], 1):
            validate_round(row, output / f"round-{index}", args.fps, args.frames, dimensions)
        if hashes != bench.fingerprint(scenes, mix, captions):
            raise ValueError("frozen inputs changed during the experiment")
        report.update(summarize(report["rounds"]), status="structural-pass")
    except (ValueError, OSError, KeyError) as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        checkpoint()
    return report_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    authored = parser.add_mutually_exclusive_group(required=True)
    authored.add_argument("--scene", type=Path, action="append", help="ordered silent plate; repeat")
    authored.add_argument("--scene-list", type=Path, help="one plate path per line, relative to the list file")
    parser.add_argument("--mix", type=Path, required=True)
    parser.add_argument("--captions", type=Path, required=True)
    parser.add_argument("--fps", type=int, choices=(24, 30), required=True)
    parser.add_argument("--frames", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", choices=("synthetic", "historical-excerpt", "new-cut"), required=True)
    parser.add_argument("--rounds", type=int, choices=(2, 4), default=2)
    parser.add_argument("--threads", type=int, help="identical libx264 and simple filter thread cap for all arms")
    parser.add_argument("--rustc", default="rustc")
    args = parser.parse_args()
    try:
        scenes = args.scene
        if args.scene_list:
            scenes = [args.scene_list.parent / line for line in args.scene_list.read_text().splitlines() if line]
        print(benchmark(args, scenes))
    except (ValueError, OSError, KeyError) as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
