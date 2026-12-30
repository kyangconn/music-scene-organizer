"""Read embedded tags with mutagen.

mutagen is used rather than a hand-rolled parser because real libraries rely on
things that are easy to get wrong: repeated Vorbis ``GENRE`` fields, several
ID3 ``TCON`` frames, and ``3/12``-style track numbers. All values are returned
as stored; interpretation happens in :mod:`mso_analyzer.genres`.
"""

from __future__ import annotations

import math
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from mutagen import File as MutagenFile
from mutagen.id3 import ID3
from mutagen.mp4 import MP4

from .wrapped import payload_offset

AUDIO_SUFFIXES = frozenset({
    ".aac", ".aif", ".aiff", ".ape", ".dsf", ".flac", ".m4a", ".mp3",
    ".oga", ".ogg", ".opus", ".wav", ".wma", ".wv",
})

_NUMERIC_CODE = re.compile(r"^\(?\d{1,3}\)?$")


@dataclass(frozen=True)
class Track:
    """The tag data one classification decision needs."""

    path: Path
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    genres: tuple[str, ...] = ()
    year: int | None = None
    track_number: int | None = None
    readable: bool = True
    duration: float = 0.0
    error: str = ""

    @property
    def display_artist(self) -> str:
        return self.album_artist or self.artist or "未知艺术家"

    @property
    def display_album(self) -> str:
        return self.album or "(无专辑)"

    @property
    def display_title(self) -> str:
        return self.title or self.path.stem


def is_audio(path: Path) -> bool:
    return path.suffix.lower() in AUDIO_SUFFIXES


class _Payload:
    """Read-only view with absolute MP4 seeks relative to the ftyp box."""

    def __init__(self, stream, start: int):
        self.stream = stream
        self.start = start
        self.seek(0)

    def read(self, size=-1):
        return self.stream.read(size)

    def seek(self, offset, whence=0):
        if whence == 0:
            offset += self.start
        return self.stream.seek(offset, whence) - self.start

    def tell(self):
        return self.stream.tell() - self.start


def _metadata(path: Path):
    try:
        handle = MutagenFile(str(path))
        if handle is None:
            raise ValueError("Unrecognized audio format")
        return handle.tags, getattr(handle, "info", None)
    except Exception:
        # A mislabeled MP3 may actually contain an entire M4A after its ID3 tag.
        offset = payload_offset(path)
        if not offset:
            raise
        with path.open("rb") as stream:
            info = MP4(_Payload(stream, offset)).info
        return ID3(path), info


def read(path: Path) -> Track:
    """Read one file. Valid audio without tags can still be reviewed by ear."""
    try:
        tags, info = _metadata(path)
        duration = float(getattr(info, "length", 0) or 0)
        if not math.isfinite(duration) or duration < 0:
            duration = 0.0
        if tags is None:
            return Track(path=path, duration=duration)

        number = _first(tags, "tracknumber", "track", "TRCK", "trkn", "WM/TrackNumber")
        return Track(
            path=path,
            title=_first(tags, "title", "TIT2", "©nam", "Title"),
            artist=_first(tags, "artist", "TXXX:DISPLAY ARTIST", "TPE1", "©ART", "Author"),
            album=_first(tags, "album", "TALB", "©alb", "WM/AlbumTitle"),
            album_artist=_first(tags, "albumartist", "album artist", "TPE2", "aART", "WM/AlbumArtist"),
            genres=tuple(genre_values(tags)),
            year=_parse_year(_first(tags, "date", "year", "TDRC", "TYER", "©day", "WM/Year")),
            track_number=_parse_pair(number)[0],
            duration=duration,
        )
    except Exception as error:
        # Container-specific parsing can fail when accessing individual frames.
        return Track(path=path, readable=False, error=f"{type(error).__name__}: {error}")


def genre_values(tags: object) -> list[str]:
    """Collect every genre value, across formats and repeated frames."""
    values: list[str] = []

    for key in ("genre", "GENRE", "Genre", "©gen", "gnre", "WM/Genre"):
        found = _get(tags, key)
        if found is None:
            continue
        values.extend(str(item) for item in (found if isinstance(found, list) else [found]))

    getall = getattr(tags, "getall", None)
    if callable(getall):
        for frame_id in ("TCON", "TCO"):
            try:
                frames = getall(frame_id)
            except Exception:
                continue
            for frame in frames:
                text = getattr(frame, "text", None)
                if text is None:
                    continue
                values.extend(str(item) for item in (text if isinstance(text, list) else [text]))

    cleaned: list[str] = []
    for value in values:
        # APEv2 stores multi-value text as NUL-separated strings.
        for part in value.split("\0"):
            part = part.strip()
            if part and not _NUMERIC_CODE.match(part) and part not in cleaned:
                cleaned.append(part)
    return cleaned


def _is_link(info: os.stat_result) -> bool:
    # Junctions can escape a library on Windows without being symbolic links.
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def scan(root: Path) -> list[Path]:
    """Discover regular files without traversing links or swallowing I/O errors."""
    info = root.lstat()
    if _is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise NotADirectoryError(f"Expected a directory, not a link or file: {root}")

    found: list[Path] = []
    directories = [root]
    while directories:
        with os.scandir(directories.pop()) as children:
            for child in children:
                info = child.stat(follow_symlinks=False)
                if _is_link(info):
                    continue
                path = Path(child.path)
                if stat.S_ISDIR(info.st_mode):
                    directories.append(path)
                elif stat.S_ISREG(info.st_mode) and is_audio(path):
                    found.append(path)
    return sorted(found, key=lambda path: (str(path).casefold(), str(path)))


def _get(tags: object, key: str) -> object | None:
    try:
        return tags.get(key)  # type: ignore[attr-defined]
    except Exception:
        return None


def _first(tags: object, *keys: str) -> str:
    for key in keys:
        found = _get(tags, key)
        if not found:
            continue
        values = getattr(found, "text", found)
        for value in values if isinstance(values, list) else [values]:
            text = str(value).split("\0", 1)[0].strip()
            if text:
                return text
    return ""


def _parse_pair(value: str) -> tuple[int | None, int | None]:
    numbers = [int(part) for part in re.findall(r"\d+", value)] if value else []
    match numbers:
        case []:
            return None, None
        case [single]:
            return single, None
        case [first, second, *_]:
            return first, second
    return None, None


def _parse_year(value: str) -> int | None:
    match = re.match(r"(\d{4})", value or "")
    if not match:
        return None
    year = int(match.group(1))
    return year if 1000 <= year <= 2999 else None
