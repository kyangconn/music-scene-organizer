"""Locate a separately installed FFmpeg. Never download or run a shell."""

import os
import shutil
import sys
from pathlib import Path


def ffmpeg() -> str:
    override = os.environ.get("MSO_FFMPEG")
    if override:
        path = Path(override).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return str(path.resolve())
        raise FileNotFoundError(f"MSO_FFMPEG 未指向可执行文件，请检查 {path}")
    if getattr(sys, "frozen", False):
        sibling = Path(sys.executable).with_name("ffmpeg.exe")
        if sibling.is_file():
            return str(sibling)
    binary = shutil.which("ffmpeg")
    if not binary:
        raise FileNotFoundError("找不到 FFmpeg，请安装后加入 PATH 或设置 MSO_FFMPEG。")
    return str(Path(binary).resolve())
