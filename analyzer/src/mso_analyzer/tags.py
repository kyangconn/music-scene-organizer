"""Read embedded tags with mutagen.

mutagen is used rather than a hand-rolled parser because real libraries rely on
things that are easy to get wrong: repeated Vorbis ``GENRE`` fields, several
ID3 ``TCON`` frames, and ``3/12``-style track numbers. All values are returned
as stored; interpretation happens in :mod:`mso_analyzer.genres`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from mutagen import File as MutagenFile

AUDIO_SUFFIXES = frozenset({".flac", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wav", ".aiff", ".aif", ".wma", ".ape", ".wv"})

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


def read(path: Path) -> Track:
    """Read one file. A file that cannot be parsed stays in the result with
    ``readable=False`` so it is reported rather than silently dropped."""
    try:
        handle = MutagenFile(str(path))
    except Exception:
        return Track(path=path, readable=False)

    if handle is None or handle.tags is None:
        return Track(path=path, readable=False)

    tags = handle.tags
    album_artist = _first(tags, "albumartist", "album artist", "TPE2", "aART")
    track_number, _ = _parse_pair(_first(tags, "tracknumber", "track", "TRCK", "trkn"))

    return Track(
        path=path,
        title=_first(tags, "title", "TIT2", "©nam"),
        artist=_first(tags, "artist", "TPE1", "©ART"),
        album=_first(tags, "album", "TALB", "©alb"),
        album_artist=album_artist,
        genres=tuple(genre_values(tags)),
        year=_parse_year(_first(tags, "date", "year", "TDRC", "TYER", "©day")),
        track_number=track_number,
    )


def genre_values(tags: object) -> list[str]:
    """Collect every genre value, across formats and repeated frames."""
    values: list[str] = []

    for key in ("genre", "GENRE", "Genre", "©gen", "gnre"):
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
        value = value.strip()
        # Bare numeric ID3v1 codes carry no name and must not become a genre.
        if not value or _NUMERIC_CODE.match(value):
            continue
        if value not in cleaned:
            cleaned.append(value)
    return cleaned


def scan(root: Path) -> list[Path]:
    """List audio files below a root, sorted for reproducible runs."""
    return sorted(path for path in root.rglob("*") if path.is_file() and is_audio(path))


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
        value = found[0] if isinstance(found, list) else found
        text = str(value).strip()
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
