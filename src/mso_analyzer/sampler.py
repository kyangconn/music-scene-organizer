"""Build a short, deterministic listening queue from already routed tracks."""

from __future__ import annotations

from pathlib import Path

from .organize import Entry
from .presets import PRESETS
from .tags import Track

_CONTRAST = {
    "future_bass",
    "psy",
    "uplifting",
    "trance",
    "impact_tag",
    "trance_model",
    "psy_model",
    "core_model",
}


def select(entries: list[Entry], audio: dict[Path, dict], limit: int = 12) -> list[Path]:
    """Alternate scenes, starting with two representatives and then a contrast.

    Missing scenes yield their slots to the remaining ones. A missing album
    never groups unrelated tracks, and no artist identity affects selection.
    """
    pools: dict[str, dict[Path, Track]] = {scene: {} for scene in PRESETS}
    for entry in entries:
        track = entry.track
        scene = entry.override or audio.get(track.path, {}).get("preset")
        if track.readable and scene in pools and track.path in audio:
            pools[scene][track.path] = track

    selected: list[Path] = []
    albums: set[str] = set()
    policies: dict[str, set[str]] = {scene: set() for scene in PRESETS}

    def rank(track: Track, scene: str, contrast: bool) -> tuple:
        row = audio[track.path]
        margin = float(row.get("margin") or 0)
        policy = row.get("policy", "sound")
        repeat = policy in policies[scene]
        uncertain = bool(row.get("side_path") or row.get("weak"))
        # Keep unusually long mixes and short clips as fallbacks.
        long_or_short = not 90 <= track.duration <= 540
        same_album = track.album.strip().casefold() in albums
        if contrast:
            mixed = len(set(row.get("sections", ()))) > 1
            interesting = policy in _CONTRAST and not repeat
            # Future Bass can land in two scenes depending on its measured
            # mood. Let listeners compare those decisions when both exist.
            preference = (
                same_album,
                not interesting,
                not (interesting and policy == "future_bass"),
                not (mixed or uncertain),
                repeat,
                row.get("stage") != "full",
                abs(margin - 0.05),
            )
        else:
            # Vary the second example when several clear candidates exist.
            preference = (uncertain, same_album, margin < 0.15, repeat, -margin)
        return long_or_short, preference, track.path.as_posix()

    turn = 0
    while len(selected) < limit and any(pools.values()):
        for scene, pool in pools.items():
            if not pool:
                continue
            pick = min(pool.values(), key=lambda track: rank(track, scene, turn == 2))
            path = pick.path
            selected.append(path)
            del pool[path]
            if album := pick.album.strip().casefold():
                albums.add(album)
            policies[scene].add(audio[path].get("policy", "sound"))
            if len(selected) >= limit:
                break
        turn += 1
    return selected
