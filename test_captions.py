import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from automatic import plan, subtitles

SCRIPT = Path(__file__).with_name("bold_captions.py").resolve()
SRT = """1
00:00:00,100 --> 00:00:01,100
Hello world!

2
00:00:01,200 --> 00:00:02,000
Go!
"""


class Captions(unittest.TestCase):
    def test_srt(self):
        cues = plan(subtitles(SRT, 2), 2)
        self.assertEqual([c["text"] for c in cues], ["HELLO WORLD!", "GO!"])
        self.assertEqual(
            [(c["start"], c["stop"]) for c in cues], [(0.1, 1.1), (1.2, 2)]
        )
        with self.assertRaises(ValueError):
            list(subtitles(SRT.replace("01,200", "01,000"), 2))

    def test_pause(self):
        cues = plan([[("ONE", 0.2, 0.4), ("TWO", 1.6, 2)]], 2, lead=0.16)
        self.assertEqual(cues[0]["stop"], 0.8)
        self.assertEqual(cues[1]["start"], 1.44)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=s=180x320:r=25:d=2",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=d=2",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    "clip.mp4",
                ],
                cwd=root,
                check=True,
            )

            def run(*args, success=True):
                result = subprocess.run(
                    [sys.executable, SCRIPT, "clip.mp4", *args],
                    cwd=root,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(
                    result.returncode == 0, success, result.stdout + result.stderr
                )

            (root / "speech.srt").write_text(SRT)
            run(
                "--srt",
                "speech.srt",
                "--save-cues",
                "edit.json",
                "--output",
                "result.mp4",
            )
            self.assertGreater((root / "result.mp4").stat().st_size, 0)
            run("edit.json")
            run("edit.json", "--output", "clip.mp4", success=False)
            (root / "speech.txt").write_text("Hello world!")
            run("--transcript", "speech.txt")
            (root / "words.json").write_text(
                json.dumps([["HELLO", 0.1, 0.5], ["WORLD", 0.6, 1.5]])
            )
            run("--words", "words.json")
            run("edit.json", "--words", "words.json", success=False)
