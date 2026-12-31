"""Local, gain-independent measurements for automatic routing and model input."""

from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path

import numpy as np

from .decoder import ffmpeg
from .wrapped import payload_offset

VERSION = "acoustics-v1"
SAMPLE_RATE = 16_000
MAX_FULL_SECONDS = 1200
WINDOW_SECONDS = 6.2
_FRAME = 1024
_HOP = 256
_POSITIONS = (0.2, 0.5, 0.8)
EXTRA_POSITIONS = (0.1, 0.3, 0.4, 0.6, 0.7, 0.9)
_FORMATS = "aac,aiff,ape,asf,dsf,flac,mov,mp4,m4a,3gp,3g2,mj2,mp3,ogg,wav,w64,wv"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _input(path: Path, offset: int) -> tuple[list[str], str]:
    # MP4 sample tables contain absolute byte positions. Seeking past an
    # externally prepended tag would leave them wrong. A subfile gives the
    # demuxer a zero-based, seekable view without ever copying the audio.
    protocols = "file,subfile" if offset else "file"
    source = f"subfile,,start,{offset},,:{path}" if offset else str(path)
    return ["-protocol_whitelist", protocols, "-format_whitelist", _FORMATS], source


def _duration(path: Path, offset: int = 0) -> float:
    """Only probe when the metadata parser could not establish duration."""
    options, source = _input(path, offset)
    try:
        result = subprocess.run(
            [ffmpeg(), "-hide_banner", "-nostdin", *options, "-i", source],
            capture_output=True,
            timeout=10,
            creationflags=_NO_WINDOW,
        )
        match = re.search(rb"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
        if match:
            hours, minutes, seconds = map(float, match.groups())
            return hours * 3600 + minutes * 60 + seconds
        return 0.0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0.0


def _audible(samples: np.ndarray) -> bool:
    return (
        samples.ndim == 1
        and samples.size >= SAMPLE_RATE // 4
        and np.isfinite(samples).all()
        and np.std(samples, dtype=float) >= 1e-4
    )


def probe_duration(path: Path) -> float:
    """Try the same container view as decode, including on metadata failures."""
    try:
        return _duration(path, payload_offset(path))
    except OSError:
        return 0.0


def _starts(duration: float, positions: tuple[float, ...]) -> list[float]:
    if not math.isfinite(duration) or duration <= WINDOW_SECONDS * len(positions):
        return [0.0]
    # Keep the original three probes byte-for-byte compatible with the cache.
    defaults = [
        i * WINDOW_SECONDS + fraction * (duration - WINDOW_SECONDS * len(_POSITIONS))
        for i, fraction in enumerate(_POSITIONS)
    ]
    if positions == _POSITIONS:
        return defaults
    starts = [
        max(0.0, min(duration - WINDOW_SECONDS, duration * p - WINDOW_SECONDS / 2))
        for p in positions
    ]
    # For tracks near 65 s the outer default centres are 0.62 s closer to
    # the edges than exactly 20/80%. Keep the extra outer probes disjoint.
    if positions == EXTRA_POSITIONS and duration >= 10 * WINDOW_SECONDS:
        starts[0] = min(starts[0], defaults[0] - WINDOW_SECONDS)
        starts[-1] = max(starts[-1], defaults[-1] + WINDOW_SECONDS)
    return starts


def decode(
    path: Path,
    duration: float,
    *,
    positions: tuple[float, ...] = _POSITIONS,
    indices: list[int] | None = None,
) -> list[np.ndarray]:
    """Return audible 6.2 s mono float32 windows with no padding.

    One FFmpeg process seeks around 20%, 50% and 80% by default. Custom
    positions specify fractional centres. Short tracks and tracks still of
    unknown duration use a contiguous excerpt from the start. On success,
    append the surviving windows' zero-based positions to indices if supplied.
    """
    if not positions or any(not 0 <= p <= 1 for p in positions):
        raise ValueError("Expected at least one position between 0 and 1")
    return _decode(path, duration, positions, indices)


def decode_full(
    path: Path, duration: float, *, indices: list[int] | None = None
) -> list[np.ndarray]:
    """Read a bounded track end to end. Keep chronological, audible PCM views.

    On success, append each remaining window's original zero-based index to
    indices. Its start in seconds is index * WINDOW_SECONDS even after silence.
    """
    if not 0 < duration <= MAX_FULL_SECONDS:
        raise ValueError(
            f"Full analysis requires a known duration up to {MAX_FULL_SECONDS} s: {path}"
        )
    return _decode(path, duration, None, indices)


def _decode(
    path: Path,
    duration: float,
    positions: tuple[float, ...] | None,
    indices: list[int] | None,
) -> list[np.ndarray]:
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Not an audio file: {path}")
    # Some builds return success with damaged samples at the wrong offsets.
    # Identify the wrapper before asking the demuxer to seek.
    offset = payload_offset(path)
    options, source = _input(path, offset)
    command = [ffmpeg(), "-nostdin", "-v", "error", "-filter_complex_threads", "1"]
    full = positions is None
    if full:
        budget = MAX_FULL_SECONDS
        starts = [0.0]
    else:
        if not math.isfinite(duration) or duration <= 0:
            duration = _duration(path, offset)
        budget = WINDOW_SECONDS * len(positions)
        starts = _starts(duration, positions)
    for start in starts:
        command.extend(
            [
                *options,
                "-threads",
                "1",
                *([] if full else ["-ss", f"{start:.3f}"]),
                "-t",
                f"{budget / len(starts):.3f}",
                "-i",
                source,
            ]
        )
    if len(starts) > 1:
        inputs = "".join(f"[{i}:a:0]" for i in range(len(starts)))
        graph = f"{inputs}concat=n={len(starts)}:v=0:a=1[out]"
        command.extend(["-filter_complex", graph, "-map", "[out]"])
    else:
        command.extend(["-map", "0:a:0"])
    command.extend(
        ["-t", f"{budget:.3f}", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "pipe:1"]
    )
    # Multiple seeks on slower storage can take longer than 30 seconds even
    # for short tracks. Bound both that case and a full 20-minute read.
    timeout = 180 if full else 90
    try:
        result = subprocess.run(
            command, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"FFmpeg timed out after {timeout} s: {path}") from exc
    if result.returncode or not result.stdout:
        detail = result.stderr.decode(errors="replace").replace(source, str(path)).strip()[:300]
        raise ValueError(f"Cannot decode {path}: {detail or 'no audio'}")
    samples = np.frombuffer(result.stdout, dtype="<f4")
    if full:
        actual = samples.size / SAMPLE_RATE
        # Permit short codec delay/padding, but not a partial decode or a
        # materially wrong duration. Check before excluding silent windows.
        tolerance = max(0.15, min(duration * 0.05, 3.0))
        if actual > MAX_FULL_SECONDS or abs(duration - actual) > tolerance:
            raise ValueError(
                f"Incomplete decode ({actual:.2f} s, expected {duration:.2f} s): {path}"
            )
    step = round(SAMPLE_RATE * WINDOW_SECONDS)
    chunks = (samples[i : i + step] for i in range(0, samples.size, step))
    # The full 20-minute PCM buffer is at most 76.8 MB. Keep views of it.
    windows = [
        (i, chunk if full else chunk.copy()) for i, chunk in enumerate(chunks) if _audible(chunk)
    ]
    if not windows:
        raise ValueError(f"Silent or insufficient audio: {path}")
    if indices is not None:
        indices.extend(i for i, _ in windows)
    return [chunk for _, chunk in windows]


def _unit(value: float) -> float:
    return float(min(1, max(0, value)))


def _attacks(envelopes: np.ndarray) -> tuple[float, float]:
    """Count distinct 48 ms rises and measure the regularity of their spacing."""
    strength = np.linalg.norm(envelopes, axis=1)
    scale = max(np.percentile(strength, 95), 0.4 * strength.max(), 1e-12)
    rises = np.maximum(0, envelopes[3:] - envelopes[:-3])
    flux = np.linalg.norm(rises, axis=1) / scale
    # Subtract background fluctuations. Pick peaks in a 112 ms window so
    # long attacks count once. Aperiodic percussion still scores on density.
    floor = max(0.09, np.median(flux) + 0.04)
    attacks = np.clip((flux - floor) / 0.34, 0, 1)
    neighbours = np.lib.stride_tricks.sliding_window_view(np.pad(flux, 3), 7)
    peaks = attacks[np.argmax(neighbours, axis=1) == 3]
    rate = peaks.sum() * SAMPLE_RATE / (_HOP * len(strength))
    centered = attacks - attacks.mean()
    corr = np.correlate(centered, centered, mode="full")[len(centered) - 1 :]
    # Test spacings around 0.25–1 s. Avoid inferring a beat from one attack.
    lags = corr[16 : min(63, len(corr) // 2)]
    periodicity = _unit(lags.max() / (corr[0] + 1e-12)) if lags.size else 0.0
    return _unit(rate / 2.8), periodicity * _unit(rate / 1.5)


def measure(samples: np.ndarray) -> dict[str, float]:
    """Summarize one 16 kHz window. All six measurements are in [0, 1]."""
    if not _audible(samples):
        raise ValueError("Silent or insufficient audio")
    frames = np.lib.stride_tricks.sliding_window_view(samples.astype(float), _FRAME)[::_HOP]
    frames = frames - frames.mean(axis=1, keepdims=True)
    spectrum = np.abs(np.fft.rfft(frames * np.hanning(_FRAME), axis=1))
    frequencies = np.fft.rfftfreq(_FRAME, 1 / SAMPLE_RATE)
    bins = np.searchsorted(frequencies, [20, 150, 300, 600, 1200, 2400, 4800])
    power = np.add.reduceat(spectrum**2, bins, axis=1)
    bands = np.sqrt(power)
    low_share = float(power[:, 0].sum() / (power.sum() + 1e-12))
    centroid = (spectrum.sum(axis=0) @ frequencies) / (spectrum.sum() + 1e-12)

    # Partially equalise broad frequency bands so treble attacks can still
    # register over a sustained bass line. Limit the gain on near-empty bands.
    levels = np.percentile(bands, 95, axis=0)
    balanced = bands / np.sqrt(np.maximum(levels, max(0.1 * levels.max(), 1e-12)))
    density, pulse = _attacks(balanced)
    low_density, _ = _attacks(bands[:, :1])
    drive = _unit(0.75 * density + 0.35 * pulse)
    # Deep sustained tones have a high low_share but little impact.
    bass = _unit((low_share - 0.02) / 0.55) * (0.05 + 0.5 * drive + 0.45 * low_density)
    # Relative spectral displacement across 96 ms, including changes of level.
    movement = np.sum((balanced[6:] - balanced[:-6]) ** 2)
    motion = math.sqrt(movement / (np.sum(balanced**2) + 1e-12))
    return {
        "drive": drive,
        "bass": bass,
        "brightness": _unit((centroid - 250) / 2700),
        "motion": _unit((motion - 0.06) / 0.75),
        "pulse": pulse,
        "low_share": low_share,
    }
