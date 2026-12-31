"""Read local audio metadata with TinyTag and preserve repeated genre fields."""

from __future__ import annotations

import csv
import io
import math
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

from tinytag import TinyTag

from .decoder import ffmpeg
from .wrapped import payload_offset

AUDIO_SUFFIXES = frozenset(
    {
        ".aac",
        ".aif",
        ".aiff",
        ".ape",
        ".dsf",
        ".flac",
        ".m4a",
        ".mp3",
        ".oga",
        ".ogg",
        ".opus",
        ".wav",
        ".wma",
        ".wv",
    }
)

_NUMERIC_CODE = re.compile(r"^\(?\d{1,3}\)?$")
_FFMPEG_SUFFIXES = frozenset({".aac", ".ape", ".dsf", ".wv"})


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


def _ffmpeg_metadata(path: Path) -> tuple[dict, float]:
    """Probe formats outside TinyTag's vocabulary without decoding audio."""
    result = subprocess.run(
        [
            ffmpeg(),
            "-hide_banner",
            "-nostdin",
            "-nostats",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "aac,ape,dsf,wv",
            "-i",
            str(path.resolve(strict=True)),
            "-map",
            "0:a:0",
            "-map_metadata",
            "0",
            "-map_chapters",
            "-1",
            "-c",
            "copy",
            "-t",
            "0",
            "-f",
            "ffmetadata",
            "pipe:1",
        ],
        capture_output=True,
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise ValueError(
            result.stderr.decode("utf-8", "replace").strip()[-300:] or "FFmpeg probe failed"
        )
    duration = 0.0
    match = re.search(rb"(?m)^  Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    if match:
        hours, minutes, seconds = map(float, match.groups())
        duration = hours * 3600 + minutes * 60 + seconds

    fields: dict[str, list[str]] = {}
    # FFmetadata escapes delimiters and embedded newlines with a backslash.
    text = io.StringIO(result.stdout.decode("utf-8", "replace"))
    for row in csv.reader(text, delimiter="=", escapechar="\\", quoting=csv.QUOTE_NONE):
        if len(row) == 1 and row[0].startswith("["):
            break  # End of container tags.
        if len(row) == 2:
            fields.setdefault(row[0].casefold(), []).append(row[1])
    return fields, duration


def _metadata(path: Path) -> tuple[dict, float]:
    with path.open("rb") as stream:
        header = stream.read(8)
        stream.seek(0)
        offset = payload_offset(path) if header.startswith(b"ID3") else 0
        outer = {}
        if offset:
            # Parse the external ID3 as tags only. Scanning an M4A payload as
            # MPEG frames can give a plausible but completely wrong duration.
            outer = TinyTag.get(file_obj=stream, duration=False).as_dict()
            tag = TinyTag.get(file_obj=_Payload(stream, offset))
        elif path.suffix.lower() in _FFMPEG_SUFFIXES and header[4:] != b"ftyp":
            return _ffmpeg_metadata(path)
        else:
            # Detect the container from the bytes, even for a mislabeled file.
            tag = TinyTag.get(file_obj=stream)
        if not tag.samplerate and not tag.duration:
            raise ValueError("No recognizable audio stream")
        # as_dict() combines the main genre and all repeated Vorbis/ID3 values.
        return tag.as_dict() | outer, float(tag.duration or 0)


def read(path: Path) -> Track:
    """Read one file. Valid audio without tags can still be reviewed by ear."""
    try:
        tags, duration = _metadata(path)
        if not math.isfinite(duration) or duration < 0:
            duration = 0.0
        number = _first(tags, "track", "tracknumber")
        return Track(
            path=path,
            title=_first(tags, "title"),
            artist=_first(tags, "display artist", "artist", "author"),
            album=_first(tags, "album"),
            album_artist=_first(tags, "albumartist", "album artist", "album_artist"),
            genres=tuple(genre_values(tags)),
            year=_parse_year(_first(tags, "date", "year")),
            track_number=_parse_pair(number)[0],
            duration=duration,
        )
    except Exception as error:
        # Container-specific parsing can fail when accessing individual frames.
        return Track(path=path, readable=False, error=f"{type(error).__name__}: {error}")


def genre_values(tags: dict) -> list[str]:
    """Collect every genre value, across formats and repeated frames."""
    values: list[str] = []

    for key in ("genre", "GENRE", "Genre", "©gen", "gnre", "WM/Genre"):
        found = tags.get(key)
        if found is None:
            continue
        values.extend(str(item) for item in (found if isinstance(found, list) else [found]))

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


def scan(
    root: Path, *, recursive: bool = True, issues: list[dict[str, str]] | None = None
) -> list[Path]:
    """Skip links. If requested, collect descendant errors while keeping the root strict."""
    info = root.lstat()
    if _is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise NotADirectoryError(f"Expected a directory, not a link or file: {root}")

    found: list[Path] = []
    directories = [root]
    while directories:
        directory = directories.pop()
        try:
            with os.scandir(directory) as children:
                for child in children:
                    path = Path(child.path)
                    try:
                        info = child.stat(follow_symlinks=False)
                    except OSError as error:
                        if issues is None:
                            raise
                        issues.append({"path": str(path), "error": str(error)})
                        continue
                    if _is_link(info):
                        continue
                    if recursive and stat.S_ISDIR(info.st_mode):
                        directories.append(path)
                    elif stat.S_ISREG(info.st_mode) and is_audio(path):
                        found.append(path)
        except OSError as error:
            if directory == root or issues is None:
                raise
            issues.append({"path": str(directory), "error": str(error)})
    return sorted(found, key=lambda path: (str(path).casefold(), str(path)))


def _first(tags: dict, *keys: str) -> str:
    for key in keys:
        values = tags.get(key, [])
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
