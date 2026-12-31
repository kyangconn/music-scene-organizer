"""Exercise the actual pipeline on diagnostic signals. No musical test data."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from mutagen.id3 import TALB, TCON, TIT2, TPE1
from mutagen.wave import WAVE

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mso_analyzer import export, report, workspace


def fixtures(folder: Path, count: int):
    """Sustained carriers, intermittent noise, changing spectra and bass impulses."""
    folder.mkdir(parents=True)
    for i in range(count):
        kind = i % 4
        rate = 16000
        t = np.arange(rate * (30 if i % 50 == 0 else 5)) / rate
        noise = np.random.default_rng(i).standard_normal(len(t))
        frequency = 220 + i % 150
        phase = (t + 0.1) % (0.31 + i % 25 / 100)
        if kind == 0:
            x = np.sin(2 * np.pi * frequency * t)
        elif kind == 1:
            x = noise * np.exp(-phase * 18)
        elif kind == 2:
            x = np.sin(2 * np.pi * (t * frequency + t**2 * 9)) * (0.55 + 0.4 * np.sin(4.2 * t))
        else:
            x = np.sin(2 * np.pi * (50 + i % 21) * t) * np.exp(-phase * 14)
        path = folder / f"测试 #{i:04d} & {kind}.wav"
        with wave.open(str(path), "wb") as f:
            f.setparams((1, 2, rate, 0, "NONE", ""))
            f.writeframes((x * 5400).astype("<i2").tobytes())
        if i % 7 != 0:
            wav = WAVE(path)
            wav.add_tags()
            wav.tags.add(TALB(encoding=3, text="诊断样本"))
            wav.tags.add(TPE1(encoding=3, text="Test Signal"))
            wav.tags.add(
                TIT2(
                    encoding=3,
                    text=f"{('持续载波', '噪声脉冲', '频率扫描', '低频脉冲')[kind]} {i:04d}",
                )
            )
            # Vary the tags independently of the signal family.
            if i % 7 in (2, 3, 4):
                wav.tags.add(TCON(encoding=3, text=("OST", "House", "Electronic")[i % 3]))
            wav.save()


def fingerprint(folder):
    return {
        p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        for p in folder.iterdir()
    }


def run(base: Path, count: int):
    base = base.resolve()  # Expand Windows short names before comparing paths.
    root, out = base / "input", base / "output"
    fixtures(root, count)
    (root / "损坏.mp3").write_bytes(b"invalid")
    before = fingerprint(root)

    for cached in (False, True):
        start = time.monotonic()
        ws = workspace.Workspace(root, out, state=out / "mso-state.db")
        ws.autosort(lambda i, n, name: print(i, n, name, flush=True) if i % 200 == 0 else None)
        written = ws.export(
            export.ExportSettings(m3u8=True, xspf=True, output_dir=out / "playlists")
        )
        export.atomic_write(out / "scenes.html", report.render(ws, written))
        playlists = [p for p in written if p.suffix == ".m3u8"]
        locations = [
            (p.parent / line).resolve()
            for p in playlists
            for line in p.read_text(encoding="utf-8").splitlines()[1:]
        ]
        assert len(locations) == len(set(locations)) == count
        assert set(locations) == set(root.glob("*.wav"))
        assert len(ws.errors) == 1 and not ws.library.review
        assert ws.audio_hits == (count if cached else 0)
        assert before == fingerprint(root)
        print(
            json.dumps(
                dict(
                    elapsed=round(time.monotonic() - start, 2),
                    engine=ws.engine,
                    audio_cached=ws.audio_hits,
                    no_genre=sum(not e.track.genres for e in ws.library.entries),
                    errors=len(ws.errors),
                    weak=sum(v["weak"] for v in ws.audio.values()),
                    scenes={k: len(v) for k, v in ws.library.by_preset.items()},
                ),
                ensure_ascii=False,
            ),
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=32)
    parser.add_argument("--keep", type=Path, help="new directory for disposable test data")
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be positive")
    if args.keep:
        if args.keep.exists():
            parser.error("--keep requires a new directory")
        run(args.keep.resolve(), args.count)
    else:
        with TemporaryDirectory() as temp:
            run(Path(temp), args.count)
