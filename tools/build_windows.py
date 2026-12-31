"""Produce a single GUI executable with the verified ONNX models."""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mso_analyzer.model_files import FILES, ensure


def build() -> Path:
    if (
        sys.platform != "win32"
        or platform.machine().lower() not in {"amd64", "x86_64"}
        or sys.maxsize < 2**32
    ):
        raise SystemExit("Build this target on Windows x64 with 64-bit Python.")
    models = ROOT / "models"
    ensure(models)
    stage = ROOT / "build" / "windows"
    stage.mkdir(parents=True, exist_ok=True)
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        "--name",
        "MusicScene",
        "--distpath",
        str(stage),
        "--specpath",
        str(stage),
        "--workpath",
        str(stage / "work"),
        "--paths",
        str(ROOT / "src"),
        "--add-data",
        f"{ROOT / 'src/mso_analyzer/report.html'}:mso_analyzer",
        "--exclude-module",
        "mutagen",
        "--exclude-module",
        "pytest",
    ]
    for name in FILES:
        args.extend(["--add-data", f"{models / name}:models"])
    args.append(str(ROOT / "tools/launcher.py"))
    env = dict(os.environ, PYINSTALLER_CONFIG_DIR=str(stage / "cache"))
    env.pop("PYTHONPATH", None)
    subprocess.run(args, check=True, cwd=ROOT, env=env)
    return stage / "MusicScene.exe"


if __name__ == "__main__":
    print(build())
