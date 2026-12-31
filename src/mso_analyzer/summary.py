"""Public diagnostics built from fixed keys and aggregate numbers only."""

from __future__ import annotations

import json
from math import fsum

from .presets import GENERIC, PRESETS, STRONG

_GENERIC = frozenset().union(*GENERIC.values())
_ANCHORS = frozenset().union(*STRONG.values())
_METRICS = ("drive", "bass", "brightness", "motion", "pulse", "low_share")


def _aggregate(rows: list[dict]) -> dict:
    counts = {
        "count": len(rows),
        "weak": 0,
        "missing_genres": 0,
        "generic_without_anchor": 0,
        "audio_analyzed": 0,
        "multi_section": 0,
        "section_disagreement": 0,
        "tag_comparable": 0,
        "tag_disagreement": 0,
    }
    samples = {key: [] for key in _METRICS}
    for row in rows:
        counts["weak"] += row.get("weak") is True
        counts["missing_genres"] += not row.get("genres")
        genres = row.get("normalized") or []
        counts["generic_without_anchor"] += not _GENERIC.isdisjoint(genres) and _ANCHORS.isdisjoint(
            genres
        )

        audio = row.get("audio")
        if not audio:
            continue
        counts["audio_analyzed"] += 1
        sections = [scene for scene in audio.get("sections", []) if scene in PRESETS]
        if len(sections) >= 2:
            counts["multi_section"] += 1
            counts["section_disagreement"] += len(set(sections)) > 1
        tag_scene = (row.get("automatic") or {}).get("preset")
        if tag_scene in PRESETS and row.get("preset") in PRESETS:
            counts["tag_comparable"] += 1
            counts["tag_disagreement"] += tag_scene != row["preset"]
        metrics = audio.get("metrics") or {}
        for key in _METRICS:
            value = metrics.get(key)
            if type(value) in (int, float) and 0 <= value <= 1:
                samples[key].append(value)

    # Avoid exposing a single song's measurements in a sparsely populated scene.
    means = {
        key: round(fsum(values) / len(values), 2)
        for key, values in samples.items()
        if len(values) >= 5
    }
    return {**counts, "mean_metrics": means}


def render(result: dict) -> bytes:
    """Encode the CLI result without copying metadata, error text or dynamic keys."""
    rows = result["tracks"]
    unreadable = result.get("summary", {}).get("unreadable", 0)
    if type(unreadable) is not int or unreadable < 0:
        raise ValueError("invalid unreadable count")
    data = {
        "schema_version": 3,
        "side_count": sum((row.get("audio") or {}).get("side_path") is True for row in rows),
        "sampler_count": sum(bool((row.get("audio") or {}).get("sampler_rank")) for row in rows),
        "policy_changes": sum(
            (row.get("audio") or {}).get("sound_preset") in PRESETS
            and row["audio"]["sound_preset"] != row.get("preset")
            for row in rows
        ),
        "extra_pass": sum((row.get("audio") or {}).get("stage") == "extra" for row in rows),
        "full_pass": sum((row.get("audio") or {}).get("stage") == "full" for row in rows),
        "unstable": sum((row.get("audio") or {}).get("unstable") is True for row in rows),
        "refinement_errors": len(result.get("refinement_errors", [])),
        "total": len(rows) + unreadable,
        "unreadable": unreadable,
        "error_count": len(result.get("errors", [])),
        "review": sum(row.get("outcome") == "review" for row in rows),
        "out_of_scope": sum(row.get("outcome") == "out_of_scope" for row in rows),
        "overall": _aggregate(rows),
        "scenes": {
            scene: _aggregate([row for row in rows if row.get("preset") == scene])
            for scene in PRESETS
        },
    }
    return (json.dumps(data, indent=2, allow_nan=False) + "\n").encode("utf-8")
