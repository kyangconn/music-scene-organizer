"""Read-only discovery and tag statistics, independent of analysis and state."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from . import tags


def add_commands(subparsers) -> None:
    scan = subparsers.add_parser(
        "scan", help="list audio files and total size without reading tags"
    )
    stats = subparsers.add_parser("stats", help="summarize tag coverage, genres, artists and years")
    for command in (scan, stats):
        command.add_argument(
            "--root", required=True, type=Path, help="directory to scan (read-only)"
        )
        command.add_argument(
            "--recursive",
            action=argparse.BooleanOptionalAction,
            default=True,
            help="include subdirectories (default: on)",
        )
        command.add_argument("--json", action="store_true", help="print a JSON report")
    scan.add_argument(
        "--list", action="store_true", help="include individual paths in the text report"
    )
    scan.add_argument(
        "--min-file-age-seconds",
        type=int,
        default=0,
        metavar="N",
        help="skip files modified in the last N seconds (default: 0)",
    )
    stats.add_argument(
        "--top",
        type=int,
        default=25,
        metavar="N",
        help="rows per distribution (default: 25, 0 for all)",
    )
    scan.set_defaults(handler=_scan)
    stats.set_defaults(handler=_stats)


def print_json(data: dict) -> None:
    """Keep redirected JSON in UTF-8 even with a legacy Windows code page."""
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write((text + "\n").encode("utf-8", errors="backslashreplace"))
    else:
        print(text)


def _print_issues(issues: list[dict]) -> None:
    if issues:
        print(f"\n读取异常 {len(issues)} 项")
        for row in issues:
            print(f"  {row['path']}  {row['error']}")


def _size(total: int) -> str:
    if total < 1024:
        return f"{total} B"
    value = float(total)
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB", "EiB"):
        value /= 1024
        if value < 1024:
            return f"{value:.1f} {unit}"
    return f"{total:,} B"


def _scan(args: argparse.Namespace) -> int:
    age = args.min_file_age_seconds
    if age < 0:
        raise ValueError("--min-file-age-seconds must be non-negative")
    root = args.root.expanduser().absolute()
    issues = []
    tracks = []
    skipped = 0
    cutoff = time.time_ns() - age * 1_000_000_000
    for path in tags.scan(root, recursive=args.recursive, issues=issues):
        try:
            info = path.lstat()
            if age and info.st_mtime_ns > cutoff:
                skipped += 1
                continue
            modified = datetime.fromtimestamp(info.st_mtime, timezone.utc)
        except (OSError, OverflowError, ValueError) as exc:
            issues.append({"path": str(path), "error": str(exc)})
            continue
        tracks.append(
            {
                "path": str(path),
                "root": str(root),
                "size": info.st_size,
                "modified_at": modified.isoformat(timespec="seconds"),
            }
        )

    total = sum(row["size"] for row in tracks)
    counts = {"tracks": len(tracks), "bytes": total}
    issues.sort(key=lambda row: row["path"])
    if args.json:
        print_json(
            {
                "roots": [{"path": str(root), "recursive": args.recursive, **counts}],
                "tracks": tracks,
                "issues": issues,
                "summary": {**counts, "skipped_too_recent": skipped, "issues": len(issues)},
            }
        )
    else:
        print(f"扫描 {root}，发现 {len(tracks)} 首，共 {_size(total)}")
        if age:
            print(f"跳过最近 {age} 秒内修改的文件 {skipped} 个")
        if args.list:
            for row in tracks:
                print(f"  {row['path']}")
        _print_issues(issues)
    return 0


def _genres(track: tags.Track) -> list[str]:
    """Count literal spellings once per track. Preserve multi-word genre names."""
    distinct = {}
    for value in track.genres:
        for item in re.split(r"[/;\\|]", value):
            if part := item.strip():
                distinct.setdefault(part.casefold(), part)
    return list(distinct.values())


def _rank(values: Iterable[str], top: int) -> tuple[int, list[dict]]:
    spelling = {}
    counts = Counter(spelling.setdefault(value.casefold(), value) for value in values)
    ordered = sorted(counts, key=lambda value: (-counts[value], value.casefold()))
    # Preserve the original JSON field names used by statistics consumers.
    return len(counts), [{"Value": v, "Count": counts[v]} for v in ordered[: top or None]]


def _stats(args: argparse.Namespace) -> int:
    if args.top < 0:
        raise ValueError("--top must be non-negative")
    issues = []
    paths = tags.scan(args.root.expanduser().absolute(), recursive=args.recursive, issues=issues)
    readable = []
    for path in paths:
        track = tags.read(path)
        if track.readable:
            readable.append(track)
        else:
            issues.append({"path": str(path), "error": track.error or "Unknown format"})
    issues.sort(key=lambda row: row["path"])

    # Only count supported metadata, excluding duration and filename fallbacks.
    tagged = [
        t
        for t in readable
        if any((t.title, t.artist, t.album_artist, t.album, t.genres, t.year, t.track_number))
    ]
    genres = [_genres(t) for t in tagged]
    artists = [t.artist for t in tagged if t.artist]
    albums = [t.album for t in tagged if t.album]
    years = [str(t.year) for t in tagged if t.year]
    report = {
        "tracks": len(paths),
        "tagged": len(tagged),
        "no_tags": len(readable) - len(tagged),
        "unreadable": len(paths) - len(readable),
        "issues": issues,
        "with_title": sum(bool(t.title) for t in tagged),
        "with_genre": sum(map(bool, genres)),
        "with_artist": len(artists),
        "with_album": len(albums),
        "with_year": len(years),
        "distinct_albums": len({name.casefold() for name in albums}),
    }
    report["distinct_genres"], report["genres"] = _rank(
        (v for group in genres for v in group), args.top
    )
    report["distinct_artists"], report["artists"] = _rank(artists, args.top)
    report["distinct_years"], report["years"] = _rank(years, args.top)
    if args.json:
        print_json(report)
    else:
        print(
            f"共 {len(paths)} 首，有标签 {len(tagged)} 首，无可用标签 {report['no_tags']} 首，"
            f"读取失败 {report['unreadable']} 首"
        )
        for key, label in (
            ("title", "曲名"),
            ("genre", "流派"),
            ("artist", "艺术家"),
            ("album", "专辑"),
            ("year", "年份"),
        ):
            count = report["with_" + key]
            print(f"  {label}  {count} 首  {count / len(paths) if paths else 0:.1%}")
        print(f"不同专辑 {report['distinct_albums']} 张")
        for key, label in (("genres", "流派"), ("artists", "艺术家"), ("years", "年份")):
            if report[key]:
                print(f"\n{label}  显示 {len(report[key])} / {report['distinct_' + key]} 项")
                for item in report[key]:
                    print(f"  {item['Count']:6}  {item['Value']}")
        _print_issues(issues)
    return 0
