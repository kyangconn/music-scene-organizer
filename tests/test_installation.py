"""Offline installation, version and model verification contracts."""

import hashlib
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mso_analyzer import __version__, cli, decoder, model_files


class InstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.folder = self.base / "模型"
        self.digest = hashlib.sha256(b"expected").hexdigest()
        self.target = self.folder / "example.onnx"

    def test_version(self):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as exit:
            cli.main(["--version"])
        self.assertEqual(exit.exception.code, 0)
        self.assertEqual(output.getvalue().strip(), f"mso {__version__}")

    def test_default_models_command_is_offline(self):
        with (
            patch.dict(os.environ, MSO_MODEL_DIR=str(self.folder)),
            patch.object(model_files, "urlopen") as download,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(model_files.directory(), self.folder)
            self.assertEqual(cli.main(["models"]), 2)
            self.assertEqual(cli.main(["models", "--verify"]), 2)
            download.assert_not_called()
            self.assertFalse(self.folder.exists())

    def test_partial_install_verifies_before_replacing(self):
        self.folder.mkdir()
        self.target.write_bytes(b"old")
        with (
            patch.object(model_files, "FILES", {self.target.name: self.digest}),
            patch.object(model_files, "urlopen") as download,
            redirect_stderr(io.StringIO()),
        ):
            download.return_value = io.BytesIO(b"bad")
            with self.assertRaisesRegex(RuntimeError, "校验失败"):
                model_files.ensure(self.folder, download=True)
            self.assertEqual(self.target.read_bytes(), b"old")
            download.return_value = io.BytesIO(b"expected")
            model_files.ensure(self.folder, download=True)
            self.assertEqual(self.target.read_bytes(), b"expected")
            model_files.ensure(self.folder, download=True)
            model_files.ensure(self.folder)
            self.assertEqual(download.call_count, 2)

    def test_installed_and_frozen_paths(self):
        with patch.dict(os.environ, {}, clear=True):
            variable = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"
            os.environ[variable] = str(self.base)
            module = self.base / "lib/site-packages/mso_analyzer/model_files.py"
            with patch.object(model_files, "__file__", str(module)):
                self.assertEqual(model_files.directory(), self.base / "mso/models")
            with (
                patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "_MEIPASS", str(self.base), create=True),
            ):
                self.assertEqual(model_files.directory(), self.base / "models")
                sibling = self.base / "ffmpeg.exe"
                sibling.touch()
                with patch.object(sys, "executable", str(self.base / "MusicScene.exe")):
                    self.assertEqual(decoder.ffmpeg(), str(sibling))
                    os.environ["MSO_FFMPEG"] = str(self.base / "missing")
                    with self.assertRaisesRegex(FileNotFoundError, "MSO_FFMPEG"):
                        decoder.ffmpeg()
