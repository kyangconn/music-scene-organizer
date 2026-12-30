"""Resolve a local FFmpeg executable without downloading anything at runtime."""

import shutil
import sys
from pathlib import Path


def ffmpeg() -> str:
    if getattr(sys, "frozen", False):
        bundled = Path(sys._MEIPASS) / "ffmpeg.exe"
        if bundled.is_file():
            return str(bundled)
    binary = shutil.which("ffmpeg")
    if not binary:
        raise FileNotFoundError("找不到 FFmpeg，请安装并加入 PATH，或使用带解码器的 Windows 版。")
    return binary
