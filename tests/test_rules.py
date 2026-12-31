"""Tests for genre normalisation, preset rules, manual decisions and album hints."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer import genres, organize, presets  # noqa: E402
from mso_analyzer.tags import Track  # noqa: E402


class SplitCompoundTest(unittest.TestCase):
    def test_keeps_multiword_names_intact(self) -> None:
        self.assertEqual(genres.split_compound("Drum And Bass"), ["drum and bass"])

    def test_splits_concatenated_values(self) -> None:
        # Real values from the library: no separator at all between names.
        self.assertEqual(
            genres.split_compound("DubstepElectronicHouse"),
            ["dubstep", "electronic", "house"],
        )
        self.assertEqual(
            genres.split_compound("Color BassHeavy BassDubstep"),
            ["color bass", "heavy bass", "dubstep"],
        )
        self.assertEqual(
            genres.split_compound("Drum And BassDrumstepElectronic"),
            ["drum and bass", "drumstep", "electronic"],
        )

    def test_prefers_the_longest_match(self) -> None:
        self.assertEqual(
            genres.split_compound("Japanese Progressive House"), ["japanese progressive house"]
        )

    def test_requires_a_complete_parse_for_concatenated_tags(self) -> None:
        self.assertEqual(genres.split_compound("ElectronicAmbient"), ["electronic", "ambient"])
        self.assertEqual(
            genres.split_compound("NightcoreHardcoreTech Trance"),
            ["nightcore", "hardcore", "tech trance"],
        )
        for name in (
            "style",
            "freestyle",
            "lifestyle",
            "core",
            "metalcore",
            "post-hardcore",
            "warehouse",
            "entrance",
            "hardstyleish",
            "notnightcore",
            "dubstepper",
        ):
            with self.subTest(name=name):
                self.assertIs(genres.normalize([name])[0].kind, genres.Kind.UNKNOWN)
        items = genres.normalize(["Post-Hardcore / Nightcore"])
        self.assertEqual([i.ids for i in items], [(), ("nightcore",)])

    def test_passes_unknown_text_through(self) -> None:
        tokens = genres.split_compound("1–4 Wochen")
        self.assertEqual(tokens, ["1–4 wochen"])


class NormalizeTest(unittest.TestCase):
    def test_every_alias_round_trips_to_a_single_id(self) -> None:
        for name, identifier in genres.ALIASES.items():
            with self.subTest(name=name):
                self.assertEqual([item.ids for item in genres.normalize([name])], [(identifier,)])

    def test_folds_spelling_variants(self) -> None:
        for raw in ("Drum & Bass", "Drum And Bass", "Drum n Bass"):
            result = genres.normalize([raw])
            self.assertEqual(result[0].ids, ("drum_and_bass",), msg=raw)

    def test_keeps_repeated_values_once(self) -> None:
        result = genres.normalize(["Ambient", "ambient"])
        self.assertEqual(result[0].ids, ("ambient",))
        self.assertEqual(len(result), 1)

    def test_classifies_origin_tags_as_context(self) -> None:
        # The id is kept for reporting, but it never votes for a preset.
        result = genres.normalize(["Soundtrack"])
        self.assertIs(result[0].kind, genres.Kind.CONTEXT)
        self.assertEqual(result[0].ids, ("soundtrack",))

    def test_classifies_non_scene_genres_as_out_of_scope(self) -> None:
        result = genres.normalize(["Classical"])
        self.assertIs(result[0].kind, genres.Kind.OUT_OF_SCOPE)

    def test_recognises_noise(self) -> None:
        result = genres.normalize(["Alliteration"])
        self.assertIs(result[0].kind, genres.Kind.NOISE)

    def test_reports_unknown_values(self) -> None:
        result = genres.normalize(["哈基米音乐"])
        self.assertIs(result[0].kind, genres.Kind.UNKNOWN)
        self.assertEqual(result[0].raw, "哈基米音乐")

    def test_mixed_context_and_evidence_use_separate_kinds(self) -> None:
        track = Track(Path("1.mp3"), genres=("Soundtrack/Ambient", "Ambient", "OST/Classical"))
        entry = organize.organize([track]).entries[0]
        self.assertEqual(entry.canonical_ids, ("ambient", "classical"))
        self.assertEqual(entry.decision.preset, "calm_flow")
        self.assertEqual(entry.decision.evidence, ["calm_flow=1.0"])

    def test_trance_subgenres_keep_distinct_ids(self) -> None:
        cases = {
            "Trance": "trance",
            "Tech-Trance": "tech_trance",
            "ProgressiveTrance": "progressive_trance",
            "Vocal_Trance": "vocal_trance",
            "HARD   TRANCE": "hard_trance",
            "Uplifting Trance": "uplifting_trance",
            "Psy-Trance": "psy_trance",
            "Psychedelic Trance": "psy_trance",
            "GOA TRANCE": "goa_trance",
        }
        for name, identifier in cases.items():
            with self.subTest(name=name):
                self.assertEqual(genres.normalize([name])[0].ids, (identifier,))
                scene = "bass_impact" if identifier == "psy_trance" else "cosmic_drift"
                self.assertIn(identifier, presets.STRONG[scene])
                self.assertEqual(presets.decide([identifier]).preset, scene)

    def test_hard_family_and_melodic_dubstep(self) -> None:
        cases = {
            "Hardstyle": "hardstyle",
            "Rawstyle": "hardstyle",
            "Raw Hardstyle": "hardstyle",
            "Nightcore": "nightcore",
            "Hardcore": "hardcore",
            "Happy Hardcore": "happy_hardcore",
            "Hardcore Techno": "hardcore_techno",
            "J‑Core": "j_core",
            "Techcore": "techcore",
            "DubCore": "dubcore",
            "Artcore": "artcore",
            "HaoCore": "haocore",
            "Gabber": "gabber",
            "Deadstep": "deadstep",
            "Death-Step": "deathstep",
            "Melodic Dubstep": "melodic_dubstep",
            "Frenchcore": "frenchcore",
            "Breakcore": "breakcore",
            "Pumpcore": "pumpcore",
            "Speedcore": "speedcore",
        }
        for name, identifier in cases.items():
            with self.subTest(name=name):
                self.assertEqual(genres.normalize([name])[0].ids, (identifier,))
                self.assertIn(identifier, presets.STRONG["bass_impact"])
                self.assertEqual(presets.decide([identifier]).preset, "bass_impact")

    def test_instrumentation_and_origin_cannot_assign_a_scene(self) -> None:
        track = Track(
            Path("1.flac"),
            title="Hardstyle",
            genres=("8 bit", "8-Bit", "Chiptune", "Doujin", "Vocaloid"),
        )
        entry = organize.organize([track]).entries[0]
        self.assertEqual(entry.canonical_ids, ("chiptune",))
        self.assertIs(entry.decision.outcome, presets.Outcome.REVIEW)
        self.assertTrue(
            all(g.kind is genres.Kind.CONTEXT for g in genres.normalize(["Doujin", "Vocaloid"]))
        )


class DecideTest(unittest.TestCase):
    def test_decides_on_anchored_evidence(self) -> None:
        decision = presets.decide(["melodic_dubstep"])
        self.assertIs(decision.outcome, presets.Outcome.PRESET)
        self.assertEqual(decision.preset, "bass_impact")

    def test_family_tags_preserve_defaults_without_a_strong_vote(self) -> None:
        for identifier, scene in (
            ("electronic", "kinetic_pulse"),
            ("house", "cosmic_drift"),
            ("future_bass", "kinetic_pulse"),
            ("dubstep", "bass_impact"),
        ):
            with self.subTest(identifier=identifier):
                self.assertEqual(presets.decide([identifier]).preset, scene)
                self.assertEqual(presets.score([identifier])[scene], presets.GENERIC_WEIGHT)
                self.assertFalse(any(identifier in ids for ids in presets.STRONG.values()))

    def test_abstains_without_evidence(self) -> None:
        decision = presets.decide([])
        self.assertIs(decision.outcome, presets.Outcome.REVIEW)

    def test_abstains_when_two_scenes_compete(self) -> None:
        decision = presets.decide(["trance", "dubstep"])
        self.assertIs(decision.outcome, presets.Outcome.REVIEW)
        self.assertIsNone(decision.preset)
        self.assertEqual(decision.confidence, 0.625)

    def test_abstains_on_out_of_scope_only(self) -> None:
        decision = presets.decide([], out_of_scope_ids=["classical"])
        self.assertIs(decision.outcome, presets.Outcome.OUT_OF_SCOPE)

    def test_repeats_cannot_break_a_tie_even_with_permissive_thresholds(self) -> None:
        decision = presets.decide(
            ["trance", "psy_trance", "trance"], auto_threshold=0.5, review_margin=0
        )
        self.assertIs(decision.outcome, presets.Outcome.REVIEW)
        self.assertEqual(decision.confidence, 0.5)


class AlbumSuggestionTest(unittest.TestCase):
    def _track(self, name: str, album: str, genres_: tuple[str, ...]) -> Track:
        return Track(path=Path(f"/music/{name}"), album=album, artist="Someone", genres=genres_)

    def test_album_majority_is_only_a_suggestion(self) -> None:
        # An album hint must never decide on its own: soundtracks can hold both
        # calm and driving cues.
        tracks = [
            self._track("1.flac", "Stellaris", ("Dubstep",)),
            self._track("2.flac", "Stellaris", ("Dubstep",)),
            self._track("3.flac", "Stellaris", ("Soundtrack",)),
        ]
        library = organize.organize(tracks)
        undecided = [entry for entry in library.entries if entry.track.path.name == "3.flac"]
        self.assertEqual(len(undecided), 1)
        self.assertIs(undecided[0].decision.outcome, presets.Outcome.REVIEW)
        self.assertEqual(undecided[0].album_suggestion, "bass_impact")

    def test_suggestion_reaches_the_album_group(self) -> None:
        tracks = [
            self._track("1.flac", "Stellaris", ("Dubstep",)),
            self._track("2.flac", "Stellaris", ("Dubstep",)),
            self._track("3.flac", "Stellaris", ("Soundtrack",)),
        ]
        groups = organize.organize(tracks).review_albums()
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].suggestion, "bass_impact")

    def test_a_single_confident_track_makes_no_suggestion(self) -> None:
        tracks = [
            self._track("1.flac", "Mixed", ("Dubstep",)),
            self._track("2.flac", "Mixed", ("Soundtrack",)),
        ]
        library = organize.organize(tracks)
        self.assertFalse(any(entry.album_suggestion for entry in library.entries))

    def test_single_track_albums_are_untouched(self) -> None:
        library = organize.organize([self._track("1.flac", "Solo", ("Soundtrack",))])
        self.assertEqual(len(library.review), 1)

    def test_missing_albums_are_singles(self) -> None:
        tracks = [self._track(str(i), "", ()) for i in range(3)]
        library = organize.organize(tracks)
        self.assertEqual(library.review_albums(), [])
        self.assertEqual(library.review_singles(), library.entries)

    def test_no_votes_from_unrelated_artists_with_same_album_name(self) -> None:
        tracks = [
            self._track("1", "Greatest Hits", ("Ambient",)),
            self._track("2", "Greatest Hits", ("Ambient",)),
            Track(Path("3"), album="Greatest Hits", artist="Other"),
            Track(Path("4"), album="greatest hits", album_artist="Someone", artist="Other"),
        ]
        library = organize.organize(tracks)
        self.assertIsNone(library.entries[2].album_suggestion)
        self.assertEqual(library.entries[3].album_suggestion, "calm_flow")
        self.assertEqual(library.review_singles(), [library.entries[2]])

    def test_apply_manual_choices_before_hint_preserving_automatic_decisions(self) -> None:
        tracks = [self._track(str(i), "OST", ("Ambient",)) for i in range(4)]
        overrides = {
            tracks[0].path: "out_of_scope",
            tracks[1].path: "review",
            tracks[2].path: "cosmic_drift",
            tracks[3].path: "cosmic_drift",
        }
        library = organize.organize(tracks, overrides=overrides)
        for entry in library.entries:
            self.assertEqual(entry.automatic.preset, "calm_flow")
            self.assertEqual(entry.override, overrides[entry.track.path])
        self.assertEqual(library.out_of_scope, [library.entries[0]])
        self.assertEqual(library.review, [library.entries[1]])
        self.assertEqual(library.review[0].album_suggestion, "cosmic_drift")
        self.assertEqual(library.by_preset["cosmic_drift"], library.entries[2:])
        self.assertEqual(len(organize.organize(tracks).by_preset["calm_flow"]), 4)

    def test_unknown_override_is_an_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "not_a_preset"):
            organize.organize([Track(Path("1"))], overrides={Path("1"): "not_a_preset"})


if __name__ == "__main__":
    unittest.main()
