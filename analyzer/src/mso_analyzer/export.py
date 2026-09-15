"""Playlist writing.

Each format has its own switch, mirroring the Go tool's configuration: a format
that is not enabled writes nothing, and a format that is not implemented raises
instead of silently doing nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

PRESET_LABELS = {
    "calm_flow": "静谧心流",
    "kinetic_pulse": "律动跃迁",
    "cosmic_drift": "星云漫游",
    "bass_impact": "低频震域",
    "out_of_scope": "四类之外",
    "review": "待确认",
}


class PathMode(Enum):
    RELATIVE = "relative"
    ABSOLUTE = "absolute"


@dataclass
class ExportSettings:
    """Resolved export switches."""

    m3u8: bool = False
    xspf: bool = False
    pending_playlist: bool = False
    output_dir: Path = Path("playlists")
    path_mode: PathMode = PathMode.RELATIVE

    def require_implemented(self) -> None:
        if self.xspf:
            raise NotImplementedError(
                "xspf export is enabled but not implemented yet; "
                "set export.xspf.enabled=false or use m3u8"
            )


def write_m3u8(path: Path, tracks: list[Path], *, path_mode: PathMode = PathMode.RELATIVE) -> None:
    """Write a UTF-8 M3U8 playlist.

    Relative entries are resolved against the playlist's own directory, which is
    what desktop players expect when the playlist travels with the music.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U"]
    for track in tracks:
        if path_mode is PathMode.RELATIVE:
            try:
                reference = track.resolve().relative_to(path.parent.resolve())
            except ValueError:
                # A playlist cannot express this track relatively; falling back
                # to an absolute path keeps the playlist usable.
                reference = track.resolve()
        else:
            reference = track.resolve()
        lines.append(str(reference))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def export_playlists(
    playlists: dict[str, list[Path]],
    settings: ExportSettings,
) -> list[Path]:
    """Write every enabled playlist and return the files that were written."""
    settings.require_implemented()
    if not settings.m3u8:
        return []

    written: list[Path] = []
    for name, tracks in playlists.items():
        if not tracks:
            continue
        label = PRESET_LABELS.get(name, name)
        target = settings.output_dir / f"{name}.m3u8"
        write_m3u8(target, tracks, path_mode=settings.path_mode)
        written.append(target)
        _ = label  # surfaced by the CLI report
    return written
