"""Validate YAML and resolve explicit command-line overrides once."""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

import yaml

from . import export as export_module

DEFAULT_CONFIG = "mso.yaml"


def resolve_destinations(
    roots: list[Path],
    out: Path,
    database: Path | None,
    settings: export_module.ExportSettings,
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


# A legacy roots list is also protected against output writes.
_FIELDS = {
    "state": {"enabled", "path"},
    "analyzer": {"enabled", "mode"},
    "classify": {"auto_threshold", "review_margin"},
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
        if key in {"enabled", "pending_playlist", "recursive"} and not isinstance(value, bool):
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
    if isinstance(config, dict):
        for key in ("sync", "review"):
            if key in config:
                raise ValueError(f"{key}.enabled is unsupported. Remove the old {key} section.")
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
        _check_fields(root, {"path"}, f"roots[{index}]")
        if "path" not in root:
            raise ValueError(f"roots[{index}].path is required")

    analyzer = config.get("analyzer", {})
    if analyzer.get("enabled") and analyzer.get("mode") != "local":
        raise ValueError(
            "analyzer.enabled requires analyzer.mode=local, HTTP analysis is not implemented"
        )
    return config


def resolve_thresholds(args: argparse.Namespace, config: dict) -> tuple[float, float]:
    classify = config.get("classify", {})
    threshold = (
        args.auto_threshold
        if args.auto_threshold is not None
        else classify.get("auto_threshold", 0.65)
    )
    margin = (
        args.review_margin
        if args.review_margin is not None
        else classify.get("review_margin", 0.12)
    )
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
    pending = (
        args.pending_playlist
        if args.pending_playlist is not None
        else export.get("pending_playlist", False)
    )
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
