import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


TOOL = Path(__file__).resolve().parents[1]
ROOT = TOOL.parents[1]
ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 180
PlayResY: 320
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,18,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,12,12,16,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.15,0:00:00.85,Default,,0,0,0,,Portrait smoke test
"""


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
class MatrixTest(unittest.TestCase):
    def test_portrait_matrix(self):
        rustc = shutil.which(os.environ.get("YT_LAB_RUSTC", "rustc"))
        if not rustc:
            self.skipTest("rustc is required for the matrix")
        runtime = ROOT / "runtime"
        runtime.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=runtime) as temporary:
            directory = Path(temporary)
            for index, source in enumerate(("testsrc2=size=180x320:rate=24", "smptebars=size=180x320:rate=24")):
                self.ffmpeg("-f", "lavfi", "-i", source, "-frames:v", "12", "-pix_fmt", "yuv420p",
                            "-c:v", "libx264", "-threads:v", "1", str(directory / f"plate-{index}.mp4"))
            self.ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1", "-ac", "2",
                        "-c:a", "pcm_s16le", str(directory / "mix.wav"))
            (directory / "captions.ass").write_text(ASS, encoding="utf-8")
            (directory / "scenes.txt").write_text("plate-0.mp4\nplate-1.mp4\n", encoding="utf-8")
            out = directory / "matrix"
            result = subprocess.run(
                [sys.executable, str(TOOL / "matrix.py"), "--scene-list", str(directory / "scenes.txt"),
                 "--mix", str(directory / "mix.wav"), "--captions", str(directory / "captions.ass"),
                 "--fps", "24", "--frames", "24", "--out", str(out), "--case", "synthetic",
                 "--threads", "1", "--rustc", rustc], capture_output=True, text=True, timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads((out / "report.json").read_text())
            self.assertEqual(report["status"], "structural-pass")
            self.assertEqual(report["source_dimensions"], [180, 320])
            self.assertEqual(report["rounds"][0]["order"], report["rounds"][1]["order"][::-1])
            self.assertEqual(len(report["median_wall_seconds"]), 4)
            for row in report["rounds"]:
                self.assertEqual(len(row["arms"]["python-control"]["stage_seconds"]), 3)
                self.assertEqual(len(row["arms"]["rust-fused"]["stage_seconds"]), 1)
                self.assertEqual(row["arms"]["python-fused"]["decoded_video"], row["arms"]["rust-fused"]["decoded_video"])

    @staticmethod
    def ffmpeg(*args):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-filter_threads", "1", *args], check=True, timeout=20)
