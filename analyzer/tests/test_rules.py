"""Tests for genre normalisation, preset rules, and album inheritance."""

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
        self.assertEqual(genres.split_compound("Japanese Progressive House"), ["japanese progressive house"])

    def test_passes_unknown_text_through(self) -> None:
        tokens = genres.split_compound("1–4 Wochen")
        self.assertEqual(tokens, ["1–4 wochen"])


class NormalizeTest(unittest.TestCase):
    def test_folds_spelling_variants(self) -> None:
        for raw in ("Drum & Bass", "Drum And Bass", "Drum And Bass"):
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


class DecideTest(unittest.TestCase):
    def test_decides_on_anchored_evidence(self) -> None:
        decision = presets.decide(["dubstep"])
        self.assertIs(decision.outcome, presets.Outcome.PRESET)
        self.assertEqual(decision.preset, "bass_impact")

    def test_generic_electronic_counts_as_kinetic(self) -> None:
        decision = presets.decide(["electronic"])
        self.assertIs(decision.outcome, presets.Outcome.PRESET)
        self.assertEqual(decision.preset, "kinetic_pulse")

    def test_abstains_without_evidence(self) -> None:
        decision = presets.decide([])
        self.assertIs(decision.outcome, presets.Outcome.REVIEW)

    def test_abstains_when_two_scenes_compete(self) -> None:
        decision = presets.decide(["trance", "dubstep"])
        self.assertIs(decision.outcome, presets.Outcome.REVIEW)
        self.assertIsNone(decision.preset)
        self.assertEqual(decision.confidence, 0.5)

    def test_abstains_on_out_of_scope_only(self) -> None:
        decision = presets.decide([], out_of_scope_ids=["classical"])
        self.assertIs(decision.outcome, presets.Outcome.OUT_OF_SCOPE)


class AlbumInheritanceTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
