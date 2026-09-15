"""Genre vocabulary: normalise the free-form values real libraries contain.

Real tags are dirty. This library alone produced values such as
``DubstepElectronicHouse`` (concatenated without a separator), ``Drum And Bass``
next to ``Drum & Bass``, ``Touhou`` (an origin, not a genre), and ``1-4 Wochen``
(a release cycle). Normalisation is therefore three explicit steps:

1. split a value into tokens (greedy longest match against the known vocabulary,
   so multi-word names like ``Drum And Bass`` survive intact),
2. map each token onto a canonical identifier,
3. classify the canonical identifier as preset evidence, context, out of scope,
   or noise.

Nothing here guesses: what cannot be mapped stays unknown and is reported.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

# --- canonical identifiers -------------------------------------------------

#: Canonical genre ids. Stable: presets and reports refer to these, never to the
#: raw tag text.
ALIASES: dict[str, str] = {
    # ambient / calm family
    "ambient": "ambient",
    "dark ambient": "ambient",
    "ambient techno": "ambient",
    "downtempo": "downtempo",
    "chillstep": "chillstep",
    "chillout": "chillout",
    "chill out": "chillout",
    "new age": "new_age",
    "trip hop": "downtempo",
    "trip-hop": "downtempo",
    # trance family
    "trance": "trance",
    "progressive trance": "trance",
    "uplifting trance": "trance",
    "psy trance": "trance",
    "psytrance": "trance",
    "vocal trance": "trance",
    # house family
    "house": "house",
    "deep house": "house",
    "chill house": "house",
    "progressive house": "progressive_house",
    "japanese progressive house": "progressive_house",
    # synth family
    "synthwave": "synthwave",
    "retrowave": "synthwave",
    "vaporwave": "synthwave",
    "darksynth": "darksynth",
    "dark synth": "darksynth",
    "cyberpunk": "cyberpunk",
    # electronic dance family
    "electronic": "electronic",
    "electronica": "electronic",
    "edm": "electronic",
    "dance": "dance",
    "club": "dance",
    "eurodance": "dance",
    "dance-pop": "dance",
    "dance pop": "dance",
    "electropop": "electropop",
    "synth-pop": "synthpop",
    "synthpop": "synthpop",
    "electro": "electro",
    "electro house": "electro_house",
    "complextro": "complextro",
    "techno": "techno",
    "hardcore techno": "hardcore_techno",
    "techcore": "techcore",
    # bass family
    "dubstep": "dubstep",
    "dubstep_light": "dubstep",
    "dubstep light": "dubstep",
    "brostep": "dubstep",
    "riddim": "dubstep",
    "heavy bass": "heavy_bass",
    "melodic bass": "melodic_bass",
    "color bass": "color_bass",
    "colour bass": "color_bass",
    "bass music": "bass_music",
    "melodic dubstep": "melodic_dubstep",
    "heaven trap": "heaven_trap",
    "future bass": "future_bass",
    "kawaii future bass": "future_bass",
    "kawaii edm": "future_bass",
    "midtempo": "midtempo",
    "midtempo complextro": "midtempo",
    # drum & bass family
    "drum & bass": "drum_and_bass",
    "drum and bass": "drum_and_bass",
    "drum&bass": "drum_and_bass",
    "dnb": "drum_and_bass",
    "d&b": "drum_and_bass",
    "dancefloor drum and bass": "drum_and_bass",
    "drumstep": "drumstep",
    "neurofunk": "drum_and_bass",
    "j-core": "j_core",
    "jcore": "j_core",
    "breakcore": "breakcore",
    "breakbeat": "breakbeat",
    "breaks": "breaks",
    "big beat": "big_beat",
    "glitch hop": "glitch_hop",
    # hard family
    "hardstyle": "hardstyle",
    "rawstyle": "hardstyle",
    "happy hardcore": "happy_hardcore",
    "hardcore": "happy_hardcore",
    "frenchcore": "frenchcore",
    "pumpcore": "pumpcore",
    "speedcore": "speedcore",
    "8-bit": "chiptune",
    "8bit": "chiptune",
    "chiptune": "chiptune",
    # outside the four scenes
    "classical": "classical",
    "orchestral": "classical",
    "blues": "blues",
    "folk": "folk",
    "metal": "metal",
    "rock": "rock",
    "pop rock": "rock",
    "alternative rock": "rock",
    "anime rock": "rock",
    "dream pop": "pop",
    "pop": "pop",
    "j-pop": "pop",
    "jpop": "pop",
    "french shoegaze": "shoegaze",
    "experimental": "experimental",
    "oriental": "oriental",
    "shamisen": "oriental",
    "medieval": "medieval",
    "fusion": "fusion",
    "instrumental": "instrumental",
    # origin / context, deliberately not genre evidence
    "soundtrack": "soundtrack",
    "ost": "soundtrack",
    "game": "game",
    "rhythm game": "game",
    "speedrun": "game",
    "touhou": "touhou",
    "doujin": "doujin",
    "vocaloid": "vocaloid",
    "virtual youtuber": "vocaloid",
    "anime": "anime",
    "angel beats": "anime",
    "clannad": "anime",
}

#: Values that carry no usable information. They are recognised so the report
#: can say "noise" rather than "unknown", but they never influence a decision.
NOISE: frozenset[str] = frozenset(
    {
        "other",
        "1–4 wochen",
        "1-4 wochen",
        "alliteration",
        "exuberant",
        "animal on cover",
        "cat on cover",
        "152",
    }
)

#: Canonical ids that describe where a track came from rather than how it sounds.
CONTEXT_IDS: frozenset[str] = frozenset(
    {
        "soundtrack",
        "game",
        "touhou",
        "doujin",
        "vocaloid",
        "anime",
        "instrumental",
    }
)

#: Canonical ids that are real genres but sit outside the four listening scenes.
OUT_OF_SCOPE_IDS: frozenset[str] = frozenset(
    {
        "classical",
        "blues",
        "folk",
        "metal",
        "rock",
        "pop",
        "shoegaze",
        "experimental",
        "oriental",
        "medieval",
        "fusion",
    }
)

# Longest first, so "japanese progressive house" wins over "house".
_VOCABULARY: tuple[str, ...] = tuple(sorted(ALIASES, key=len, reverse=True))


class Kind(Enum):
    """What a normalised value means for classification."""

    EVIDENCE = "evidence"  # a genre that votes for a preset
    CONTEXT = "context"  # real tag, but about origin rather than sound
    OUT_OF_SCOPE = "out_of_scope"  # a real genre outside the four scenes
    NOISE = "noise"  # no usable information
    UNKNOWN = "unknown"  # not recognised; needs a human or audio evidence


@dataclass(frozen=True)
class Normalized:
    """One raw value after interpretation."""

    raw: str
    kind: Kind
    ids: tuple[str, ...]


def canonical(token: str) -> str | None:
    """Map one already-split token onto a canonical id."""
    return ALIASES.get(token.strip().lower())


def split_compound(value: str) -> list[str]:
    """Split a value into vocabulary tokens.

    Separators are not assumed: several files here store ``DubstepElectronicHouse``
    or ``Color BassHeavy BassDubstep``. The scan prefers the longest known token
    at each position, which keeps multi-word names such as ``Drum And Bass``
    intact, and passes through anything it cannot match so the caller can report
    it as unknown rather than dropping it silently.
    """
    text = value.strip().lower()
    if not text:
        return []

    tokens: list[str] = []
    index = 0
    while index < len(text):
        if text[index] in " \t_-/;\\|,+&":
            index += 1
            continue

        match = next((token for token in _VOCABULARY if text.startswith(token, index)), None)
        if match is not None:
            tokens.append(match)
            index += len(match)
            continue

        # Consume the unknown run up to the next position where a known token
        # starts, so trailing garbage does not swallow the rest of the value.
        end = index + 1
        while end < len(text) and not any(text.startswith(token, end) for token in _VOCABULARY):
            end += 1
        leftover = text[index:end].strip(" \t_-/;\\|,+&")
        if leftover:
            tokens.append(leftover)
        index = end

    return tokens


def normalize(values: list[str]) -> list[Normalized]:
    """Interpret every raw genre value of one file, in order, without duplicates.

    Repeated values and values reached through different spellings collapse onto
    the same canonical id; the first raw spelling seen is kept for the report.
    """
    results: list[Normalized] = []
    seen: dict[str, int] = {}

    for value in values:
        raw = value.strip()
        if not raw:
            continue
        if raw.lower() in NOISE:
            results.append(Normalized(raw=raw, kind=Kind.NOISE, ids=()))
            continue

        ids: list[str] = []
        for token in split_compound(raw):
            identifier = canonical(token)
            if identifier is not None and identifier not in ids:
                ids.append(identifier)

        if not ids:
            results.append(Normalized(raw=raw, kind=Kind.UNKNOWN, ids=()))
            continue

        kind = _kind_of(ids)
        kept: list[str] = []
        for identifier in ids:
            if identifier in seen:
                continue
            seen[identifier] = len(results)
            kept.append(identifier)
        if kept:
            results.append(Normalized(raw=raw, kind=kind, ids=tuple(kept)))

    return results


def _kind_of(ids: list[str]) -> Kind:
    if any(identifier in CONTEXT_IDS for identifier in ids):
        return Kind.CONTEXT
    if all(identifier in OUT_OF_SCOPE_IDS for identifier in ids):
        return Kind.OUT_OF_SCOPE
    return Kind.EVIDENCE
