"""Command registration and orchestration for Music Scene Organizer."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from pathlib import Path

import yaml

from . import __version__, model_files, tags
from . import export as export_module
from .config import (
    DEFAULT_CONFIG,
    load_config,
    resolve_destinations,
    resolve_export_settings,
    resolve_thresholds,
)
from .inspect_library import add_commands, print_json
from .text_report import decision_dump, print_summary, write_report


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (OSError, ValueError, sqlite3.Error, yaml.YAMLError, RuntimeError) as error:
        print(f"mso: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mso",
        description="Local-first music scene analysis (read-only)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    add_commands(subparsers)
    models = subparsers.add_parser(
        "models", help="verify or explicitly download the two MTG models"
    )
    switches = models.add_mutually_exclusive_group()
    switches.add_argument(
        "--download", action="store_true", help="install missing or damaged files"
    )
    switches.add_argument(
        "--verify", action="store_true", help="offline SHA-256 verification (default)"
    )
    models.set_defaults(handler=model_files.run)

    organize = subparsers.add_parser("organize", help="classify a library and write playlists")
    organize.add_argument("--root", required=True, type=Path, help="directory to scan (read-only)")
    organize.add_argument("--out", type=Path, default=Path("out"), help="output directory")
    organize.add_argument(
        "--config", type=Path, help=f"configuration file (default: ./{DEFAULT_CONFIG})"
    )
    organize.add_argument(
        "--auto",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="automatically sort using local audio analysis and enable caching",
    )
    organize.add_argument(
        "--refine",
        action="store_true",
        help="with --auto, revisit ambiguous tracks with more audio",
    )
    organize.add_argument("--sampler", action="store_true", help="export up to 12 listening picks")
    organize.add_argument(
        "--side-paths", action="store_true", help="also export the 未定风格 collection"
    )
    organize.add_argument("--auto-threshold", type=float, help="override classify.auto_threshold")
    organize.add_argument("--review-margin", type=float, help="override classify.review_margin")
    organize.add_argument(
        "--state",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="use local state (default: on with --auto, otherwise state.enabled)",
    )
    organize.add_argument(
        "--m3u8",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="write M3U8 playlists (default: export.m3u8.enabled)",
    )
    organize.add_argument(
        "--xspf",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="write XSPF playlists (default: export.xspf.enabled)",
    )
    organize.add_argument(
        "--pending-playlist",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="also export the needs-review list (default: export.pending_playlist)",
    )
    organize.add_argument(
        "--path-mode", choices=["relative", "absolute"], help="how playlists reference tracks"
    )
    organize.add_argument(
        "--json", action="store_true", help="print the full decision list as JSON"
    )
    organize.add_argument(
        "--share-summary",
        action="store_true",
        help="also write aggregate statistics without track names or paths",
    )
    organize.set_defaults(handler=run_organize)

    vocabulary = subparsers.add_parser(
        "vocabulary", help="show how raw genre values are interpreted"
    )
    vocabulary.add_argument("--root", required=True, type=Path)
    vocabulary.set_defaults(handler=run_vocabulary)

    return parser


def _progress(done: int, total: int, message: str) -> None:
    if done in (0, 1, total) or done % 50 == 0:
        print(f"[{done}/{total}] {message}", file=sys.stderr, flush=True)


def run_organize(args: argparse.Namespace) -> int:
    from .workspace import Workspace

    config = load_config(args.config)
    auto_threshold, review_margin = resolve_thresholds(args, config)
    settings = resolve_export_settings(args, config)
    auto = args.auto if args.auto is not None else config.get("analyzer", {}).get("enabled", False)
    if args.refine and not auto:
        raise ValueError("--refine requires --auto")
    if (args.sampler or args.side_paths) and not (auto and (settings.m3u8 or settings.xspf)):
        raise ValueError("--sampler and --side-paths require --auto and --m3u8 or --xspf")
    state = config.get("state", {})
    use_state = args.state if args.state is not None else (auto or state.get("enabled", False))
    database = args.out / state.get("path", "mso-state.db") if use_state else None
    roots = [args.root, *(Path(item["path"]) for item in config.get("roots", []))]
    database, settings = resolve_destinations(roots, args.out, database, settings)

    workspace = Workspace(
        args.root,
        args.out,
        state=database,
        auto_threshold=auto_threshold,
        review_margin=review_margin,
        progress=_progress if auto else None,
    )
    if not workspace.library.entries and not workspace.library.unreadable:
        print(f"mso: no audio files under {args.root}", file=sys.stderr)
        return 1
    if args.refine:
        workspace.autosort(progress=_progress, refine=True)
    elif auto:
        workspace.autosort(progress=_progress)
    # An all-failed scan is not an intentional request to empty prior exports.
    written = []
    if workspace.library.entries and (settings.m3u8 or settings.xspf):
        written = workspace.export(
            settings, include_sampler=args.sampler, side_paths=args.side_paths
        )
    report_path = workspace.out / ("scene-report.md" if auto else "needs-review.md")
    result = decision_dump(workspace.library, workspace.audio if auto else {})
    result.update(
        errors=workspace.errors,
        cache_hits=workspace.hits,
        audio_hits=workspace.audio_hits,
        refinement_errors=workspace.refinement_errors,
        refinement_hits=workspace.refinement_hits,
        engine=workspace.engine,
        playlists=[str(path) for path in written],
        report=str(report_path),
    )
    write_report(report_path, workspace.library, result, auto)
    if auto:
        from .report import render

        html_path = workspace.out / "scenes.html"
        export_module.atomic_write(html_path, render(workspace, written))
        result["html_report"] = str(html_path)

    if args.share_summary:
        from . import summary

        share_path = workspace.out / "share-summary.json"
        export_module.atomic_write(share_path, summary.render(result))
        result["share_summary"] = str(share_path)

    if args.json:
        print_json(result)
    else:
        print_summary(result, auto)
    if not workspace.library.entries:
        print("mso: 本次未能读取任何曲目，歌单未更新。", file=sys.stderr)
        return 1
    return 0


def run_vocabulary(args: argparse.Namespace) -> int:
    from . import genres as genre_rules

    counter: Counter[tuple[str, str]] = Counter()
    for path in tags.scan(args.root):
        track = tags.read(path)
        if not track.readable:
            continue
        for item in genre_rules.normalize(list(track.genres)):
            counter[(item.raw, item.kind.value)] += 1

    for (raw, kind), count in sorted(
        counter.items(), key=lambda item: (-item[1], item[0][0].casefold())
    ):
        print(f"{count:5d}  {kind:12s}  {raw}")
    return 0
