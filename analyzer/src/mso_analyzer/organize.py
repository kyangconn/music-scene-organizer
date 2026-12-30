"""Classify a library and reduce the human decisions to a usable list.

Two things make this practical on a real collection:

* **album grouping** - undecided tracks are grouped by album so one answer can
  settle the group. An album majority is offered as a *suggestion* only: albums
  are not reliably uniform (the library owner found both calm and driving tracks
  inside one World of Warships OST), so nothing is decided without a human;
* **a decision sheet** - everything still undecided is grouped by album with a
  track count, so one answer settles a whole album instead of one answer per
  file.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import genres as genre_rules
from . import presets
from .tags import Track


@dataclass
class Entry:
    """Retain the rule result even after a human changes the effective decision."""

    track: Track
    decision: presets.Decision
    canonical_ids: tuple[str, ...] = ()
    raw_genres: tuple[str, ...] = ()
    unknown_values: tuple[str, ...] = ()
    album_suggestion: str | None = None
    override: str | None = None
    automatic: presets.Decision = field(init=False)

    def __post_init__(self) -> None:
        self.automatic = self.decision
        if self.override is None:
            return
        if self.override in presets.PRESETS:
            self.decision = presets.Decision(
                presets.Outcome.PRESET, preset=self.override, confidence=1.0, reason="manual selection"
            )
        elif self.override == "out_of_scope":
            self.decision = presets.Decision(presets.Outcome.OUT_OF_SCOPE, reason="manual exclusion")
        elif self.override == "review":
            self.decision = presets.Decision(presets.Outcome.REVIEW, reason="manual request for review")
        else:
            raise ValueError(f"Unknown scene override for {self.track.path}: {self.override!r}")


def album_key(track: Track) -> tuple[str, str] | None:
    """One identity for album hints and batch review. A missing album is a single."""
    album = track.album.strip()
    if not album:
        return None
    return album.casefold(), track.display_artist.strip().casefold()


@dataclass
class AlbumGroup:
    """Undecided tracks that share an album, plus what was seen in them."""

    album: str
    artist: str
    entries: list[Entry] = field(default_factory=list)
    hints: Counter[str] = field(default_factory=Counter)

    @property
    def suggestion(self) -> str | None:
        """What the album's already-decided tracks hint at, if anything."""
        for entry in self.entries:
            if entry.album_suggestion:
                return entry.album_suggestion
        return None

    @property
    def size(self) -> int:
        return len(self.entries)


@dataclass
class Library:
    entries: list[Entry] = field(default_factory=list)
    unreadable: list[Path] = field(default_factory=list)

    @property
    def by_preset(self) -> dict[str, list[Entry]]:
        grouped: dict[str, list[Entry]] = {preset: [] for preset in presets.PRESETS}
        for entry in self.entries:
            if entry.decision.outcome is presets.Outcome.PRESET and entry.decision.preset:
                grouped[entry.decision.preset].append(entry)
        return grouped

    @property
    def out_of_scope(self) -> list[Entry]:
        return [e for e in self.entries if e.decision.outcome is presets.Outcome.OUT_OF_SCOPE]

    @property
    def review(self) -> list[Entry]:
        return [e for e in self.entries if e.decision.outcome is presets.Outcome.REVIEW]

    def review_albums(self, minimum_size: int = 2) -> list[AlbumGroup]:
        """Group the undecided tracks by album, largest first.

        A small group still qualifies when the album has a suggestion: knowing
        the rest of the album makes even a single track a one-keystroke answer.
        """
        groups: dict[tuple[str, str], AlbumGroup] = {}
        for entry in self.review:
            key = album_key(entry.track)
            if key is None:
                continue
            group = groups.get(key)
            if group is None:
                group = AlbumGroup(album=entry.track.display_album, artist=entry.track.display_artist)
                groups[key] = group
            group.entries.append(entry)
            for value in entry.raw_genres:
                group.hints[value] += 1
        big = [
            group
            for group in groups.values()
            if group.size >= minimum_size or group.suggestion
        ]
        return sorted(big, key=lambda group: (-group.size, group.album.casefold()))

    def review_singles(self) -> list[Entry]:
        """Undecided tracks whose album does not help (single-track groups)."""
        grouped = {id(entry) for group in self.review_albums() for entry in group.entries}
        return [entry for entry in self.review if id(entry) not in grouped]


def classify(
    track: Track, *, auto_threshold: float, review_margin: float, override: str | None = None
) -> Entry:
    """Normalise one track's tags and decide."""
    normalized = genre_rules.normalize(list(track.genres))

    evidence: list[str] = []
    out_of_scope: list[str] = []
    unknown: list[str] = []
    for item in normalized:
        match item.kind:
            case genre_rules.Kind.EVIDENCE:
                evidence.extend(item.ids)
            case genre_rules.Kind.OUT_OF_SCOPE:
                out_of_scope.extend(item.ids)
            case genre_rules.Kind.UNKNOWN:
                unknown.append(item.raw)

    if out_of_scope and not evidence:
        decision = presets.decide([], out_of_scope_ids=out_of_scope)
    else:
        decision = presets.decide(evidence, auto_threshold=auto_threshold, review_margin=review_margin)

    return Entry(
        track=track,
        decision=decision,
        canonical_ids=tuple(dict.fromkeys(evidence + out_of_scope)),
        raw_genres=track.genres,
        unknown_values=tuple(unknown),
        override=override,
    )


def organize(
    tracks: list[Track],
    *,
    auto_threshold: float = 0.65,
    review_margin: float = 0.12,
    suggest_from_album: bool = True,
    overrides: dict[Path, str] | None = None,
) -> Library:
    """Classify every track and annotate the strays with their album's hint."""
    library = Library()
    for track in tracks:
        if not track.readable:
            library.unreadable.append(track.path)
            continue
        library.entries.append(
            classify(
                track,
                auto_threshold=auto_threshold,
                review_margin=review_margin,
                override=overrides.get(track.path) if overrides else None,
            )
        )

    if suggest_from_album:
        _suggest_from_album(library)
    return library


def _suggest_from_album(library: Library) -> None:
    """Annotate undecided tracks with their album's majority preset.

    This is deliberately *not* a decision. Albums are not reliably uniform - a
    game or film soundtrack can hold both calm and driving cues - so the hint is
    carried into the review sheet for a human to accept in one keystroke, and a
    single confident track can never drag a whole compilation with it.
    """
    groups: dict[tuple[str, str], list[Entry]] = defaultdict(list)
    for entry in library.entries:
        key = album_key(entry.track)
        if key is not None:
            groups[key].append(entry)

    for entries in groups.values():
        if len(entries) < 2:
            continue
        votes = Counter(
            entry.decision.preset
            for entry in entries
            if entry.decision.outcome is presets.Outcome.PRESET
        )
        if not votes:
            continue
        preset, count = votes.most_common(1)[0]
        decided = sum(votes.values())
        if count < 2 or count / decided < 0.6:
            continue
        for entry in entries:
            if entry.decision.outcome is presets.Outcome.REVIEW:
                entry.album_suggestion = preset
