"""The four scene presets and the evidence rules that assign them.

The identifiers are stable and shared with the Music Online instance; display
names are a UI concern. Rules are deliberately explainable: every decision
carries the genres and weights that produced it, and anything without enough
evidence abstains instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from math import isclose

PRESETS: tuple[str, ...] = ("calm_flow", "kinetic_pulse", "cosmic_drift", "bass_impact")

#: Anchored genres: naming one of these is direct evidence for that preset.
STRONG: dict[str, frozenset[str]] = {
    "calm_flow": frozenset({"ambient", "downtempo", "chillstep", "chillout", "new_age"}),
    "kinetic_pulse": frozenset(
        {
            "complextro",
            "drum_and_bass",
            "drumstep",
            "electro_house",
            "glitch_hop",
            "breakbeat",
            "breaks",
            "big_beat",
            "midtempo",
            "color_bass",
            "bass_music",
            "melodic_bass",
            "neurofunk",
        }
    ),
    "cosmic_drift": frozenset(
        {
            "trance",
            "tech_trance",
            "progressive_trance",
            "vocal_trance",
            "hard_trance",
            "uplifting_trance",
            "goa_trance",
            "progressive_house",
            "synthwave",
            "darksynth",
            "cyberpunk",
        }
    ),
    "bass_impact": frozenset(
        {
            "psy_trance",
            "melodic_dubstep",
            "deadstep",
            "deathstep",
            "heavy_bass",
            "hardstyle",
            "nightcore",
            "hardcore",
            "happy_hardcore",
            "hardcore_techno",
            "j_core",
            "techcore",
            "dubcore",
            "artcore",
            "haocore",
            "gabber",
            "frenchcore",
            "pumpcore",
            "speedcore",
            "breakcore",
            "heaven_trap",
        }
    ),
}

#: Preserve the tag-only defaults for broad families. They do not qualify
#: for the strong-tag bonus when routing by sound.
GENERIC: dict[str, frozenset[str]] = {
    "kinetic_pulse": frozenset(
        {
            "electronic",
            "dance",
            "electropop",
            "synthpop",
            "techno",
            "electro",
            "future_bass",
        }
    ),
    "cosmic_drift": frozenset({"house"}),
    "bass_impact": frozenset({"dubstep"}),
}

STRONG_WEIGHT = 1.0
GENERIC_WEIGHT = 0.6

#: Minimum absolute evidence before anything may be decided automatically.
MIN_WEIGHT = 0.6


class Outcome(Enum):
    """What the rules concluded about one track."""

    PRESET = "preset"
    OUT_OF_SCOPE = "out_of_scope"  # a real genre, just not one of the four scenes
    REVIEW = "review"  # not enough evidence: needs a human or audio evidence


@dataclass
class Decision:
    """One track's classification, with the evidence that produced it."""

    outcome: Outcome
    preset: str | None = None
    confidence: float = 0.0
    evidence: list[str] = field(default_factory=list)
    reason: str = ""

    @property
    def decided(self) -> bool:
        return self.outcome is not Outcome.REVIEW


def score(genres: list[str]) -> dict[str, float]:
    """Sum the direct evidence for each preset."""
    scores = {preset: 0.0 for preset in PRESETS}
    for genre in dict.fromkeys(genres):
        for preset, anchors in STRONG.items():
            if genre in anchors:
                scores[preset] += STRONG_WEIGHT
        for preset, anchors in GENERIC.items():
            if genre in anchors:
                scores[preset] += GENERIC_WEIGHT
    return scores


def decide(
    canonical_ids: list[str],
    *,
    auto_threshold: float = 0.65,
    review_margin: float = 0.12,
    out_of_scope_ids: list[str] | None = None,
) -> Decision:
    """Turn canonical genre ids into a decision.

    ``auto_threshold`` is the minimum share of the total evidence the winner
    needs, and ``review_margin`` the minimum distance to the runner-up, so two
    competing scenes end in review rather than a coin flip.
    """
    if out_of_scope_ids:
        return Decision(
            outcome=Outcome.OUT_OF_SCOPE,
            evidence=sorted(out_of_scope_ids),
            reason="genre outside the four listening scenes: "
            + ", ".join(sorted(out_of_scope_ids)),
        )

    scores = score(canonical_ids)
    total = sum(scores.values())
    if total <= 0:
        return Decision(outcome=Outcome.REVIEW, reason="no preset evidence in the tags")

    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    best, best_score = ranked[0]
    runner_up, runner_up_score = ranked[1]
    share = best_score / total
    margin = (best_score - runner_up_score) / total

    evidence = [f"{preset}={value:.1f}" for preset, value in ranked if value > 0]

    if best_score < MIN_WEIGHT:
        return Decision(
            outcome=Outcome.REVIEW,
            confidence=share,
            evidence=evidence,
            reason=f"only weak evidence for {best}",
        )
    if isclose(best_score, runner_up_score):
        return Decision(
            outcome=Outcome.REVIEW,
            confidence=share,
            evidence=evidence,
            reason=f"{best} and {runner_up} have equal evidence",
        )
    if share < auto_threshold:
        return Decision(
            outcome=Outcome.REVIEW,
            confidence=share,
            evidence=evidence,
            reason=f"{best} leads with only {share:.0%} of the evidence",
        )
    if margin < review_margin:
        return Decision(
            outcome=Outcome.REVIEW,
            confidence=share,
            evidence=evidence,
            reason=f"{best} and {runner_up} are within {review_margin:.0%}",
        )

    return Decision(
        outcome=Outcome.PRESET,
        preset=best,
        confidence=share,
        evidence=evidence,
        reason=f"{best} from " + ", ".join(canonical_ids),
    )
