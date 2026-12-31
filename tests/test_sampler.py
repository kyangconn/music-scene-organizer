"""The sampler only reads classification results and track metadata."""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer import organize, presets, sampler
from mso_analyzer.tags import Track


class SamplerTest(unittest.TestCase):
    def setUp(self):
        self.entries = []
        self.audio = {}

    def add(self, name, scene=0, *, album="", artist="", duration=240, **values):
        path = Path(f"{name}.flac")
        track = Track(path, artist=artist, album=album, duration=duration)
        self.entries.extend(organize.organize([track]).entries)
        self.audio[path] = (
            dict(
                preset=presets.PRESETS[scene],
                policy="sound",
                margin=0.4,
                stage="initial",
                weak=False,
                side_path=False,
                sections=[],
            )
            | values
        )
        return path

    def test_alternates_four_scenes_and_reserves_one_contrast_each(self):
        first, second, contrasts = [], [], []
        for scene, policy in enumerate(("future_bass", "future_bass", "trance", "psy")):
            first.append(self.add(f"{scene}-primary", scene, margin=0.65))
            second.append(self.add(f"{scene}-typical", scene))
            self.add(f"{scene}-alternate", scene, margin=0.25)
            self.add(f"{scene}-uncertain", scene, weak=True, margin=0.02)
            contrasts.append(
                self.add(
                    f"{scene}-contrast",
                    scene,
                    margin=0.045,
                    stage="full",
                    weak=True,
                    side_path=True,
                    policy=policy,
                )
            )
        expected = first + second + contrasts
        original = copy.deepcopy((self.entries, self.audio))
        self.assertEqual(sampler.select(self.entries, self.audio), expected)
        self.assertEqual(sampler.select(self.entries[::-1], self.audio), expected)
        self.assertEqual(sampler.select(self.entries, self.audio, 5), expected[:5])
        self.assertEqual((self.entries, self.audio), original)

    def test_missing_scenes_and_duplicates(self):
        one = self.add("only", 1)
        others = [self.add(f"track-{i}", 3) for i in range(5)]
        self.entries.append(self.entries[-1])
        self.assertEqual(sampler.select(self.entries, self.audio), [one, *others])
        self.assertEqual(sampler.select(self.entries, self.audio, 0), [])
        self.assertEqual(sampler.select(self.entries, self.audio, -1), [])
        self.assertEqual(sampler.select(self.entries, {}), [])

    def test_contrast_compares_two_future_bass_outcomes(self):
        paired = []
        for scene in (1, 2):
            self.add(f"{scene}-first", scene, margin=0.55)
            self.add(f"{scene}-second", scene, policy="genre")
            self.add(f"{scene}-uplifting", scene, policy="uplifting", margin=0.05, weak=True)
            paired.append(self.add(f"{scene}-example", scene, policy="future_bass", margin=0.1))
        self.assertEqual(sampler.select(self.entries, self.audio, 6)[-2:], paired)

    def test_album_diversity_across_scenes_and_artist_independence(self):
        first = self.add("first", album=" Shared ", artist="A")
        self.add("duplicate", 1, album="SHARED", artist="B", margin=0.9)
        different = self.add("different", 1, album="Other", artist="A")
        self.assertEqual(sampler.select(self.entries, self.audio, 2), [first, different])

    def test_representatives_then_mixed_track_without_special_policy(self):
        first = self.add("first", margin=0.65)
        second = self.add("second", margin=0.45)
        self.add("third", margin=0.3)
        mixed = self.add("mixed", margin=0.09, sections=list(presets.PRESETS))
        self.assertEqual(sampler.select(self.entries, self.audio, 3), [first, second, mixed])

    def test_extreme_lengths_only_when_needed(self):
        short = self.add("short", margin=0.9, duration=8)
        long = self.add("long", margin=0.8, duration=1700)
        normal = self.add("normal", margin=0.3, duration=360)
        self.assertEqual(sampler.select(self.entries, self.audio, 1), [normal])
        self.assertCountEqual(sampler.select(self.entries, self.audio), [short, long, normal])

    def test_missing_records_and_non_scene_outcomes_are_skipped(self):
        missing = self.add("untagged")
        del self.audio[missing]
        self.add("review", preset="review")
        self.add("excluded", preset="out_of_scope")
        good = self.add("good")
        self.assertEqual(sampler.select(self.entries, self.audio), [good])


if __name__ == "__main__":
    unittest.main()
