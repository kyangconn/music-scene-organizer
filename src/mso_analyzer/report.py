"""Build a self-contained, read-only scene report for a local web browser."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import TYPE_CHECKING

from .export import PRESET_LABELS
from .presets import PRESETS

if TYPE_CHECKING:
    from .workspace import Workspace


def _values(raw: dict, names: tuple[str, ...]) -> dict[str, float]:
    return {
        key: round(float(raw[key]), 5) for key in names if key in raw and math.isfinite(raw[key])
    }


def _tracks(workspace: Workspace) -> list[dict]:
    # A failed decode may still have a usable tag decision. Merge diagnostics
    # onto the track instead of adding an extra row and inflating the totals.
    errors: dict[Path, list[str]] = {}
    for item in workspace.errors:
        path = workspace.root / item["path"]
        errors.setdefault(path, []).append(item["error"])
    for path in workspace.library.unreadable:
        errors.setdefault(workspace.root / path, ["无法读取音频文件"])

    tracks = []
    for entry in workspace.library.entries:
        track = entry.track
        path = workspace.root / track.path
        record = workspace.audio.get(path, {})
        preset = entry.decision.preset
        reason = record.get("reason") or entry.decision.reason
        sections = [key for key in record.get("sections", []) if key in PRESETS]
        scores = _values(record.get("scores", {}), PRESETS)
        ranked = sorted(scores.values(), reverse=True)
        rank = record.get("sampler_rank")
        tracks.append(
            {
                "path": str(path),
                "uri": path.as_uri(),
                "title": track.display_title,
                "artist": track.artist or track.display_artist,
                "album": track.album,
                "genres": list(track.genres),
                "duration": round(track.duration, 2),
                "preview_start": record.get("preview_start", 0.0),
                "previous": record.get("previous") if record.get("previous") in PRESETS else None,
                "scene": preset if preset in PRESETS else None,
                "side_path": bool(record.get("side_path", False)),
                "sampler_rank": rank if type(rank) is int and 1 <= rank <= 12 else None,
                "weak": bool(record.get("weak", False)),
                "sections": sections,
                "mixed": len(set(sections)) > 1,
                "refined": bool(record.get("refined", False)),
                "reason": reason,
                "scores": scores,
                "margin": round(ranked[0] - ranked[1], 5) if len(ranked) > 1 else None,
                "metrics": _values(
                    record.get("metrics", {}), ("drive", "bass", "brightness", "motion")
                ),
                "error": "\n".join(dict.fromkeys(errors.pop(path, []))),
            }
        )

    for path, messages in errors.items():
        tracks.append(
            {
                "path": str(path),
                "title": path.name,
                "uri": None,
                "artist": "",
                "album": "",
                "genres": [],
                "duration": 0,
                "scene": None,
                "weak": False,
                "scores": {},
                "metrics": {},
                "side_path": False,
                "sampler_rank": None,
                "sections": [],
                "mixed": False,
                "refined": False,
                "margin": None,
                "reason": "",
                "error": "\n".join(dict.fromkeys(messages)),
            }
        )
    return tracks


def render(workspace: Workspace, written: list[Path]) -> bytes:
    """Return the complete HTML document. All media links point to local files."""
    data = {
        "root": str(workspace.root),
        "engine": workspace.engine,
        "scenes": {key: PRESET_LABELS[key] for key in PRESETS},
        "tracks": _tracks(workspace),
        "playlists": [
            {
                "label": PRESET_LABELS.get(path.stem, path.stem),
                "format": path.suffix[1:].upper(),
                "uri": path.absolute().as_uri(),
            }
            for path in written
            if path.suffix.lower() in {".m3u8", ".xspf"}
        ],
    }
    # Embedded JSON is still parsed by the HTML tokenizer. Never allow metadata
    # (such as a literal </script> in a title) to terminate the data element.
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    template = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    return template.replace("{{LIBRARY}}", payload).encode("utf-8", errors="backslashreplace")
