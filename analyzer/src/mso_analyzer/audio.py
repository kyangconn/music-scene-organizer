"""Audio evidence from a pretrained language-audio model (CLAP).

This is the layer that answers the question tags cannot. In the library this was
built for, 786 of 1376 tracks carry no genre tag at all, so no amount of alias
mapping will classify them; the sound itself has to vote.

Design:

* **Several segments per track, not the whole file.** Electronic music often
  opens with a quiet intro and drops later, so sampling only the beginning
  would systematically misread a library. Segments are spread across the track
  and their embeddings averaged.
* **Several prompts per preset.** A single phrase is brittle; the model's
  preference for a phrasing becomes the label. Prompts are averaged instead.
* **Decode with ffmpeg.** One battle-tested decoder covers every format in a
  library rather than one Python decoder per container.

The output is evidence, not a verdict: scores feed the same weighted decision
the tag rules use, and anything without a clear winner abstains.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

#: CLAP was trained at 48 kHz mono.
SAMPLE_RATE = 48_000

#: Length of one analysed segment.
SEGMENT_SECONDS = 10.0

#: Where the segments are taken from, as a fraction of total duration. The very
#: start is avoided on purpose: intros are unrepresentative.
SEGMENT_POSITIONS = (0.2, 0.5, 0.8)

#: Prompts per preset, in English: CLAP's text encoder is English-trained.
#: Several phrasings per preset keep one wording from deciding the label.
PRESET_PROMPTS: dict[str, tuple[str, ...]] = {
    "calm_flow": (
        "calm ambient music",
        "quiet relaxing instrumental music",
        "downtempo chillout music",
        "peaceful atmospheric music with soft textures",
    ),
    "kinetic_pulse": (
        "energetic electronic dance music",
        "upbeat drum and bass",
        "driving electro house music",
        "fast rhythmic electronic music",
    ),
    "cosmic_drift": (
        "trance music",
        "progressive house music",
        "synthwave with spacey synthesizers",
        "hypnotic repetitive electronic music",
    ),
    "bass_impact": (
        "heavy dubstep with aggressive bass",
        "hardstyle music",
        "intense bass drop",
        "aggressive loud electronic music",
    ),
}


@dataclass
class AudioEvidence:
    """What the model heard in one track."""

    path: Path
    scores: dict[str, float] = field(default_factory=dict)
    segments: int = 0
    duration: float = 0.0
    error: str | None = None

    @property
    def best(self) -> str | None:
        if not self.scores:
            return None
        return max(self.scores, key=lambda preset: self.scores[preset])

    @property
    def confidence(self) -> float:
        """Share of the winning preset, in 0..1."""
        if not self.scores:
            return 0.0
        return self.scores[self.best]  # type: ignore[index]


def probe_duration(path: Path) -> float:
    """Read a track's duration in seconds, or 0 when it cannot be determined."""
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0


def decode_segment(path: Path, start: float, seconds: float = SEGMENT_SECONDS) -> np.ndarray | None:
    """Decode one mono float32 segment, or None when the file cannot be read."""
    result = subprocess.run(
        [
            "ffmpeg", "-v", "error",
            "-ss", f"{max(start, 0.0):.3f}",
            "-t", f"{seconds:.3f}",
            "-i", str(path),
            "-f", "f32le", "-acodec", "pcm_f32le",
            "-ac", "1", "-ar", str(SAMPLE_RATE),
            "-",
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0 or not result.stdout:
        return None
    samples = np.frombuffer(result.stdout, dtype=np.float32)
    return samples if samples.size else None


def track_segments(path: Path, duration: float) -> list[np.ndarray]:
    """Decode the representative segments of one track."""
    if duration <= 0:
        duration = probe_duration(path)

    segments: list[np.ndarray] = []
    for position in SEGMENT_POSITIONS:
        start = max(duration * position - SEGMENT_SECONDS / 2, 0.0)
        samples = decode_segment(path, start)
        if samples is not None:
            segments.append(samples)
    if not segments:
        # Duration unknown and positioned reads failed: fall back to the start.
        samples = decode_segment(path, 0.0)
        if samples is not None:
            segments.append(samples)
    return segments


def _pooled(output):
    """Return the embedding tensor from a feature call.

    Recent transformers releases return a model-output object here and older
    ones a bare tensor, so both shapes are accepted.
    """
    pooled = getattr(output, "pooler_output", None)
    return pooled if pooled is not None else output


class ClapClassifier:
    """Zero-shot preset scoring with CLAP.

    The model and its text embeddings are built once and reused, because the
    text side is identical for every track.
    """

    def __init__(self, model_name: str = "laion/clap-htsat-unfused", device: str = "cuda") -> None:
        import torch
        from transformers import ClapModel, ClapProcessor

        self._torch = torch
        self.device = device if torch.cuda.is_available() else "cpu"
        self.processor = ClapProcessor.from_pretrained(model_name)
        self.model = ClapModel.from_pretrained(model_name).to(self.device).eval()
        self.presets = list(PRESET_PROMPTS)
        self._text_embeddings = self._encode_prompts()

    def _encode_prompts(self):
        torch = self._torch
        texts: list[str] = []
        for preset in self.presets:
            texts.extend(PRESET_PROMPTS[preset])
        batch = self.processor(text=texts, return_tensors="pt", padding=True)
        batch = {key: value.to(self.device) for key, value in batch.items()}
        with torch.no_grad():
            embeddings = _pooled(self.model.get_text_features(**batch))
        embeddings = embeddings / embeddings.norm(dim=-1, keepdim=True)
        # One averaged vector per preset, re-normalised: averaging unit vectors
        # shrinks the norm, and an un-normalised row would win or lose on length
        # rather than on meaning.
        stacked = torch.stack(
            [embeddings[i * len(PRESET_PROMPTS[preset]):(i + 1) * len(PRESET_PROMPTS[preset])].mean(dim=0)
             for i, preset in enumerate(self.presets)]
        )
        stacked = stacked / stacked.norm(dim=-1, keepdim=True)
        # CLAP's own learned temperature: without it the cosine differences go
        # through a softmax almost unchanged and everything looks like 25%.
        self._logit_scale = self.model.logit_scale_a.exp()
        return stacked

    def score_batch(self, segments: list[np.ndarray]) -> list[np.ndarray]:
        """Score every segment, returning one probability vector per segment."""
        torch = self._torch
        batch = self.processor(
            audio=[segment.astype(np.float32) for segment in segments],
            sampling_rate=SAMPLE_RATE,
            return_tensors="pt",
            padding=True,
        )
        batch = {key: value.to(self.device) for key, value in batch.items()}
        with torch.no_grad():
            audio_embeddings = _pooled(self.model.get_audio_features(**batch))
            audio_embeddings = audio_embeddings / audio_embeddings.norm(dim=-1, keepdim=True)
            similarity = audio_embeddings @ self._text_embeddings.T * self._logit_scale
            probabilities = similarity.softmax(dim=-1)
        return [row.cpu().numpy() for row in probabilities]

    def score_track(self, path: Path, duration: float = 0.0) -> AudioEvidence:
        """Average the preset probabilities over a track's segments."""
        segments = track_segments(path, duration)
        if not segments:
            return AudioEvidence(path=path, error="no decodable audio")
        rows = self.score_batch(segments)
        averaged = np.mean(np.stack(rows), axis=0)
        return AudioEvidence(
            path=path,
            scores={preset: float(averaged[i]) for i, preset in enumerate(self.presets)},
            segments=len(segments),
            duration=duration,
        )

# --- validation status -----------------------------------------------------
#
# Measured on the library this was written for (1376 tracks):
#
#   zero-shot agreement with tag-derived labels : 31%  (four classes, chance 25%)
#   embedding linear probe (macro-F1)           : 0.405
#
# The failure is acoustic, not just a label disagreement: an Ambient track was
# scored bass_impact at p=0.69, and 9 of 16 sampled tracks collapsed onto
# kinetic_pulse. CLAP is a general audio-text model whose audio tower is not
# specialised for music style, so the four listening scenes do not separate in
# its space.
#
# The decoding and segmentation below are still correct and reused by
# features.py; only zero-shot scoring is known not to work. Before using this
# module for decisions, re-validate against a human-labelled gold set.
