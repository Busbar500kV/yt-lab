import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


TOOL = Path(__file__).resolve().parents[1]
RUNTIME = TOOL.parents[1] / "runtime" / TOOL.name


def frame_hash(path):
    result = subprocess.check_output([
        "ffmpeg", "-v", "error", "-ss", "2", "-i", str(path),
        "-frames:v", "1", "-f", "hash", "-",
    ], text=True)
    return result.strip()


class FootageOverlaySmokeTest(unittest.TestCase):
    def test_paired_renders_and_both_label_layers(self):
        RUNTIME.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=RUNTIME) as directory:
            work = Path(directory)
            for source, size in (("map.mp4", "320x180"), ("object.mp4", "180x320")):
                subprocess.run([
                    "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={size}:rate=30", "-t", "4", "-c:v",
                    "libx264", "-threads", "2", str(work / source),
                ], check=True)
            spec = work / "spec.json"
            spec.write_bytes((TOOL / "fixtures" / "example.json").read_bytes())
            out = work / "render"
            subprocess.run([sys.executable, str(TOOL / "bench.py"), "--spec", str(spec),
                            "--out", str(out)], check=True)
            report = json.loads((out / "report.json").read_text())
            for name, expected_size in (("map", (320, 180)), ("outline", (180, 320))):
                with self.subTest(scene=name):
                    scene = report["scenes"][name]
                    self.assertEqual((scene["width"], scene["height"]), expected_size)
                    self.assertEqual(scene["frames"], 120)
                    self.assertEqual([trial["order"] for trial in scene["trials"]],
                                     [["baseline", "clean"], ["clean", "baseline"]])
                    for trial in scene["trials"]:
                        self.assertGreater(trial["baseline"]["wall_s"], 0)
                        self.assertGreater(trial["clean"]["peak_rss_mib"], 0)
                        self.assertAlmostEqual(trial["extra_wall_s"],
                                               trial["clean"]["wall_s"] - trial["baseline"]["wall_s"])
                    files = out / name
                    clean = frame_hash(files / scene["clean_master"])
                    self.assertEqual(clean, frame_hash(files / "clean-2.mp4"))
                    self.assertEqual(4, len({frame_hash(files / "baseline-1.mp4"), clean,
                                             frame_hash(files / "en.mp4"),
                                             frame_hash(files / "si.mp4")}))


if __name__ == "__main__":
    unittest.main()
