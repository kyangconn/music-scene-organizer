"""Locations and integrity checks shared by the installer, CLI and inference."""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from urllib.request import urlopen

from .export import atomic_write

STYLE = "discogs-effnet-bsdynamic-1"
MOOD = "mtg_jamendo_moodtheme-discogs-effnet-1"
FILES = {
    STYLE + ".json": "a2e85b2e7372d5f8e0f35bdd6aeae1139f101087d183d0b2fb60b0ea0f01a0ff",
    STYLE + ".onnx": "a280825b334797cf677939db8cd5762c0392aedd0ca6415dbc1cd083f045e43c",
    MOOD + ".json": "d62cd90263e4d613fa7fcce7a831e339450394794af63685f96e065c1a896ab0",
    MOOD + ".onnx": "7d6270acaa5f4bba4b115a0d6849aca05ed6bd153dcb6d9da4f6ab9f99ef10ff",
}


def directory() -> Path:
    override = os.environ.get("MSO_MODEL_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "models"
    project = Path(__file__).resolve().parents[2]
    if (project / "src/mso_analyzer").resolve() == Path(__file__).resolve().parent:
        return project / "models"
    data = os.environ.get("LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME")
    return (Path(data) if data else Path.home() / ".local/share") / "mso" / "models"


def _matches(target: Path, digest: str) -> bool:
    if not target.is_file():
        return False
    with target.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def ensure(folder: Path, *, download: bool = False) -> None:
    """Only an explicit installation request may use the network."""
    for name, digest in FILES.items():
        target = folder / name
        if _matches(target, digest):
            continue
        if not download:
            raise RuntimeError(f"模型文件缺失或校验失败。请运行 mso models --download。{target}")
        group = (
            "feature-extractors/discogs-effnet"
            if name.startswith(STYLE)
            else "classification-heads/mtg_jamendo_moodtheme"
        )
        url = f"https://essentia.upf.edu/models/{group}/{name}"
        print(f"下载 {name}", file=sys.stderr, flush=True)
        with urlopen(url, timeout=180) as response:
            content = response.read(20_000_000)
        if hashlib.sha256(content).hexdigest() != digest:
            raise RuntimeError(f"下载文件校验失败，原文件未变动。{name}")
        atomic_write(target, content)


def run(args) -> int:
    path = directory()
    print("MTG / Universitat Pompeu Fabra · CC BY-NC-SA 4.0 · https://essentia.upf.edu/models.html")
    ensure(path, download=args.download)
    print(f"已校验 {len(FILES)} 个文件 · {path}")
    return 0
