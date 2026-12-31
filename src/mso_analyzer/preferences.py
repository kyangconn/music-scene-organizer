"""Scene preferences on top of measured sound. No artist or path lookup."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .organize import Entry
from .presets import PRESETS, STRONG

CALM, PULSE, SPACE, IMPACT = PRESETS
TRANCE = {"trance", "vocal_trance", "progressive_trance", "tech_trance", "hard_trance"}
TRANCE_STYLES = {"Trance", "Tech Trance", "Progressive Trance", "Hard Trance"}
CORE_STYLES = {
    "Hardstyle",
    "Hardcore",
    "Happy Hardcore",
    "Speedcore",
    "Gabber",
    "Breakcore",
    "Jumpstyle",
}
IMPACT_TAGS = STRONG[IMPACT] - {"psy_trance", "heavy_bass", "heaven_trap"}

# Explicit genre names in an edition title are useful even on untagged files.
# Boundaries matter: 'Entrance', 'freestyle' and arbitrary '*core' text do not vote.
_HARD = re.compile(
    r"(?<!post-)\b(?:hardstyle|rawstyle|night[ -]?core|dea(?:d|th)[ -]?step|melodic[ -]dubstep|"
    r"(?:hard|french|speed|break|tech|dub|art|hao|pump|j)[ -]?core|gabber)\b"
)
_TRANCE = re.compile(r"\btrance\b")
_PSY = re.compile(r"\bpsy[ -]?trance\b")
_CHIP = re.compile(r"\b(?:8[ -]?bit|chiptune)\b")


@dataclass(frozen=True)
class Preference:
    kind: str = "sound"
    scene: str | None = None
    weight: float = 0.0
    reason: str = ""


def _text(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().replace("_", " ")


def _peak(values, *keys):
    return max(values.get(key, 0.0) for key in keys)


def decide(entry: Entry, styles: dict, moods: dict, metrics: dict) -> Preference:
    """Return a single bounded preference, not a stack of correlated bonuses."""
    ids = set(entry.canonical_ids)
    album, title = _text(entry.track.album), _text(entry.track.title)
    lead = next(iter(styles), "").removeprefix("Electronic---")
    trance = max(styles.get("Electronic---" + key, 0.0) for key in TRANCE_STYLES)
    regular = lead in TRANCE_STYLES and trance >= 0.22
    album_trance = bool(_TRANCE.search(album))
    impact = sorted(ids & IMPACT_TAGS)
    edition = _HARD.search(title)

    if "psy_trance" in ids or _PSY.search(title):
        return Preference("psy", IMPACT, 0.48, "Psy Trance 的震撼倾向")
    if "uplifting_trance" in ids or re.search(r"\buplifting[ -]trance\b", title):
        upbeat = _peak(moods, "party", "upbeat", "sport", "energetic")
        drift = _peak(moods, "space", "dream", "deep", "melodic")
        if upbeat >= 0.12 and upbeat > 1.5 * drift and metrics["drive"] >= 0.72:
            return Preference("uplifting", PULSE, 0.4, "Uplifting Trance，推进感突出")
        return Preference("uplifting", SPACE, 0.4, "Uplifting Trance，旋律和空间感优先")

    # A specific version cue wins over an album's general identity. Resolve
    # conflicting hard / trance tags using the model rather than tag order.
    if edition or (impact and not (ids & TRANCE and regular)):
        clue = edition.group() if edition else impact[0].replace("_", " ")
        return Preference("impact_tag", IMPACT, 0.50, f"震撼风格线索 {clue}")
    if ids & TRANCE or _TRANCE.search(title):
        return Preference("trance", SPACE, 0.48, "明确的 Trance 风格，优先漫游")
    if "future_bass" in ids or re.search(r"\bfuture[ -]bass\b", title):
        # Neither a loud drop nor the word 'bass' prescribes a listening scene.
        drift = _peak(
            moods, "dream", "space", "deep", "soundscape", "emotional", "melancholic", "epic"
        )
        beat = _peak(moods, "energetic", "groovy", "party", "sport", "upbeat")
        if drift >= 0.065 and drift > beat:
            return Preference("future_bass", SPACE, 0.36, "Future Bass，氛围和情绪更突出")
        return Preference("future_bass", PULSE, 0.26, "Future Bass，侧重动感与旋律")
    if album_trance and (trance >= 0.12 or "progressive_house" in ids):
        return Preference("album", SPACE, 0.32, "专辑中的 Trance 提示与单曲线索一致")
    if regular:
        return Preference("trance_model", SPACE, 0.22, "模型主要识别到 Trance 系风格")
    if lead == "Psy-Trance" and styles["Electronic---Psy-Trance"] >= 0.3:
        return Preference("psy_model", IMPACT, 0.24, "模型识别到突出的 Psy-Trance")
    hard_album = _HARD.search(album)
    if hard_album and lead in CORE_STYLES | {"Dubstep"}:
        return Preference("album", IMPACT, 0.24, "专辑中的重型风格与声音相符")
    if lead in CORE_STYLES and styles["Electronic---" + lead] >= 0.25:
        return Preference("core_model", IMPACT, 0.21, f"模型主要识别到 {lead}")

    anchors = [(scene, sorted(ids & STRONG[scene])) for scene in PRESETS if ids & STRONG[scene]]
    if len(anchors) == 1:
        scene, clues = anchors[0]
        return Preference("genre", scene, 0.12, "细分标签 " + " / ".join(clues))
    # The model does not provide a Future Bass class. Let clear atmosphere
    # break a close race for a track even if its file contains no genre.
    drift = _peak(moods, "dream", "space", "soundscape", "deep", "emotional", "melancholic")
    beat = _peak(moods, "energetic", "party", "groovy", "sport")
    if (
        drift >= 0.09
        and drift > 1.25 * beat
        and lead
        in {
            "Chillwave",
            "Deep House",
            "Progressive House",
            "Synthwave",
            "Trance",
            "Tech Trance",
            "Vaporwave",
            "Dubstep",
            "Tropical House",
        }
    ):
        return Preference("atmosphere", SPACE, 0.13, "音色与情绪共同偏向漫游")
    if (
        "instrumental" in {_text(g) for g in entry.raw_genres}
        and metrics["motion"] < 0.45
        and _peak(moods, "calm", "soft", "relaxing", "meditative") > beat
    ):
        return Preference("instrumental", CALM, 0.12, "纯音乐标签，音色变化平缓")
    return Preference()


def side_reason(entry: Entry, styles: dict, weak: bool) -> str:
    """Additional browsing collection; never remove a song from the four scenes."""
    if (
        "chiptune" in entry.canonical_ids
        or _CHIP.search(_text(entry.track.title))
        or (
            next(iter(styles), "") == "Electronic---Chiptune"
            and styles["Electronic---Chiptune"] >= 0.25
        )
    ):
        return "8-bit / Chiptune"
    if weak and any(
        re.search(r"\b(?:doujin|touhou|vocaloid)\b|同人|東方|术曲|ボカロ", _text(g))
        for g in entry.raw_genres
    ):
        return "同人或术曲标签，场景边界不明显"
    return ""
