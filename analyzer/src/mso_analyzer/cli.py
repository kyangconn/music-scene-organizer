"""Command line entry point for the mso analyzer.

The analyzer is a self-contained, local-first tool: it never writes to the music
roots, and every optional capability is a switch, matching the Go tool's
configuration surface.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict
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
    except NotImplementedError as error:
        print(f"mso-analyze: {error}", file=sys.stderr)
        return 2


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
    organize.add_argument("--auto-threshold", type=float, help="override classify.auto_threshold")
    organize.add_argument("--review-margin", type=float, help="override classify.review_margin")
    organize.add_argument("--m3u8", action=argparse.BooleanOptionalAction, default=None,
                          help="write M3U8 playlists (default: export.m3u8.enabled)")
    organize.add_argument("--xspf", action=argparse.BooleanOptionalAction, default=None,
                          help="write XSPF playlists (declared, not implemented)")
    organize.add_argument("--pending-playlist", action=argparse.BooleanOptionalAction, default=None,
                          help="also export the needs-review list (default: export.pending_playlist)")
    organize.add_argument("--path-mode", choices=["relative", "absolute"], help="how playlists reference tracks")
    organize.add_argument("--json", action="store_true", help="print the full decision list as JSON")
    organize.set_defaults(handler=run_organize)

    vocabulary = subparsers.add_parser("vocabulary", help="show how raw genre values are interpreted")
    vocabulary.add_argument("--root", required=True, type=Path)
    vocabulary.set_defaults(handler=run_vocabulary)

    return parser


def run_organize(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    auto_threshold, review_margin = resolve_thresholds(args, config)
    settings = resolve_export_settings(args, config)

    paths = tags.scan(args.root)
    if not paths:
        print(f"mso-analyze: no audio files under {args.root}", file=sys.stderr)
        return 1

    library = organize_module.organize(
        [tags.read(path) for path in paths],
        auto_threshold=auto_threshold,
        review_margin=review_margin,
    )

    playlists = {
        preset: [entry.track.path for entry in entries]
        for preset, entries in library.by_preset.items()
    }
    if settings.pending_playlist:
        playlists["review"] = [entry.track.path for entry in library.review]

    written = export_module.export_playlists(
        playlists, _with_output_dir(settings, args.out / "playlists")
    )
    report_path = write_report(args.out, library, written)

    if args.json:
        print(json.dumps(decision_dump(library), ensure_ascii=False, indent=2))
    else:
        print_summary(library, written, report_path)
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


def load_config(path: Path | None) -> dict:
    """Load the shared mso configuration when it exists.

    The analyzer reads the same file as the Go tool so one configuration drives
    both; a missing file simply means built-in defaults.
    """
    candidate = path or Path(DEFAULT_CONFIG)
    if not candidate.exists():
        return {}
    with candidate.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def resolve_thresholds(args: argparse.Namespace, config: dict) -> tuple[float, float]:
    classify = config.get("classify") or {}
    auto_threshold = args.auto_threshold
    if auto_threshold is None:
        auto_threshold = float(classify.get("auto_threshold", 0.65))
    review_margin = args.review_margin
    if review_margin is None:
        review_margin = float(classify.get("review_margin", 0.12))
    return auto_threshold, review_margin


def resolve_export_settings(args: argparse.Namespace, config: dict) -> export_module.ExportSettings:
    export = config.get("export") or {}
    m3u8 = export.get("m3u8") or {}
    xspf = export.get("xspf") or {}

    enabled = args.m3u8 if args.m3u8 is not None else bool(m3u8.get("enabled", False))
    xspf_enabled = args.xspf if args.xspf is not None else bool(xspf.get("enabled", False))
    pending = (
        args.pending_playlist
        if args.pending_playlist is not None
        else bool(export.get("pending_playlist", False))
    )
    path_mode = args.path_mode or m3u8.get("path_mode", "relative")

    return export_module.ExportSettings(
        m3u8=enabled,
        xspf=xspf_enabled,
        pending_playlist=pending,
        output_dir=Path(m3u8.get("output_dir", "playlists")),
        path_mode=export_module.PathMode(path_mode),
    )


def _with_output_dir(settings: export_module.ExportSettings, output_dir: Path) -> export_module.ExportSettings:
    return export_module.ExportSettings(
        m3u8=settings.m3u8,
        xspf=settings.xspf,
        pending_playlist=settings.pending_playlist,
        output_dir=output_dir,
        path_mode=settings.path_mode,
    )


# --- reporting -------------------------------------------------------------


def print_summary(library: organize_module.Library, written: list[Path], report_path: Path) -> None:
    total = len(library.entries)
    print(f"分析 {total} 首可读曲目" + (f"，{len(library.unreadable)} 首无法解析" if library.unreadable else ""))
    print()

    for preset in presets.PRESETS:
        label = export_module.PRESET_LABELS[preset]
        print(f"  {preset:15s} {label}  {len(library.by_preset[preset]):4d} 首")

    print(f"  {'out_of_scope':15s} {export_module.PRESET_LABELS['out_of_scope']}  {len(library.out_of_scope):4d} 首")
    print(f"  {'review':15s} {export_module.PRESET_LABELS['review']}  {len(library.review):4d} 首")

    albums = library.review_albums()
    singles = library.review_singles()
    if albums:
        suggested = sum(1 for group in albums if group.suggestion)
        print()
        print(f"待确认：{len(albums)} 张专辑覆盖 {sum(group.size for group in albums)} 首，"
              f"只需 {len(albums)} 个决定（其中 {suggested} 组已有专辑多数票建议）")
        print(f"另有 {len(singles)} 首单曲无法靠专辑归并")
    if written:
        print()
        print("已写出歌单：")
        for path in written:
            print(f"  {path}")
    print(f"\n完整决策与待确认清单：{report_path}")


def write_report(out_dir: Path, library: organize_module.Library, written: list[Path]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "needs-review.md"

    lines: list[str] = []
    lines.append("# 待确认清单")
    lines.append("")
    lines.append("每张专辑只要给一个答案，整张就归入对应预设；不改源文件。")
    lines.append("")
    lines.append("「建议」只是同一专辑里已定曲目的多数意见，**不是结论**——一张 OST 里完全")
    lines.append("可能既有静谧也有律动，所以它只用来省一次输入，不用来替你拍板。")
    lines.append("")

    albums = library.review_albums()
    if albums:
        lines.append(f"## 按专辑（{len(albums)} 个决定，覆盖 {sum(g.size for g in albums)} 首）")
        lines.append("")
        lines.append("| # | 曲目数 | 专辑 | 艺术家 | 标签线索 | 建议 | 你的决定 |")
        lines.append("| - | -----: | ---- | ------ | -------- | ---- | -------- |")
        for index, group in enumerate(albums, start=1):
            hints = "、".join(f"{value}×{count}" for value, count in group.hints.most_common(3)) or "（无流派标签）"
            suggestion = export_module.PRESET_LABELS.get(group.suggestion, "") if group.suggestion else ""
            lines.append(
                f"| {index} | {group.size} | {group.album} | {group.artist} | {hints} "
                f"| {suggestion} | |"
            )
        lines.append("")

    singles = library.review_singles()
    if singles:
        lines.append(f"## 单曲（{len(singles)} 首，专辑信息帮不上忙）")
        lines.append("")
        for entry in singles:
            hints = "、".join(entry.raw_genres) or "（无流派标签）"
            lines.append(f"- `{entry.track.path.name}` — {hints}")
        lines.append("")

    out_of_scope = library.out_of_scope
    if out_of_scope:
        lines.append(f"## 四类之外（{len(out_of_scope)} 首，按流派判定不属于这四个场景）")
        lines.append("")
        for entry in out_of_scope:
            lines.append(f"- `{entry.track.path.name}` — {'、'.join(entry.raw_genres)}")
        lines.append("")

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def decision_dump(library: organize_module.Library) -> dict:
    return {
        "summary": {
            preset: len(library.by_preset[preset]) for preset in presets.PRESETS
        }
        | {
            "out_of_scope": len(library.out_of_scope),
            "review": len(library.review),
            "unreadable": len(library.unreadable),
        },
        "tracks": [
            {
                "path": str(entry.track.path),
                "album": entry.track.display_album,
                "artist": entry.track.display_artist,
                "genres": list(entry.raw_genres),
                "normalized": list(entry.canonical_ids),
                "unknown_values": list(entry.unknown_values),
                "outcome": entry.decision.outcome.value,
                "preset": entry.decision.preset,
                "confidence": round(entry.decision.confidence, 3),
                "inherited_from_album": entry.inherited_from_album,
                "reason": entry.decision.reason,
            }
            for entry in library.entries
        ],
    }


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
