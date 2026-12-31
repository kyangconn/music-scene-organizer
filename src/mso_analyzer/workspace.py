"""One read-only library, with optional resumable on-disk analysis."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from typing import Callable

from . import export, organize, presets, sampler, tags

Progress = Callable[[int, int, str], None]


def safe_output(root: Path, path: Path) -> Path:
    """Check logical and physical paths, including existing directory junctions."""
    root = root.resolve()
    absolute = Path(os.path.abspath(path))
    physical = path.resolve()
    if absolute.is_relative_to(root) or physical.is_relative_to(root):
        raise ValueError(f"输出位置必须在音乐目录之外，请另选目录。{path}")
    return physical


def signature(path: Path) -> str:
    info = path.stat()
    return f"{info.st_size}:{info.st_mtime_ns}"


class Cache:
    """Store only derived evidence. Re-score on every run, even on cache hits."""

    def __init__(self, root: Path, path: Path | None):
        self.root = root
        self.path = path.parent.resolve() / path.name if path else None

    @contextmanager
    def open(self):
        if self.path is not None:
            path = self.path
            # SQLite writes in place and can create journal files alongside the DB.
            for suffix in ("", "-journal", "-wal", "-shm"):
                target = Path(str(path) + suffix)
                safe_output(self.root, target)
                if os.path.lexists(target) and (
                    tags._is_link(target.lstat())
                    or target.stat().st_nlink > 1
                    or not target.is_file()
                ):
                    raise ValueError(f"状态库必须使用独立的本地文件。{target}")
            path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path or ":memory:")) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS observations(
                file TEXT, kind TEXT, signature TEXT, payload TEXT,
                PRIMARY KEY(file,kind))""")
            db.execute("PRAGMA synchronous=NORMAL")
            yield db

    @staticmethod
    def get(db, path, kind, stamp):
        result = db.execute(
            "SELECT payload FROM observations WHERE file=? AND kind=? AND signature=?",
            (str(path), kind, stamp),
        ).fetchone()
        return json.loads(result[0]) if result else None

    @staticmethod
    def put(db, path, kind, stamp, value):
        db.execute(
            "INSERT OR REPLACE INTO observations VALUES(?,?,?,?)",
            (
                str(path),
                kind,
                stamp,
                json.dumps(value, ensure_ascii=False, allow_nan=False),
            ),
        )


class Workspace:
    def __init__(
        self,
        root: Path,
        out: Path,
        *,
        state: Path | None = None,
        auto_threshold: float = 0.65,
        review_margin: float = 0.12,
        progress: Progress | None = None,
    ):
        self.root = root.expanduser().resolve(strict=True)
        self.out = safe_output(self.root, out)
        self.cache = Cache(self.root, state)
        self.hits = self.audio_hits = 0
        self.refinement_hits = 0
        self.refinement_errors: list[dict] = []
        self.audio: dict[Path, dict] = {}
        self.engine = "tags"
        self.tracks: list[tags.Track] = []
        self.stamps: dict[Path, str] = {}
        self.options = dict(auto_threshold=auto_threshold, review_margin=review_margin)
        paths = tags.scan(self.root)
        with self.cache.open() as db:
            for i, path in enumerate(paths, 1):
                stamp = self.stamps[path] = signature(path)
                record = Cache.get(db, path, "tags-v2", stamp)
                if record:
                    record["genres"] = tuple(record["genres"])
                    track = tags.Track(path, **record)
                    self.hits += 1
                else:
                    track = tags.read(path)
                    if track.readable:
                        data = asdict(track)
                        del data["path"]
                        Cache.put(db, path, "tags-v2", stamp, data)
                self.tracks.append(track)
                if progress and (i % 10 == 0 or i == len(paths)):
                    progress(i, len(paths), path.name)
                if i % 100 == 0:
                    db.commit()
            db.commit()
        self.library = organize.organize(self.tracks, **self.options)
        self.errors = [
            {"path": str(t.path), "error": t.error} for t in self.tracks if not t.readable
        ]

    def autosort(self, progress: Progress | None = None, *, refine: bool = False) -> None:
        """Classify audible files, including formats the tag parser cannot open."""
        try:
            from . import routing
            from .decoder import ffmpeg
        except ImportError as exc:
            raise RuntimeError(f"自动分类需要安装 audio 依赖。{exc}") from exc

        ffmpeg()
        analyzer = routing.Analyzer()
        self.engine = f"{analyzer.name} · 场景规则 v3"
        observations = {}
        self.errors, self.audio_hits = [], 0
        self.refinement_errors, self.refinement_hits = [], 0
        total = len(self.tracks)
        if progress:
            progress(0, total, self.engine)
        with self.cache.open() as db:
            for index, track in enumerate(self.tracks, 1):
                path, stamp = track.path, self.stamps[track.path]
                try:
                    cached = Cache.get(db, path, analyzer.version, stamp)
                    if cached:
                        self.audio_hits += 1
                        observations[path] = cached
                    else:
                        record = analyzer.observe(track)
                        if signature(path) != stamp:
                            raise ValueError("扫描期间文件发生变化，已跳过，下次运行将重试")
                        Cache.put(db, path, analyzer.version, stamp, record)
                        observations[path] = record
                        # A stopped job can resume from its last completed song.
                        db.commit()
                except (OSError, ValueError) as exc:
                    self.errors.append({"path": str(path), "error": str(exc)})
                if progress:
                    progress(index, total, path.name)
        # A broken tag must not suppress a successful decode. Conversely, avoid
        # exporting a known-broken file just because it had a valid genre tag.
        tracks = [replace(t, readable=t.path in observations) for t in self.tracks]
        self.library = organize.organize(tracks, suggest_from_album=False, **self.options)
        self.audio = routing.assign(self.library.entries, observations)
        if refine:
            self._refine(analyzer, observations, progress)
        for rank, path in enumerate(sampler.select(self.library.entries, self.audio), start=1):
            self.audio[path]["sampler_rank"] = rank
        for entry in self.library.entries:
            result = self.audio[entry.track.path]
            if entry.override is None:
                entry.decision = presets.Decision(
                    presets.Outcome.PRESET,
                    preset=result["preset"],
                    reason=result["reason"],
                    confidence=result["scores"][result["preset"]],
                )

    def _refine(self, analyzer, observations: dict[Path, list[dict]], progress: Progress | None):
        """Keep the original cache reusable and commit each extra pass independently."""
        from . import acoustics, routing

        # Some decodable containers have no parseable metadata or cached length.
        for entry in self.library.entries:
            if not entry.track.duration:
                path = entry.track.path
                duration = acoustics.probe_duration(path)
                if duration > 0:
                    entry.track = replace(entry.track, duration=duration)
        # Always use the most complete valid observations already available.
        # A change in the preference table must not discard a full v2 pass.
        with self.cache.open() as db:
            for entry in self.library.entries:
                path = entry.track.path
                for stage in ("full", "extra"):
                    kind = f"{analyzer.version}-{stage}-v1"
                    record = Cache.get(db, path, kind, self.stamps[path])
                    if not record:
                        continue
                    if stage == "extra":
                        if len(observations[path]) != 3:
                            continue
                        record = routing.merge_sections(observations[path], record)
                    self.audio[path] = routing.route(entry, record, stage=stage)
                    self.refinement_hits += 1
                    break
        todo = [
            e
            for e in self.library.entries
            if routing.next_pass(self.audio[e.track.path], e.track.duration)
        ]
        if progress and todo:
            progress(0, len(todo), "对分数接近或不稳定的曲目补充采样")
        with self.cache.open() as db:
            for index, entry in enumerate(todo, 1):
                track = entry.track
                path, stamp = track.path, self.stamps[track.path]
                while stage := routing.next_pass(self.audio[path], track.duration):
                    kind = f"{analyzer.version}-{stage}-v1"
                    try:
                        record = Cache.get(db, path, kind, stamp)
                        if record:
                            self.refinement_hits += 1
                        else:
                            record = (
                                analyzer.supplement(track)
                                if stage == "extra"
                                else analyzer.full(track)
                            )
                            if signature(path) != stamp:
                                raise ValueError("文件已变化，请重新扫描")
                            Cache.put(db, path, kind, stamp, record)
                            db.commit()
                        # A full pass replaces the probes; including them again
                        # would double-count those moments of the song.
                        windows = (
                            routing.merge_sections(observations[path], record)
                            if stage == "extra"
                            else record
                        )
                        self.audio[path] = routing.route(entry, windows, stage=stage)
                    except (OSError, ValueError, RuntimeError) as exc:
                        # Never lose an otherwise playable track to a failed retry.
                        self.refinement_errors.append({"path": str(path), "error": str(exc)})
                        self.audio[path]["reason"] += "，补充分析失败，保留上一次结果"
                        self.audio[path]["weak"] = True
                        break
                if progress:
                    progress(index, len(todo), "补充分析 " + path.name)

    def export(
        self,
        settings: export.ExportSettings,
        *,
        include_sampler: bool = False,
        side_paths: bool = False,
    ) -> list[Path]:
        if settings.m3u8:
            settings = replace(settings, output_dir=safe_output(self.root, settings.output_dir))
        if settings.xspf:
            directory = safe_output(self.root, settings.xspf_output_dir or settings.output_dir)
            settings = replace(settings, xspf_output_dir=directory)
        groups = self.library.by_preset
        if settings.pending_playlist:
            groups["review"] = self.library.review
        # Secondary views can overlap the main partition, never replace it.
        if include_sampler:
            groups["sampler"] = sorted(
                (
                    e
                    for e in self.library.entries
                    if self.audio.get(e.track.path, {}).get("sampler_rank")
                ),
                key=lambda e: self.audio[e.track.path]["sampler_rank"],
            )
        if side_paths:
            groups["side_paths"] = [
                e for e in self.library.entries if self.audio.get(e.track.path, {}).get("side_path")
            ]
        return export.export_playlists(
            {name: [e.track.path for e in entries] for name, entries in groups.items()}, settings
        )
