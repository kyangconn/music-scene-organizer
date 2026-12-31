"""Genre vocabulary: normalise the free-form values real libraries contain.

Real tags are dirty. This library alone produced values such as
``DubstepElectronicHouse`` (concatenated without a separator), ``Drum And Bass``
next to ``Drum & Bass``, ``Touhou`` (an origin, not a genre), and ``1-4 Wochen``
(a release cycle). Normalisation is therefore three explicit steps:

1. split a value into tokens (longest complete match against the known vocabulary,
   so multi-word names like ``Drum And Bass`` survive intact),
2. map each token onto a canonical identifier,
3. classify the canonical identifier as preset evidence, context, out of scope,
   or noise.

Nothing here guesses: what cannot be mapped stays unknown and is reported.
"""

from __future__ import annotations

import re
import unicodedata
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
    "tech trance": "tech_trance",
    "progressive trance": "progressive_trance",
    "vocal trance": "vocal_trance",
    "hard trance": "hard_trance",
    "uplifting trance": "uplifting_trance",
    "psy trance": "psy_trance",
    "psychedelic trance": "psy_trance",
    "goa trance": "goa_trance",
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
    # bass family
    "dubstep": "dubstep",
    "dub step": "dubstep",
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
    "dead step": "deadstep",
    "death step": "deathstep",
    "heaven trap": "heaven_trap",
    "future bass": "future_bass",
    "kawaii future bass": "future_bass",
    "kawaii edm": "future_bass",
    "midtempo": "midtempo",
    "midtempo complextro": "midtempo",
    # drum & bass family
    "drum & bass": "drum_and_bass",
    "drum and bass": "drum_and_bass",
    "drum n bass": "drum_and_bass",
    "drum&bass": "drum_and_bass",
    "dnb": "drum_and_bass",
    "d&b": "drum_and_bass",
    "dancefloor drum and bass": "drum_and_bass",
    "drumstep": "drumstep",
    "neurofunk": "drum_and_bass",
    "breakbeat": "breakbeat",
    "breaks": "breaks",
    "big beat": "big_beat",
    "glitch hop": "glitch_hop",
    # hard family
    "hard style": "hardstyle",
    "raw style": "hardstyle",
    "raw hardstyle": "hardstyle",
    "euphoric hardstyle": "hardstyle",
    "night core": "nightcore",
    "hard core": "hardcore",
    "hardcore techno": "hardcore_techno",
    "happy hardcore": "happy_hardcore",
    "j core": "j_core",
    "tech core": "techcore",
    "dub core": "dubcore",
    "art core": "artcore",
    "hao core": "haocore",
    "gabber": "gabber",
    "gabba": "gabber",
    "french core": "frenchcore",
    "pump core": "pumpcore",
    "speed core": "speedcore",
    "break core": "breakcore",
    # Instrumentation can span all four scenes. Retain the id for analysis.
    "8 bit": "chiptune",
    "chip tune": "chiptune",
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

# Only generate variants of known whole names, such as "psy-trance",
# "psy_trance" and "psytrance". A "style" or "core" suffix alone never votes.
for _name, _identifier in tuple(ALIASES.items()):
    if " " in _name and _name.replace(" ", "").isalnum():
        for _joiner in ("-", "_", ""):
            ALIASES.setdefault(_name.replace(" ", _joiner), _identifier)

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
_VOCABULARY: dict[str, list[str]] = {}
for _token in sorted(ALIASES, key=len, reverse=True):
    _VOCABULARY.setdefault(_token[0], []).append(_token)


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


def _spelling(value: str) -> str:
    text = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    return re.sub(r"(?<=[a-z0-9])\s*[-‐‑‒–—]\s*(?=[a-z])", "-", text)


def canonical(token: str) -> str | None:
    """Map one already-split token onto a canonical id."""
    return ALIASES.get(_spelling(token))


def split_compound(value: str) -> list[str]:
    """Split a value into vocabulary tokens.

    Separators are not assumed: several files here store ``DubstepElectronicHouse``
    or ``Color BassHeavy BassDubstep``. The scan prefers the longest known token
    at each position, which keeps multi-word names such as ``Drum And Bass``
    intact, and passes through anything it cannot match so the caller can report
    it as unknown rather than dropping it silently.
    """
    tokens: list[str] = []
    for field in re.split(r"[/;\\|,+、]+", _spelling(value)):
        text = field.strip()
        if text:
            tokens.extend(_split_field(text))
    return tokens


def _split_field(text: str) -> list[str]:
    """Split a packed tag only if every part is recognized.

    Work backwards so a longer prefix such as "electronica" cannot consume
    the start of "Ambient" in "ElectronicAmbient". Requiring a complete parse
    also keeps "post-hardcore" and "warehouse" out of the electronic presets.
    """
    if text in ALIASES:
        return [text]
    matches: dict[int, tuple[str, int]] = {}
    for start in reversed(range(len(text))):
        for token in _VOCABULARY.get(text[start], ()):
            if not text.startswith(token, start):
                continue
            end = start + len(token)
            while end < len(text) and text[end] in " &-_":
                end += 1
            if end == len(text) or end in matches:
                matches[start] = (token, end)
                break
    if 0 not in matches:
        return [text]

    result = []
    index = 0
    while index < len(text):
        token, index = matches[index]
        result.append(token)
    return result


def normalize(values: list[str]) -> list[Normalized]:
    """Interpret every raw genre value of one file, in order, without duplicates.

    Repeated values and values reached through different spellings collapse onto
    the same canonical id; the first raw spelling seen is kept for the report.
    """
    results: list[Normalized] = []
    seen: set[str] = set()

    for value in values:
        raw = value.strip()
        if not raw:
            continue
        if raw.lower() in NOISE:
            results.append(Normalized(raw=raw, kind=Kind.NOISE, ids=()))
            continue

        # A single value can mix origin and genre (e.g. "OST/Dubstep").
        # Keep each kind separate so context cannot mask a valid scene vote.
        grouped: dict[Kind, list[str]] = {}
        for token in split_compound(raw):
            identifier = canonical(token)
            if identifier is None:
                grouped.setdefault(Kind.UNKNOWN, [])
            elif identifier in seen:
                continue
            else:
                seen.add(identifier)
                grouped.setdefault(_kind_of(identifier), []).append(identifier)
        for kind, ids in grouped.items():
            results.append(Normalized(raw=raw, kind=kind, ids=tuple(ids)))

    return results


def _kind_of(identifier: str) -> Kind:
    if identifier in CONTEXT_IDS:
        return Kind.CONTEXT
    if identifier in OUT_OF_SCOPE_IDS:
        return Kind.OUT_OF_SCOPE
    return Kind.EVIDENCE
