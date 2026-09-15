"""Classify a library and reduce the human decisions to a usable list.

Two things make this practical on a real collection:

* **album grouping** - an OST album is usually uniform in style even when its
  tags are not, so undecided tracks inherit the album's majority preset;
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
    """One track with its classification."""

    track: Track
    decision: presets.Decision
    canonical_ids: tuple[str, ...] = ()
    raw_genres: tuple[str, ...] = ()
    unknown_values: tuple[str, ...] = ()
    inherited_from_album: bool = False


@dataclass
class AlbumGroup:
    """Undecided tracks that share an album, plus what was seen in them."""

    album: str
    artist: str
    entries: list[Entry] = field(default_factory=list)
    hints: Counter[str] = field(default_factory=Counter)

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
        """Group the undecided tracks by album, largest first."""
        groups: dict[tuple[str, str], AlbumGroup] = {}
        for entry in self.review:
            key = (entry.track.display_album.casefold(), entry.track.display_artist.casefold())
            group = groups.get(key)
            if group is None:
                group = AlbumGroup(album=entry.track.display_album, artist=entry.track.display_artist)
                groups[key] = group
            group.entries.append(entry)
            for value in entry.raw_genres:
                group.hints[value] += 1
        big = [group for group in groups.values() if group.size >= minimum_size]
        return sorted(big, key=lambda group: (-group.size, group.album.casefold()))

    def review_singles(self) -> list[Entry]:
        """Undecided tracks whose album does not help (single-track groups)."""
        grouped = {id(entry) for group in self.review_albums() for entry in group.entries}
        return [entry for entry in self.review if id(entry) not in grouped]


def classify(track: Track, *, auto_threshold: float, review_margin: float) -> Entry:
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
    )


def organize(
    tracks: list[Track],
    *,
    auto_threshold: float = 0.65,
    review_margin: float = 0.12,
    inherit_from_album: bool = True,
) -> Library:
    """Classify every track and, optionally, let albums settle their own strays."""
    library = Library()
    for track in tracks:
        if not track.readable:
            library.unreadable.append(track.path)
            continue
        library.entries.append(
            classify(track, auto_threshold=auto_threshold, review_margin=review_margin)
        )

    if inherit_from_album:
        _apply_album_majority(library)
    return library


def _apply_album_majority(library: Library) -> None:
    """Give undecided tracks the album's majority preset.

    Only used when an album has an actual majority among its decided tracks, so
    a single confident track cannot drag a whole compilation with it.
    """
    groups: dict[str, list[Entry]] = defaultdict(list)
    for entry in library.entries:
        if entry.track.album:
            groups[entry.track.album.casefold()].append(entry)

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
            if entry.decision.outcome is not presets.Outcome.REVIEW:
                continue
            entry.decision = presets.Decision(
                outcome=presets.Outcome.PRESET,
                preset=preset,
                confidence=count / decided,
                evidence=[f"album majority: {count}/{decided}"],
                reason=f"inherited from album {entry.track.display_album!r}",
            )
            entry.inherited_from_album = True
