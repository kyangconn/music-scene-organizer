"""Route by sound. The model predicts styles and moods, never personal taste."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np

from . import acoustics, models, preferences, presets
from .organize import Entry
from .tags import Track

CALM, PULSE, SPACE, IMPACT = presets.PRESETS

# Deliberately omit bare House, Soundtrack, Electronic, etc. from both the
# classifier's style votes and file-tag votes. They span several scenes.
STYLES = {
    CALM: ("Ambient", "Downtempo", "New Age", "Trip Hop", "Modern Classical", "Drone"),
    PULSE: (
        "Big Beat",
        "Breakbeat",
        "Breaks",
        "Broken Beat",
        "Electro House",
        "Drum n Bass",
        "Jungle",
        "Eurodance",
        "Dance-pop",
        "Tech House",
        "Disco",
        "UK Garage",
        "Funk",
        "Electro",
        "Eurobeat",
        "Techno",
        "Chiptune",
    ),
    SPACE: (
        "Trance",
        "Tech Trance",
        "Hard Trance",
        "Deep House",
        "Progressive House",
        "Progressive Trance",
        "Synthwave",
        "Berlin-School",
        "Dark Ambient",
        "Vaporwave",
        "Chillwave",
        "Goa Trance",
        "Dub Techno",
        "Dungeon Synth",
        "Space Rock",
        "Darkwave",
    ),
    IMPACT: (*sorted(preferences.CORE_STYLES), "Dubstep", "Psy-Trance", "Hard Techno"),
}
MOODS = {
    CALM: ("calm", "meditative", "relaxing", "slow", "soft", "nature", "ballad"),
    PULSE: ("energetic", "party", "groovy", "sport", "upbeat", "fast", "fun"),
    SPACE: (
        "space",
        "dream",
        "soundscape",
        "deep",
        "retro",
        "adventure",
        "epic",
        "emotional",
        "melancholic",
    ),
    IMPACT: ("heavy", "powerful", "action", "trailer", "dramatic", "fast"),
}


class Analyzer:
    def __init__(self):
        installed = any((models.DIRECTORY / file).exists() for file in models.FILES)
        try:
            self.models = models.Models(models.DIRECTORY) if installed else None
        except ImportError as exc:
            raise RuntimeError(f"已安装模型，但未能加载 onnxruntime。{exc}") from exc
        self.name = "Discogs-EffNet · Jamendo · DSP" if self.models else "DSP（未安装模型）"
        self.version = acoustics.VERSION + ("-mtg-v1" if self.models else "-dsp")

    def observe(self, track: Track) -> list[dict]:
        return self._describe(acoustics.decode(track.path, track.duration))

    def supplement(self, track: Track) -> list[dict]:
        indices: list[int] = []
        windows = acoustics.decode(
            track.path, track.duration, positions=acoustics.EXTRA_POSITIONS, indices=indices
        )
        return [
            dict(row, position=acoustics.EXTRA_POSITIONS[i])
            for row, i in zip(self._describe(windows), indices, strict=True)
        ]

    def full(self, track: Track) -> list[dict]:
        indices: list[int] = []
        windows = acoustics.decode_full(track.path, track.duration, indices=indices)
        return [
            dict(row, start=round(i * acoustics.WINDOW_SECONDS, 3))
            for row, i in zip(self._describe(windows), indices, strict=True)
        ]

    def _describe(self, windows: list[np.ndarray]) -> list[dict]:
        # Bound the inference batch even for a long track. Never concatenate
        # adjacent excerpts into a single input patch.
        predictions = []
        for start in range(0, len(windows), 6):
            batch = windows[start : start + 6]
            predictions.extend(self.models.predict(batch) if self.models else [{} for _ in batch])
        return [
            dict(prediction, metrics=acoustics.measure(samples), seconds=len(samples) / 16000)
            for prediction, samples in zip(predictions, windows, strict=True)
        ]


def _affinity(labels: dict, keys: tuple[str, ...], floor: float) -> float:
    # Multi-label activations do not sum to 1. Cap the contribution of many
    # related names and down-weight weak responses even if they rank first.
    values = sorted((labels.get(key, 0.0) for key in keys), reverse=True)
    return (0.75 * values[0] + 0.25 * values[1]) / max(floor, max(labels.values(), default=0))


def _section(window: dict) -> np.ndarray:
    features = window["metrics"]
    d, b, m, h = (features[k] for k in ("drive", "bass", "motion", "brightness"))
    # The onset-density component often saturates on sustained textures.
    # Let measured periodicity break that tie, preserving irregular percussion.
    d = 0.8 * d + 0.2 * features.get("pulse", d)
    # 'bass_impact' is a stable playlist ID. Excitement can come from fast
    # attacks and sharp contrasts without a high share of sub-bass.
    dsp = np.array(
        [
            (1 - d) * 0.52 + (1 - m) * 0.38 + (1 - h) * 0.10,
            (0.67 * d + 0.23 * m + 0.10 * h) * (1 - 0.26 * b),
            (0.25 + 0.52 * (1 - abs(2 * m - 1)) + 0.23 * h) * (1 - 0.68 * d),
            0.28 * d + 0.30 * m + 0.20 * h + 0.22 * b,
        ]
    )
    if not window.get("styles"):
        dsp[3] *= 0.65
        return dsp

    labels = {}
    for key, value in window["styles"].items():
        family, _, name = key.partition("---")
        if family in ("Electronic", "Hip Hop", "Funk / Soul") or key == "Rock---Space Rock":
            labels[name] = max(labels.get(name, 0), value)
    # Bare House never votes. A predicted Deep House sound gets full weight
    # only when supported by the mood head, independent of file metadata.
    if "Deep House" in labels:
        depth = min(1.0, window["moods"].get("deep", 0) / 0.2)
        labels["Deep House"] *= 0.4 + 0.6 * depth
    styles = np.array([_affinity(labels, STYLES[p], 0.14) for p in presets.PRESETS])
    moods = np.array([_affinity(window["moods"], MOODS[p], 0.09) for p in presets.PRESETS])
    # Require supporting timbre or powerful mood. An ordinary, regular bass
    # line contributes at most 0.48 * 0.22 before this attenuation.
    support = max(styles[3], moods[3] * (0.5 + 0.5 * m))
    dsp[3] *= 0.20 + 0.80 * min(1.0, support / 0.58)
    return 0.48 * dsp + 0.32 * styles + 0.20 * moods


def _top(windows, kind, limit=3):
    aggregate = Counter()
    for window in windows:
        aggregate.update({k: v * window["seconds"] for k, v in window.get(kind, {}).items()})
    duration = sum(w["seconds"] for w in windows)
    return {name: round(value / duration, 6) for name, value in aggregate.most_common(limit)}


def _bridge(sections, windows, duration):
    """Smooth only one weak outlier between two stable pairs, never across gaps."""
    if len(windows) < 5:
        return sections, 0
    if all("start" in w for w in windows):
        offsets = np.array([w["start"] for w in windows])
        consecutive = np.abs(np.diff(offsets) - acoustics.WINDOW_SECONDS) < 0.01
    elif abs(sum(w["seconds"] for w in windows) - duration) < 0.05 and all(
        abs(w["seconds"] - 6.2) < 0.01 for w in windows[:-1]
    ):
        # V2 did not store offsets. A missing silent window here would leave
        # a gap of at least 6.2 seconds in the total running time.
        consecutive = np.ones(len(windows) - 1, dtype=bool)
    else:
        return sections, 0
    winners = sections.argmax(axis=1)
    result = sections.copy()
    count = 0
    for i in range(2, len(windows) - 2):
        around = winners[i - 2]
        if not (
            all(consecutive[i - 2 : i + 2])
            and winners[i] != around
            and winners[i - 1] == winners[i + 1] == winners[i + 2] == around
        ):
            continue
        if sections[i, winners[i]] - sections[i, around] >= 0.06:
            continue
        # One bounded step; corrected segments never change the next decision.
        result[i] = 0.6 * sections[i] + 0.2 * (sections[i - 1] + sections[i + 1])
        count += int(result[i].argmax() != winners[i])
    return result, count


def _ranking(sections, lengths):
    weighted = sections * lengths[:, None]
    total = weighted.sum(axis=0)
    scores = total / lengths.sum()
    best, second = np.argsort(-scores, kind="stable")[:2]
    unstable = len(lengths) > 1 and bool(np.any((total - weighted).argmax(axis=1) != best))
    return scores, best, float(scores[best] - scores[second]), unstable


def _preview_start(windows, stage, duration, sections, best):
    """Center a local 20s preview near a representative measured excerpt."""
    if duration <= 20:
        return 0.0
    middle = duration * 0.4
    choices = []
    no_gaps = stage == "full" and abs(sum(w["seconds"] for w in windows) - duration) < 0.05
    for i, (window, score) in enumerate(zip(windows, sections, strict=True)):
        if "start" in window:
            center = window["start"] + window["seconds"] / 2
        elif "position" in window:
            center = duration * window["position"]
        elif stage == "initial" and len(windows) == 3:
            center = duration * (0.2 + 0.3 * i)
        elif no_gaps:
            center = i * acoustics.WINDOW_SECONDS + window["seconds"] / 2
        else:
            continue
        choices.append((score[best] - 0.18 * abs(center - middle) / duration, center))
    center = max(choices)[1] if choices else middle
    return round(min(duration - 20, max(0, center - 10)), 2)


def route(entry: Entry, windows: list[dict], *, stage: str = "initial") -> dict:
    lengths = np.array([window["seconds"] for window in windows])
    sections = np.stack([_section(window) for window in windows])
    smoothed = 0
    if stage == "full":
        sections, smoothed = _bridge(sections, windows, entry.track.duration)

    # Preserve the unaided ranking. Personal preferences cannot make the
    # sampler skip a second pass it would have requested from the sound.
    raw, first, raw_margin, raw_unstable = _ranking(sections, lengths)
    metrics = {
        key: round(float(np.average([w["metrics"][key] for w in windows], weights=lengths)), 4)
        for key in windows[0]["metrics"]
    }
    styles, moods = _top(windows, "styles", None), _top(windows, "moods", None)
    preference = preferences.decide(entry, styles, moods, metrics)
    adjusted = sections.copy()
    if preference.scene:
        adjusted *= 1 - preference.weight
        adjusted[:, presets.PRESETS.index(preference.scene)] += preference.weight
    scores, best, margin, unstable = _ranking(adjusted, lengths)
    scene = presets.PRESETS[best]
    flags = []
    if margin < 0.085:
        flags.append("前两名接近")
    if scores[best] < 0.39:
        flags.append("场景线索偏弱")
    if unstable:
        flags.append("去掉一个片段会改变首选")
    if lengths.sum() < 4:
        flags.append("有效音频过短")
    if not styles:
        flags.append("无模型证据")
    if first != best and raw_margin > 0.15:
        flags.append("声音与归并偏好有分歧")
    side = preferences.side_reason(entry, styles, bool(flags))
    reasons = [preference.reason] if preference.reason else []
    if styles:
        reasons.append("模型风格 " + " / ".join(k.split("---")[-1] for k in list(styles)[:2]))
        reasons.append("情绪 " + " / ".join(list(moods)[:2]))
    if stage == "full":
        reasons.append("已分段分析整曲")
    if smoothed:
        reasons.append(f"结合前后段调整了 {smoothed} 个短片段")
    if side:
        reasons.append("另收入未定风格（" + side + "）")
    if flags:
        reasons.append("存疑原因是" + "、".join(flags))
    return {
        "preset": scene,
        "weak": bool(flags),
        "reason": "，".join(reasons),
        "stage": stage,
        "refined": stage != "initial",
        "unstable": unstable,
        "margin": round(margin, 6),
        "policy": preference.kind,
        "side_path": bool(side),
        "sound_margin": round(raw_margin, 6),
        "sound_unstable": raw_unstable,
        "sound_preset": presets.PRESETS[first],
        "sound_max": round(float(raw[first]), 6),
        "scores": {p: round(float(v), 5) for p, v in zip(presets.PRESETS, scores)},
        "metrics": metrics,
        "model": {"styles": dict(list(styles.items())[:3]), "moods": dict(list(moods.items())[:3])},
        "sections": [presets.PRESETS[i] for i in sections.argmax(axis=1)],
        "smoothed": smoothed,
        "seconds": round(float(lengths.sum()), 3),
        "preview_start": _preview_start(windows, stage, entry.track.duration, sections, best),
    }


def assign(entries: list[Entry], observations: dict[Path, list[dict]]) -> dict[Path, dict]:
    return {e.track.path: route(e, observations[e.track.path]) for e in entries}


def next_pass(result: dict, duration: float) -> str | None:
    """Escalate only close calls. Keep existing short/unknown-length samples."""
    if not np.isfinite(duration) or duration <= 18.6 or result["stage"] == "full":
        return None
    if result["stage"] == "initial":
        if (
            not result["weak"]
            and result["margin"] >= 0.15
            and result["sound_margin"] >= 0.15
            and not result["sound_unstable"]
            and result["sound_max"] >= 0.39
            and result["sound_preset"] == result["preset"]
        ):
            return None
        if duration >= 65 and len(result["sections"]) == 3:
            return "extra"
        # Short songs or skipped silent windows have no reliable grid to merge.
        if duration <= acoustics.MAX_FULL_SECONDS:
            return "full"
    if duration <= acoustics.MAX_FULL_SECONDS and (
        result["unstable"]
        or result["sound_unstable"]
        or min(result["margin"], result["sound_margin"]) < 0.04
    ):
        return "full"
    return None


def merge_sections(initial: list[dict], extra: list[dict]) -> list[dict]:
    """Interleave six new observations with the three cached ones."""
    original = [
        dict(row, position=position) for row, position in zip(initial, (0.2, 0.5, 0.8), strict=True)
    ]
    return sorted(original + extra, key=lambda row: row["position"])
