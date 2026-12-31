"""Check the public summary independently of the audio and metadata libraries."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer import presets, summary  # noqa: E402


class SummaryTest(unittest.TestCase):
    def test_counts_and_denominators(self):
        result = {
            "summary": {"unreadable": 1},
            "errors": [{"path": "bad.mp3", "error": "broken"}],
            "tracks": [
                {
                    "preset": "calm_flow",
                    "weak": True,
                    "genres": [],
                    "normalized": [],
                    "automatic": {"preset": None},
                    "audio": {"sections": ["calm_flow"]},
                },
                {
                    "preset": "calm_flow",
                    "genres": ["Electronic"],
                    "normalized": ["electronic"],
                    "automatic": {"preset": "kinetic_pulse"},
                    "audio": {"sections": ["calm_flow", "kinetic_pulse"]},
                },
                {
                    "preset": "bass_impact",
                    "genres": ["Dubstep", "House"],
                    "normalized": ["dubstep", "house"],
                    "automatic": {"preset": "bass_impact"},
                    "audio": {"sections": ["bass_impact", "bass_impact"]},
                },
                {"outcome": "review", "genres": [], "audio": None},
                {"outcome": "out_of_scope", "genres": ["Classical"], "audio": None},
            ],
        }
        data = json.loads(summary.render(result))
        self.assertEqual(data["total"], 6)
        for key in ("unreadable", "error_count", "review", "out_of_scope"):
            self.assertEqual(data[key], 1)
        self.assertEqual(set(data["scenes"]), set(presets.PRESETS))
        self.assertEqual(data["scenes"]["cosmic_drift"]["count"], 0)
        self.assertEqual(data["scenes"]["calm_flow"]["count"], 2)
        self.assertEqual(data["scenes"]["calm_flow"]["weak"], 1)
        self.assertEqual(
            data["overall"],
            {
                "count": 5,
                "weak": 1,
                "missing_genres": 2,
                "generic_without_anchor": 2,
                "audio_analyzed": 3,
                "multi_section": 2,
                "section_disagreement": 1,
                "tag_comparable": 2,
                "tag_disagreement": 1,
                "mean_metrics": {},
            },
        )

    def test_no_free_text_or_dynamic_keys_even_when_metadata_is_unusual(self):
        private = "PRIVATE-SECRET 音乐"
        row = {
            "path": private,
            "title": private,
            "artist": private,
            "album": private,
            "preset": private,
            "reason": private,
            "genres": [private],
            "normalized": [private],
            "audio": {
                "model": {"styles": {private: 1}},
                "sections": [private],
                "metrics": {private: 0.45, "motion": private},
                "reason": private,
            },
        }
        encoded = summary.render(
            {
                "tracks": [row] * 6,
                "engine": private,
                "report": private,
                "playlists": [private],
                "summary": {private: 77},
                "errors": [{"error": private, "path": private}],
            }
        )
        self.assertNotIn(b"PRIVATE-SECRET", encoded)

        def check_tree(obj):
            if isinstance(obj, dict):
                for value in obj.values():
                    check_tree(value)
            else:
                self.assertIn(type(obj), (int, float))

        check_tree(json.loads(encoded.decode("utf-8")))

    def test_metric_threshold_is_per_scene_per_valid_metric(self):
        rows = [
            {"preset": "calm_flow", "audio": {"metrics": {"drive": 0.1256, "bass": 0.2}}}
            for _ in range(4)
        ]
        rows.append(
            {"preset": "cosmic_drift", "audio": {"metrics": {"drive": 0.6, "bass": float("nan")}}}
        )
        rows.append({"preset": "calm_flow", "audio": {"metrics": {"drive": 0.2, "bass": True}}})
        data = json.loads(summary.render({"tracks": rows}))
        self.assertEqual(data["overall"]["mean_metrics"], {"drive": 0.22})
        self.assertEqual(data["scenes"]["calm_flow"]["mean_metrics"], {"drive": 0.14})
        self.assertEqual(data["scenes"]["cosmic_drift"]["mean_metrics"], {})

    def test_no_successful_tracks(self):
        data = json.loads(summary.render({"tracks": [], "summary": {"unreadable": 3}}))
        self.assertEqual(data["total"], 3)
        self.assertEqual(data["overall"]["count"], 0)
        with self.assertRaisesRegex(ValueError, "invalid unreadable count"):
            summary.render({"tracks": [], "summary": {"unreadable": "private"}})
