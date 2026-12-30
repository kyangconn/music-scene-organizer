"""Command line entry point for the mso analyzer.

The analyzer is a self-contained, local-first tool: it never writes to the music
roots, and every optional capability is a switch, matching the Go tool's
configuration surface.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

import yaml

from . import export as export_module
from . import organize as organize_module
from . import presets, tags

DEFAULT_CONFIG = "mso.yaml"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (OSError, ValueError, sqlite3.Error, yaml.YAMLError, RuntimeError) as error:
        print(f"mso-analyze: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mso-analyze",
        description="Local-first music scene analysis (read-only)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    organize = subparsers.add_parser("organize", help="classify a library and write playlists")
    organize.add_argument("--root", required=True, type=Path, help="directory to scan (read-only)")
    organize.add_argument("--out", type=Path, default=Path("out"), help="output directory")
    organize.add_argument("--config", type=Path, help=f"configuration file (default: ./{DEFAULT_CONFIG})")
    organize.add_argument("--auto", action=argparse.BooleanOptionalAction, default=None,
                          help="automatically sort using local audio analysis and enable caching")
    organize.add_argument("--refine", action="store_true",
                          help="with --auto, revisit ambiguous tracks with more audio")
    organize.add_argument("--sampler", action="store_true", help="export up to 12 listening picks")
    organize.add_argument("--side-paths", action="store_true", help="also export the 未定风格 collection")
    organize.add_argument("--auto-threshold", type=float, help="override classify.auto_threshold")
    organize.add_argument("--review-margin", type=float, help="override classify.review_margin")
    organize.add_argument("--state", action=argparse.BooleanOptionalAction, default=None,
                          help="use local state (default: on with --auto, otherwise state.enabled)")
    organize.add_argument("--m3u8", action=argparse.BooleanOptionalAction, default=None,
                          help="write M3U8 playlists (default: export.m3u8.enabled)")
    organize.add_argument("--xspf", action=argparse.BooleanOptionalAction, default=None,
                          help="write XSPF playlists (default: export.xspf.enabled)")
    organize.add_argument("--pending-playlist", action=argparse.BooleanOptionalAction, default=None,
                          help="also export the needs-review list (default: export.pending_playlist)")
    organize.add_argument("--path-mode", choices=["relative", "absolute"], help="how playlists reference tracks")
    organize.add_argument("--json", action="store_true", help="print the full decision list as JSON")
    organize.add_argument("--share-summary", action="store_true",
                          help="also write aggregate statistics without track names or paths")
    organize.set_defaults(handler=run_organize)

    vocabulary = subparsers.add_parser("vocabulary", help="show how raw genre values are interpreted")
    vocabulary.add_argument("--root", required=True, type=Path)
    vocabulary.set_defaults(handler=run_vocabulary)

    return parser


def _progress(done: int, total: int, message: str) -> None:
    if done in (0, 1, total) or done % 50 == 0:
        print(f"[{done}/{total}] {message}", file=sys.stderr, flush=True)


def _resolve_destinations(
    roots: list[Path], out: Path, database: Path | None, settings: export_module.ExportSettings,
) -> tuple[Path | None, export_module.ExportSettings]:
    """Reject unsafe destinations before creating any cache or report."""
    from .workspace import safe_output

    def checked(path: Path) -> Path:
        for root in roots:
            safe_output(root.expanduser(), path)
        # Normalize before mkdir so a path like music/new/../../out cannot
        # create an intermediate directory inside the source library.
        return path.resolve()

    directories = [checked(out)]
    if settings.m3u8:
        settings = replace(settings, output_dir=checked(settings.output_dir))
        directories.append(settings.output_dir)
    if settings.xspf:
        directory = checked(settings.xspf_output_dir or settings.output_dir)
        settings = replace(settings, xspf_output_dir=directory)
        directories.append(directory)
    for path in directories:
        if path.exists() and not path.is_dir():
            raise ValueError(f"expected an output directory: {path}")
    if database:
        target = checked(database)
        name = target.name.casefold().rstrip(" .")
        if (
            name in {"needs-review.md", "scene-report.md", "scenes.html", "share-summary.json"}
            or name.endswith((".m3u8", ".xspf"))
            or target in directories
        ):
            raise ValueError("state.path must be a separate file from the reports and playlists")
        # Keep the last component intact so the cache can reject linked files.
        database = database.parent.resolve() / database.name
    return database, settings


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
    database, settings = _resolve_destinations(roots, args.out, database, settings)

    workspace = Workspace(
        args.root, args.out, state=database,
        auto_threshold=auto_threshold,
        review_margin=review_margin,
        progress=_progress if auto else None,
    )
    if not workspace.library.entries and not workspace.library.unreadable:
        print(f"mso-analyze: no audio files under {args.root}", file=sys.stderr)
        return 1
    if args.refine:
        workspace.autosort(progress=_progress, refine=True)
    elif auto:
        workspace.autosort(progress=_progress)
    # An all-failed scan is not an intentional request to empty prior exports.
    written = []
    if workspace.library.entries and (settings.m3u8 or settings.xspf):
        written = workspace.export(settings, include_sampler=args.sampler, side_paths=args.side_paths)
    report_path = workspace.out / ("scene-report.md" if auto else "needs-review.md")
    result = decision_dump(workspace.library, workspace.audio if auto else {})
    result.update(
        errors=workspace.errors, cache_hits=workspace.hits, audio_hits=workspace.audio_hits,
        refinement_errors=workspace.refinement_errors, refinement_hits=workspace.refinement_hits,
        engine=workspace.engine,
        playlists=[str(path) for path in written], report=str(report_path),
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
        # Windows pipes can default to GBK, losing non-Chinese metadata.
        payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        if hasattr(sys.stdout, "buffer"):
            sys.stdout.buffer.write((payload + "\n").encode("utf-8"))
        else:
            print(payload)
    else:
        print_summary(result, auto)
    if not workspace.library.entries:
        print("mso-analyze: 本次未能读取任何曲目，歌单未更新。", file=sys.stderr)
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

    for (raw, kind), count in sorted(counter.items(), key=lambda item: (-item[1], item[0][0].casefold())):
        print(f"{count:5d}  {kind:12s}  {raw}")
    return 0


# --- configuration ---------------------------------------------------------


# Shared configuration. Go-only scan options remain valid in a shared file.
_FIELDS = {
    "state": {"enabled", "path"},
    "scan": {"extensions", "follow_symlinks", "min_file_age_seconds"},
    "analyzer": {"enabled", "mode", "endpoint", "timeout_seconds"},
    "classify": {"enabled", "auto_threshold", "review_margin"},
    "review": {"enabled"},
    "sync": {"enabled", "endpoint"},
    "export": {"m3u8", "xspf", "pending_playlist"},
    "export.m3u8": {"enabled", "output_dir", "path_mode"},
    "export.xspf": {"enabled", "output_dir", "path_mode"},
}


def _check_fields(section: dict, fields: set[str], name: str) -> None:
    if not isinstance(section, dict):
        raise ValueError(f"{name} must be a mapping")
    for key, value in section.items():
        if key not in fields:
            raise ValueError(f"unknown configuration key {name}.{key}")
        if key in {"enabled", "pending_playlist", "recursive", "follow_symlinks"} and not isinstance(value, bool):
            raise ValueError(f"{name}.{key} must be true or false")
        if key in {"path", "output_dir"} and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{name}.{key} must be a nonempty path")


def load_config(path: Path | None) -> dict:
    """Only a missing implicit configuration file may fall back to defaults."""
    candidate = path or Path(DEFAULT_CONFIG)
    if path is None and not candidate.exists():
        return {}
    with candidate.open(encoding="utf-8") as handle:
        config = yaml.safe_load(handle)
    if config is None:
        return {}
    _check_fields(config, {key for key in _FIELDS if "." not in key} | {"roots"}, "config")
    for name, fields in _FIELDS.items():
        section = config
        for key in name.split("."):
            section = section.get(key, {})
        _check_fields(section, fields, name)
    roots = config.get("roots", [])
    if not isinstance(roots, list):
        raise ValueError("roots must be a list")
    for index, root in enumerate(roots):
        _check_fields(root, {"path", "recursive"}, f"roots[{index}]")
        if "path" not in root:
            raise ValueError(f"roots[{index}].path is required")

    analyzer = config.get("analyzer", {})
    if analyzer.get("enabled") and analyzer.get("mode") != "local":
        raise ValueError("analyzer.enabled requires analyzer.mode=local, HTTP analysis is not implemented")
    if config.get("sync", {}).get("enabled"):
        raise ValueError("sync.enabled is not supported by this local analyzer")
    if config.get("review", {}).get("enabled"):
        raise ValueError("review.enabled is not implemented. Use --auto to sort without manual review.")
    return config


def resolve_thresholds(args: argparse.Namespace, config: dict) -> tuple[float, float]:
    classify = config.get("classify", {})
    threshold = args.auto_threshold if args.auto_threshold is not None else classify.get("auto_threshold", 0.65)
    margin = args.review_margin if args.review_margin is not None else classify.get("review_margin", 0.12)
    if type(threshold) not in (int, float) or not 0 < threshold <= 1:
        raise ValueError("classify.auto_threshold must be in (0, 1]")
    if type(margin) not in (int, float) or not 0 <= margin <= 1:
        raise ValueError("classify.review_margin must be in [0, 1]")
    return threshold, margin


def resolve_export_settings(args: argparse.Namespace, config: dict) -> export_module.ExportSettings:
    export = config.get("export", {})
    m3u8 = export.get("m3u8", {})
    xspf = export.get("xspf", {})

    def path_mode(name: str) -> export_module.PathMode:
        mode = args.path_mode or export.get(name, {}).get("path_mode", "relative")
        if mode not in ("relative", "absolute"):
            raise ValueError(f"export.{name}.path_mode must be relative or absolute")
        return export_module.PathMode(mode)

    enabled = args.m3u8 if args.m3u8 is not None else m3u8.get("enabled", False)
    xspf_enabled = args.xspf if args.xspf is not None else xspf.get("enabled", False)
    pending = args.pending_playlist if args.pending_playlist is not None else export.get("pending_playlist", False)
    if pending and not (enabled or xspf_enabled):
        raise ValueError("export.pending_playlist requires --m3u8 or --xspf")

    return export_module.ExportSettings(
        m3u8=enabled,
        xspf=xspf_enabled,
        pending_playlist=pending,
        output_dir=(args.out / m3u8.get("output_dir", "playlists")).absolute(),
        path_mode=path_mode("m3u8"),
        xspf_output_dir=(args.out / xspf.get("output_dir", "playlists")).absolute(),
        xspf_path_mode=path_mode("xspf"),
    )


# --- reporting -------------------------------------------------------------


def print_summary(result: dict, auto: bool) -> None:
    summary = result["summary"]
    print(f"分析 {len(result['tracks'])} 首可读曲目，标签缓存命中 {result['cache_hits']} 首")
    if auto:
        print(f"分类引擎 {result['engine']}，音频缓存命中 {result['audio_hits']} 首")
        stages = Counter((row["audio"] or {}).get("stage") for row in result["tracks"])
        if stages["extra"] or stages["full"]:
            print(f"最终使用补充片段 {stages['extra']} 首，整曲分析 {stages['full']} 首，"
                  f"补充分析缓存命中 {result['refinement_hits']} 次")
    if auto and result["weak_count"]:
        print(f"证据较弱的 {result['weak_count']} 首也已归类")
    if result.get("refinement_errors"):
        print(f"补充分析失败 {len(result['refinement_errors'])} 首，保留已有归类，详情见报告")
    for preset, label in export_module.PRESET_LABELS.items():
        if preset in summary:
            print(f"  {preset:15s} {label}  {summary[preset]:4d} 首")
    if auto:
        print(f"附加视图　精选试听 {result['sampler_count']} 首，未定风格 {result['side_count']} 首（已在主歌单中）")
    if result["errors"]:
        print(f"读取或分析异常 {len(result['errors'])} 项，详情见报告")
    if result["playlists"]:
        print("\n已写出歌单")
        for path in result["playlists"]:
            print(f"  {path}")
    print(f"\n分类报告 {result['report']}")
    if auto:
        print(f"浏览器查看 {result['html_report']}")
    if "share_summary" in result:
        print(f"可分享的统计摘要（不含曲名和路径） {result['share_summary']}")


def _md(value: object) -> str:
    """Keep metadata on one line and escape HTML and Markdown table syntax."""
    text = " ".join(str(value).splitlines())
    return re.sub(r"([\\|\x60*_\[\]~])", r"\\\1", html.escape(text, quote=False))


def _measurements(values: dict) -> str:
    def display(number):
        return f"{number:.3f}" if isinstance(number, float) else str(number)
    return " · ".join(f"{export_module.PRESET_LABELS.get(key, key)} {display(value)}"
                      for key, value in values.items())


def write_report(path: Path, library: organize_module.Library, result: dict, auto: bool) -> None:
    labels = export_module.PRESET_LABELS
    summary = result["summary"]
    lines = [
        "# 自动分类报告" if auto else "# 待确认清单",
        "",
        f"分析 {len(library.entries)} 首，无法读取 {summary['unreadable']} 首。分类引擎 {_md(result['engine'])}。",
        "",
        " · ".join(f"{label} {summary[key]} 首" for key, label in labels.items() if key in summary),
        "",
    ]
    if auto and result["weak_count"]:
        lines.extend([f"其中证据较弱的 {result['weak_count']} 首已归入对应场景，无需再次确认。", ""])
    if result["playlists"]:
        lines.extend(["## 本次导出的歌单", ""])
        lines.extend(f"- {_md(item)}" for item in result["playlists"])
        lines.append("")
    if result.get("refinement_errors"):
        lines.extend(["## 补充分析失败（已保留原有归类）", ""])
        for error in result["refinement_errors"]:
            lines.append(f"- {_md(error['path'])} — {_md(error['error'])}")
        lines.append("")
    if result["errors"]:
        lines.extend(["## 读取或分析异常", "", "| 文件 | 原因 |", "| --- | --- |"])
        for error in result["errors"]:
            lines.append(f"| {_md(error['path'])} | {_md(error['error'])} |")
        lines.append("")

    albums = library.review_albums()
    if albums:
        lines.extend([
            "## 待确认专辑", "",
            "同一专辑可能包含多种场景。专辑建议只供参考，不会自动决定整张专辑的分类。", "",
            "| 专辑 | 艺术家 | 曲目数 | 标签线索 | 建议 |",
            "| --- | --- | ---: | --- | --- |",
        ])
        for group in albums:
            hints = "、".join(f"{value}×{count}" for value, count in group.hints.most_common(3))
            lines.append(f"| {_md(group.album)} | {_md(group.artist)} | {group.size} | "
                         f"{_md(hints)} | {labels.get(group.suggestion, '')} |")
        lines.append("")

    lines.extend(["## 曲目明细", "", "| 曲目 | 艺术家 | 专辑 | 场景 | 流派标签 | 依据 | 文件 |",
                  "| --- | --- | --- | --- | --- | --- | --- |"])
    for row in result["tracks"]:
        scene = labels[row["preset"] or row["outcome"]]
        if row["weak"]:
            scene += "（弱证据，已归类）"
        audio = row["audio"] or {}
        evidence = [audio.get("reason") or row["reason"]]
        for key in ("scores", "metrics"):
            if audio.get(key):
                evidence.append(_measurements(audio[key]))
        fields = [row["title"], row["artist"], row["album"], scene, "、".join(row["genres"]),
                  " / ".join(evidence), row["path"]]
        lines.append("| " + " | ".join(map(_md, fields)) + " |")
    export_module.atomic_write(path, ("\n".join(lines) + "\n").encode("utf-8"))


def _decision(decision: presets.Decision) -> dict:
    return {
        "outcome": decision.outcome.value,
        "preset": decision.preset,
        "confidence": round(decision.confidence, 3),
        "evidence": decision.evidence,
        "reason": decision.reason,
    }


def decision_dump(library: organize_module.Library, audio: dict[Path, dict] | None = None) -> dict:
    tracks = []
    for entry in library.entries:
        track = entry.track
        evidence = (audio or {}).get(track.path)
        tracks.append({
            "path": str(track.path),
            "title": track.display_title,
            "album": track.display_album,
            "artist": track.artist or track.display_artist,
            "genres": list(entry.raw_genres),
            "normalized": list(entry.canonical_ids),
            "unknown_values": list(entry.unknown_values),
            **_decision(entry.decision),
            "album_suggestion": entry.album_suggestion,
            "source": "manual" if entry.override else ("auto" if evidence else "rule"),
            "override": entry.override,
            "automatic": _decision(entry.automatic),
            "audio": evidence,
            "weak": bool(entry.decision.preset and evidence and evidence.get("weak")),
        })
    return {
        "summary": {name: len(group) for name, group in library.by_preset.items()} | {
            "out_of_scope": len(library.out_of_scope),
            "review": len(library.review),
            "unreadable": len(library.unreadable),
        },
        "weak_count": sum(row["weak"] for row in tracks),
        "sampler_count": sum(bool((row["audio"] or {}).get("sampler_rank")) for row in tracks),
        "side_count": sum(bool((row["audio"] or {}).get("side_path")) for row in tracks),
        "tracks": tracks,
    }


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
