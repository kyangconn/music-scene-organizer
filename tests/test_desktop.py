"""Exercise the launcher using temporary directories and simulated analysis."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import mso_analyzer  # noqa: E402
from mso_analyzer import desktop  # noqa: E402


class DesktopTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.music = self.base / "原曲 音楽 # 🎧"
        self.music.mkdir()
        self.out = self.base / "报告 & 试听"

    def test_unicode_default_and_quoted_paths(self):
        self.assertEqual(desktop.default_out(self.music), self.base / "原曲 音楽 # 🎧 - Scenes")
        self.assertEqual(desktop._path(f'  "{self.music}" '), self.music)
        with self.assertRaises(ValueError):
            desktop._path('""')

    def test_reject_invalid_paths_before_scan(self):
        blocked = self.base / "file"
        blocked.write_bytes(b"keep")
        with patch.object(desktop, "Workspace") as workspace:
            for source, output in (
                (self.music, self.music / "bad"),
                (self.music, blocked),
                (blocked, self.out),
                (self.base / "missing", self.out),
            ):
                with self.subTest(source=source, output=output), self.assertRaises(ValueError):
                    desktop.process(source, output, False)
            workspace.assert_not_called()
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.music.iterdir()), [])
        self.assertEqual(blocked.read_bytes(), b"keep")

    def test_ffmpeg_picker_recovers_from_invalid_override(self):
        # Neither the test nor the picker should run the selected file.
        bad = self.base / "other.exe"
        bad.touch()
        good = self.base / "本机 工具" / "ffmpeg.exe"
        good.parent.mkdir()
        good.touch(mode=0o700)
        with patch.dict(os.environ, MSO_FFMPEG=str(self.base / "missing")):
            self.assertFalse(desktop._ffmpeg_ready())
            with self.assertRaises(ValueError):
                desktop._set_ffmpeg(str(bad))
            desktop._set_ffmpeg(str(good))
            self.assertTrue(desktop._ffmpeg_ready())
            self.assertEqual(Path(desktop.decoder.ffmpeg()), good)

    def test_models_status_distinguishes_dsp_and_incomplete_install(self):
        fake = SimpleNamespace(DIRECTORY=self.base, FILES=("first", "second"))
        with patch.object(mso_analyzer, "models", fake, create=True):
            self.assertIn("仅使用 DSP", desktop._model_status())
            (self.base / "first").touch()
            self.assertIn("不完整", desktop._model_status())
            (self.base / "second").touch()
            self.assertIn("Jamendo", desktop._model_status())

    def test_batch_unicode_progress_and_options(self):
        def run(root, out, xspf, notify):
            self.assertEqual((root, out, xspf), (self.music, self.out, True))
            notify("分析声音", 1, 2, "雨 🎧")
            return out / "scenes.html", 2, 0, 1

        stderr = io.StringIO()
        stdout = io.TextIOWrapper(io.BytesIO(), encoding="gbk")
        with (
            patch.object(desktop, "process", run),
            stdout,
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            code = desktop.main(["--batch", f'"{self.music}"', "--out", str(self.out), "--xspf"])
            self.assertEqual(code, 0)
            self.assertIn(str(self.out / "scenes.html"), stdout.buffer.getvalue().decode("utf-8"))
        self.assertIn("50%", stderr.getvalue())
        self.assertIn("雨 🎧", stderr.getvalue())

    def test_batch_failure_without_console_or_tk(self):
        with patch.object(desktop, "window") as window, patch.object(desktop, "process") as process:
            with redirect_stderr(None), redirect_stdout(None):
                self.assertEqual(desktop.main(["--batch"]), 2)
                process.side_effect = FileNotFoundError("FFmpeg")
                self.assertEqual(desktop.main(["--batch", str(self.music)]), 2)
                process.side_effect = None
                process.return_value = (self.out / "scenes.html", 0, 2, 0)
                self.assertEqual(desktop.main(["--batch", str(self.music)]), 1)
            errors = io.StringIO()
            process.side_effect = RuntimeError("模型不完整")
            with redirect_stderr(errors):
                self.assertEqual(desktop.main(["--batch", str(self.music)]), 2)
            self.assertIn("模型不完整", errors.getvalue())
            self.assertNotIn("Traceback", errors.getvalue())
            window.assert_not_called()

    def test_progress_and_cancellation_before_export(self):
        stages = []

        def simulate(progress, refine):
            self.assertTrue(refine)
            progress(0, 2, "模型")
            progress(2, 2, "结束")
            progress(0, 1, "补充采样")
            progress(1, 1, "结束")

        def notify(stage, *_):
            stages.append(stage)
            if stage.startswith("生成"):
                raise desktop.Stopped()

        with patch.object(desktop, "Workspace") as cls:
            ws = cls.return_value
            ws.tracks = [1, 2]
            ws.autosort.side_effect = simulate
            with self.assertRaises(desktop.Stopped):
                desktop.process(self.music, self.out, False, notify)
            ws.export.assert_not_called()
        self.assertIn("分析声音", stages)
        self.assertIn("补充分析", stages)
        self.assertFalse(self.out.exists())
