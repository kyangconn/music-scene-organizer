"""Write independently enabled M3U8 and XSPF playlists."""

from __future__ import annotations

import ntpath
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

PRESET_LABELS = {
    "calm_flow": "平静纯音乐",
    "kinetic_pulse": "动感跃动曲",
    "cosmic_drift": "星云漫游境",
    "bass_impact": "震撼我自己",
    "out_of_scope": "四类之外",
    "review": "待确认",
    "side_paths": "未定风格",
    "sampler": "先听这 12 首",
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
    xspf_output_dir: Path | None = None
    xspf_path_mode: PathMode | None = None


def atomic_write(path: Path, data: bytes) -> None:
    """Publish complete files, replacing a linked entry without writing through it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".mso-", delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _reference(track: Path, base: Path, mode: PathMode) -> Path:
    absolute = track.resolve()
    if mode is PathMode.RELATIVE:
        try:
            return Path(os.path.relpath(absolute, base))
        except ValueError:
            # Different Windows drives or UNC shares cannot be made relative.
            pass
    return absolute


def write_m3u8(path: Path, tracks: list[Path], *, path_mode: PathMode = PathMode.RELATIVE) -> None:
    """Write UTF-8 paths relative to the playlist directory or absolute."""
    base = path.parent.resolve()
    lines = ["#EXTM3U"]
    for track in tracks:
        reference = str(_reference(track, base, path_mode))
        if "\r" in reference or "\n" in reference:
            raise ValueError(f"M3U8 cannot represent a line break in {reference!r}")
        if reference.startswith("#"):  # The player would read this as a directive.
            reference = "." + os.sep + reference
        lines.append(reference)
    atomic_write(path, ("\n".join(lines) + "\n").encode("utf-8"))


def write_xspf(path: Path, tracks: list[Path], *, path_mode: PathMode = PathMode.RELATIVE) -> None:
    """XSPF locations are URI references, including when stored relatively."""
    base = path.parent.resolve()
    playlist = ET.Element("playlist", version="1", xmlns="http://xspf.org/ns/0/")
    ET.SubElement(playlist, "title").text = PRESET_LABELS.get(path.stem, path.stem)
    track_list = ET.SubElement(playlist, "trackList")
    for track in tracks:
        reference = _reference(track, base, path_mode)
        uri = reference.as_uri() if reference.is_absolute() else quote(reference.as_posix())
        ET.SubElement(ET.SubElement(track_list, "track"), "location").text = uri
    ET.indent(playlist)
    atomic_write(path, ET.tostring(playlist, encoding="utf-8", xml_declaration=True))


def _reserved(name: str) -> bool:
    # Keep generated names portable, including when exporting from Unix.
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(name)
    return PureWindowsPath(name).is_reserved()  # Python 3.11–3.12


def export_playlists(
    playlists: dict[str, list[Path]],
    settings: ExportSettings,
) -> list[Path]:
    """Refresh enabled playlists, clearing any groups that have become empty."""
    if not (settings.m3u8 or settings.xspf):
        return []

    for name in playlists:
        if (
            not name
            or name.endswith((" ", "."))
            or _reserved(name)
            or re.search(r'[/\\:*?"<>|\x00-\x1f]', name)
        ):
            raise ValueError(f"invalid playlist name: {name!r}")

    formats = []
    if settings.m3u8:
        formats.append(("m3u8", write_m3u8, settings.output_dir, settings.path_mode))
    if settings.xspf:
        formats.append(
            (
                "xspf",
                write_xspf,
                settings.xspf_output_dir or settings.output_dir,
                settings.xspf_path_mode or settings.path_mode,
            )
        )

    written: list[Path] = []
    for name, tracks in playlists.items():
        if name == "review" and not settings.pending_playlist:
            continue
        for extension, writer, directory, mode in formats:
            target = directory / f"{name}.{extension}"
            if tracks or os.path.lexists(target):
                writer(target, tracks, path_mode=mode)
                written.append(target)
    return written
