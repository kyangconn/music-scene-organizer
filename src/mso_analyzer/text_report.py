"""Render CLI summaries, Markdown and the detailed machine-readable result."""

from __future__ import annotations

import html
import re
from collections import Counter
from pathlib import Path

from . import export as export_module
from . import organize as organize_module
from . import presets


def print_summary(result: dict, auto: bool) -> None:
    summary = result["summary"]
    print(f"分析 {len(result['tracks'])} 首可读曲目，标签缓存命中 {result['cache_hits']} 首")
    if auto:
        print(f"分类引擎 {result['engine']}，音频缓存命中 {result['audio_hits']} 首")
        stages = Counter((row["audio"] or {}).get("stage") for row in result["tracks"])
        if stages["extra"] or stages["full"]:
            print(
                f"最终使用补充片段 {stages['extra']} 首，整曲分析 {stages['full']} 首，"
                f"补充分析缓存命中 {result['refinement_hits']} 次"
            )
    if auto and result["weak_count"]:
        print(f"证据较弱的 {result['weak_count']} 首也已归类")
    if result.get("refinement_errors"):
        print(f"补充分析失败 {len(result['refinement_errors'])} 首，保留已有归类，详情见报告")
    for preset, label in export_module.PRESET_LABELS.items():
        if preset in summary:
            print(f"  {preset:15s} {label}  {summary[preset]:4d} 首")
    if auto:
        print(
            f"附加视图　精选试听 {result['sampler_count']} 首，未定风格 {result['side_count']} 首（已在主歌单中）"
        )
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

    return " · ".join(
        f"{export_module.PRESET_LABELS.get(key, key)} {display(value)}"
        for key, value in values.items()
    )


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
        lines.extend(
            [f"其中证据较弱的 {result['weak_count']} 首已归入对应场景，无需再次确认。", ""]
        )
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
        lines.extend(
            [
                "## 待确认专辑",
                "",
                "同一专辑可能包含多种场景。专辑建议只供参考，不会自动决定整张专辑的分类。",
                "",
                "| 专辑 | 艺术家 | 曲目数 | 标签线索 | 建议 |",
                "| --- | --- | ---: | --- | --- |",
            ]
        )
        for group in albums:
            hints = "、".join(f"{value}×{count}" for value, count in group.hints.most_common(3))
            lines.append(
                f"| {_md(group.album)} | {_md(group.artist)} | {group.size} | "
                f"{_md(hints)} | {labels.get(group.suggestion, '')} |"
            )
        lines.append("")

    lines.extend(
        [
            "## 曲目明细",
            "",
            "| 曲目 | 艺术家 | 专辑 | 场景 | 流派标签 | 依据 | 文件 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in result["tracks"]:
        scene = labels[row["preset"] or row["outcome"]]
        if row["weak"]:
            scene += "（弱证据，已归类）"
        audio = row["audio"] or {}
        evidence = [audio.get("reason") or row["reason"]]
        for key in ("scores", "metrics"):
            if audio.get(key):
                evidence.append(_measurements(audio[key]))
        fields = [
            row["title"],
            row["artist"],
            row["album"],
            scene,
            "、".join(row["genres"]),
            " / ".join(evidence),
            row["path"],
        ]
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
        tracks.append(
            {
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
            }
        )
    return {
        "summary": {name: len(group) for name, group in library.by_preset.items()}
        | {
            "out_of_scope": len(library.out_of_scope),
            "review": len(library.review),
            "unreadable": len(library.unreadable),
        },
        "weak_count": sum(row["weak"] for row in tracks),
        "sampler_count": sum(bool((row["audio"] or {}).get("sampler_rank")) for row in tracks),
        "side_count": sum(bool((row["audio"] or {}).get("side_path")) for row in tracks),
        "tracks": tracks,
    }
