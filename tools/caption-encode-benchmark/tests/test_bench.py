import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


TOOL = Path(__file__).resolve().parents[1]
RUNTIME = TOOL.parents[1] / "runtime" / "caption-encode-benchmark"
ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 320
PlayResY: 180

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,18,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,15,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.25,0:00:01.50,Default,,0,0,0,,Timed across two plates
"""


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg and FFprobe")
class BenchmarkTest(unittest.TestCase):
    def test_two_plates_and_real_caption_encode_keep_audio_and_frame_clock(self):
        RUNTIME.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=RUNTIME) as folder:
            root = Path(folder)
            for name, source in (("first's plate.mp4", "testsrc2=s=320x180:r=24:d=1"),
                                 ("second.mp4", "color=navy:s=320x180:r=24:d=1")):
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-c:v", "libx264",
                                "-pix_fmt", "yuv420p", str(root / name)], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
                            str(root / "mix.wav")], check=True)
            (root / "captions.ass").write_text(ASS, encoding="utf-8")
            output = root / "paired"
            process = subprocess.run([
                sys.executable, str(TOOL / "bench.py"), "--scene", str(root / "first's plate.mp4"),
                "--scene", str(root / "second.mp4"), "--mix", str(root / "mix.wav"), "--captions", str(root / "captions.ass"),
                "--fps", "24", "--frames", "48", "--out", str(output), "--fused-first",
            ], capture_output=True, text=True)
            report = json.loads((output / "report.json").read_text()) if output.exists() else {}
            self.assertEqual(process.returncode, 0, (process.stderr, report))
            self.assertEqual(report["status"], "structural-pass")
            self.assertEqual(list(report["arms"]), ["fused", "control"])
            self.assertTrue(all(report["match"].values()))
            self.assertGreater(report["video_ssim_vs_control"], 0.85)
            self.assertFalse((output / "fused" / "uncaptioned.mp4").exists())


if __name__ == "__main__":
    unittest.main()
