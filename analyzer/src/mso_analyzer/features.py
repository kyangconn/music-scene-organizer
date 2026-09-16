"""Cheap DSP features, computed from a decoded segment.

These are the fields the ``hybrid-v1`` analyzer contract consumed by a Music
Online instance expects, which makes this module useful twice: as evidence for
classification here, and as the payload of the HTTP analyzer contract there.

No model, no GPU, no learned vocabulary: the four listening scenes differ mainly
in energy, rhythmic drive, and bass weight, and those are measurable directly.
Everything is normalised to 0..1 with a documented definition rather than a
raw LUFS/Hz value, because a raw value cannot be compared across tracks or
revisions.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SAMPLE_RATE = 22_050  # plenty for the features below, and 2x faster to decode
FRAME_SIZE = 2048
HOP_SIZE = 1024

#: Bass bands, in Hz.
SUB_BASS_HZ = 80.0
BASS_HZ = 250.0

#: Reference levels for the normalisations below.
SILENCE_DB = -60.0
LOUD_DB = -5.0
BPM_MIN = 60.0
BPM_MAX = 200.0


@dataclass
class Features:
    """Normalised features of one track, plus the raw values they came from."""

    path: Path
    values: dict[str, float] = field(default_factory=dict)
    raw: dict[str, float] = field(default_factory=dict)
    seconds: float = 0.0
    error: str | None = None


def decode(path: Path, start: float, seconds: float, sample_rate: int = SAMPLE_RATE) -> np.ndarray | None:
    """Decode a mono float32 segment with ffmpeg."""
    result = subprocess.run(
        [
            "ffmpeg", "-v", "error",
            "-ss", f"{max(start, 0.0):.3f}",
            "-t", f"{seconds:.3f}",
            "-i", str(path),
            "-f", "f32le", "-acodec", "pcm_f32le",
            "-ac", "1", "-ar", str(sample_rate),
            "-",
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0 or not result.stdout:
        return None
    samples = np.frombuffer(result.stdout, dtype=np.float32)
    return samples if samples.size else None


def _frame(samples: np.ndarray) -> np.ndarray:
    """Split a signal into overlapping frames."""
    if samples.size < FRAME_SIZE:
        return np.zeros((0, FRAME_SIZE), dtype=np.float32)
    count = 1 + (samples.size - FRAME_SIZE) // HOP_SIZE
    indices = np.arange(FRAME_SIZE)[None, :] + HOP_SIZE * np.arange(count)[:, None]
    return samples[indices]


def _spectrum(frames: np.ndarray) -> np.ndarray:
    window = np.hanning(FRAME_SIZE).astype(np.float32)
    return np.abs(np.fft.rfft(frames * window, axis=1))


def _normalize(value: float, low: float, high: float) -> float:
    if high <= low:
        return 0.0
    return float(min(max((value - low) / (high - low), 0.0), 1.0))


def extract(samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> tuple[dict[str, float], dict[str, float]]:
    """Compute normalised features and the raw measurements behind them."""
    if samples.size == 0:
        return {}, {}

    frames = _frame(samples)
    if frames.shape[0] == 0:
        return {}, {}

    magnitudes = _spectrum(frames)
    frequencies = np.fft.rfftfreq(FRAME_SIZE, d=1.0 / sample_rate)

    # --- loudness and dynamics -------------------------------------------
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(rms + 1e-12)
    loud_db = float(np.percentile(rms_db, 75))
    dynamic_range = float(np.percentile(rms_db, 95) - np.percentile(rms_db, 5))

    # --- spectral shape ---------------------------------------------------
    total = magnitudes.sum(axis=1) + 1e-12
    centroid_hz = float(np.mean((magnitudes * frequencies).sum(axis=1) / total))
    flatness = float(np.mean(np.exp(np.mean(np.log(magnitudes + 1e-12), axis=1)) / (np.mean(magnitudes, axis=1) + 1e-12)))

    # --- band ratios ------------------------------------------------------
    def band(limit: float) -> np.ndarray:
        return magnitudes[:, frequencies < limit].sum(axis=1)

    sub_bass_ratio = float(np.mean(band(SUB_BASS_HZ) / total))
    bass_ratio = float(np.mean(band(BASS_HZ) / total))

    # --- rhythmic drive ---------------------------------------------------
    # Onset envelope: half-wave rectified spectral flux.
    flux = np.maximum(magnitudes[1:] - magnitudes[:-1], 0.0).sum(axis=1)
    if flux.size > 4:
        flux = flux - flux.mean()
        envelope = np.abs(flux)
        envelope = envelope / (envelope.max() + 1e-12)
        autocorrelation = np.correlate(envelope, envelope, mode="full")[envelope.size - 1:]
        autocorrelation = autocorrelation / (autocorrelation[0] + 1e-12)

        min_lag = int(sample_rate * 60.0 / BPM_MAX / HOP_SIZE)
        max_lag = int(sample_rate * 60.0 / BPM_MIN / HOP_SIZE)
        max_lag = min(max_lag, autocorrelation.size - 1)
        if max_lag > min_lag:
            window = autocorrelation[min_lag:max_lag]
            lag = int(np.argmax(window)) + min_lag
            bpm = 60.0 * sample_rate / (lag * HOP_SIZE)
            pulse_clarity = float(window.max())
        else:
            bpm, pulse_clarity = 0.0, 0.0

        onset_rate = float(np.mean(np.maximum(np.diff(envelope), 0.0) > 0.1))
    else:
        bpm, pulse_clarity, onset_rate = 0.0, 0.0, 0.0

    # BPM is folded into the 60..200 range so half/double-time readings agree.
    while 0 < bpm < BPM_MIN:
        bpm *= 2
    while bpm > BPM_MAX:
        bpm /= 2

    raw = {
        "loudness_db": loud_db,
        "dynamic_range_db": dynamic_range,
        "spectral_centroid_hz": centroid_hz,
        "spectral_flatness": flatness,
        "sub_bass_ratio": sub_bass_ratio,
        "bass_ratio": bass_ratio,
        "bpm": bpm,
        "pulse_clarity": pulse_clarity,
        "onset_rate": onset_rate,
    }

    values = {
        # hybrid-v1 field names, normalised to 0..1.
        "loudness_normalized": _normalize(loud_db, SILENCE_DB, LOUD_DB),
        "energy": _normalize(loud_db, SILENCE_DB, LOUD_DB),
        "dynamic_range_normalized": _normalize(dynamic_range, 0.0, 30.0),
        "dynamic_smoothness": 1.0 - _normalize(dynamic_range, 0.0, 30.0),
        "spectral_centroid_normalized": _normalize(centroid_hz, 200.0, 6000.0),
        "spectral_flatness": float(min(max(flatness, 0.0), 1.0)),
        "sub_bass_energy_ratio": float(min(max(sub_bass_ratio, 0.0), 1.0)),
        "bass_energy_ratio": float(min(max(bass_ratio, 0.0), 1.0)),
        "bpm": bpm,
        "pulse_clarity": float(min(max(pulse_clarity, 0.0), 1.0)),
        "onset_rate_normalized": _normalize(onset_rate, 0.0, 0.5),
    }
    return values, raw


def extract_track(path: Path, seconds: float = 30.0, start_fraction: float = 0.33) -> Features:
    """Decode and analyse one representative stretch of a track.

    The sample starts a third of the way in: intros are unrepresentative, and a
    single mid-track window is enough for statistics that are averaged over
    hundreds of frames.
    """
    duration = 0.0
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=False,
    )
    try:
        duration = float(probe.stdout.strip())
    except ValueError:
        duration = 0.0

    start = duration * start_fraction if duration > seconds else 0.0
    samples = decode(path, start, seconds)
    if samples is None or samples.size < FRAME_SIZE:
        return Features(path=path, error="no decodable audio")

    values, raw = extract(samples)
    return Features(path=path, values=values, raw=raw, seconds=samples.size / SAMPLE_RATE)
