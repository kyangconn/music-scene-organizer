"""Offline inference for MTG's Discogs-EffNet and Jamendo mood/theme head.

The names, checksums and class order refer to the original MTG releases.
See analyzer/README.md for credits and the non-commercial model license.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

DIRECTORY = (Path(sys._MEIPASS) if getattr(sys, "frozen", False)
             else Path(__file__).resolve().parents[2]) / "models"
STYLE = "discogs-effnet-bsdynamic-1"
MOOD = "mtg_jamendo_moodtheme-discogs-effnet-1"
FILES = {
    STYLE + ".json": "a2e85b2e7372d5f8e0f35bdd6aeae1139f101087d183d0b2fb60b0ea0f01a0ff",
    STYLE + ".onnx": "a280825b334797cf677939db8cd5762c0392aedd0ca6415dbc1cd083f045e43c",
    MOOD + ".json": "d62cd90263e4d613fa7fcce7a831e339450394794af63685f96e065c1a896ab0",
    MOOD + ".onnx": "7d6270acaa5f4bba4b115a0d6849aca05ed6bd153dcb6d9da4f6ab9f99ef10ff",
}


def _filters() -> np.ndarray:
    """96 overlapping Slaney mel triangles, normalized to unit area in Hz."""
    step = np.log(6.4) / 27
    mel = np.linspace(0, 15 + np.log(8) / step, 98)
    hz = np.where(mel <= 15, mel * 1000 / 15, 1000 * np.exp(step * (mel - 15)))
    bins = np.fft.rfftfreq(512, 1 / 16000)[:, None]
    up = (bins - hz[:-2]) / (hz[1:-1] - hz[:-2])
    down = (hz[2:] - bins) / (hz[2:] - hz[1:-1])
    return (np.minimum(up, down).clip(0) * 2 / (hz[2:] - hz[:-2])).astype(np.float32)


_MEL = _filters()
_HANN = np.hanning(512).astype(np.float32)


def patches(samples: np.ndarray) -> np.ndarray:
    """16 kHz mono PCM to MusiCNN log-mel input. Never join disjoint excerpts."""
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(samples, 256), 512)[::256]
    power = np.abs(np.fft.rfft(frames * _HANN, axis=1)) ** 2
    mel = np.log10(1 + 10000 * (power.astype(np.float32) @ _MEL))
    if len(mel) < 128:
        return np.resize(mel, (1, 128, 96))
    # At most three non-overlapping patches per 6.2 s excerpt.
    starts = np.linspace(0, len(mel) - 128, len(mel) // 128, dtype=int)
    return np.stack([mel[i:i + 128] for i in starts])


class Models:
    def __init__(self, directory: Path):
        import onnxruntime as ort

        for filename, digest in FILES.items():
            path = directory / filename
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise RuntimeError(f"模型文件缺失或校验失败，请重新安装模型。{filename}")
        self.styles = json.loads((directory / (STYLE + ".json")).read_bytes())["classes"]
        self.moods = json.loads((directory / (MOOD + ".json")).read_bytes())["classes"]
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")

        def load(name):
            return ort.InferenceSession(str(directory / (name + ".onnx")), options,
                                        providers=["CPUExecutionProvider"])

        self.encoder, self.head = load(STYLE), load(MOOD)

    def predict(self, windows: list[np.ndarray]) -> list[dict]:
        chunks = [patches(samples) for samples in windows]
        try:
            styles, embeddings = self.encoder.run(
                ["activations", "embeddings"], {"melspectrogram": np.concatenate(chunks)}
            )
            moods, = self.head.run(["activations"], {"embeddings": embeddings})
        except Exception as exc:
            raise RuntimeError(f"ONNX 推理失败。{exc}") from exc
        if not (np.isfinite(styles).all() and np.isfinite(moods).all()):
            raise ValueError("模型未能提取有效音频特征")
        result = []
        start = 0
        for chunk in chunks:
            end = start + len(chunk)
            # Keep the strongest styles plus all moods for transparent re-scoring.
            style = styles[start:end].mean(axis=0)
            mood = moods[start:end].mean(axis=0)
            result.append({
                "styles": {self.styles[i]: round(float(style[i]), 6)
                           for i in np.argsort(-style)[:40]},
                "moods": {self.moods[i]: round(float(mood[i]), 6) for i in np.argsort(-mood)},
            })
            start = end
        return result
