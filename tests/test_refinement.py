"""Routing stability, independent refinement cache and safe fallback."""

import importlib.util
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mso_analyzer import organize, tags, workspace

if importlib.util.find_spec("numpy"):
    from mso_analyzer import routing
else:
    routing = None


def observation(style, mood, drive, bass, motion, brightness):
    return {
        "seconds": 6.2,
        "styles": {"Electronic---" + style: 0.7},
        "moods": {mood: 0.3},
        "metrics": dict(
            drive=drive,
            bass=bass,
            motion=motion,
            brightness=brightness,
            pulse=0.6,
        ),
    }


QUIET = observation("Ambient", "relaxing", 0.05, 0.02, 0.1, 0.2)
BEAT = observation("Breakbeat", "groovy", 0.9, 0.2, 0.7, 0.85)
TRANCE = observation("Tech Trance", "space", 0.91, 0.83, 0.66, 0.6)


@unittest.skipUnless(routing, "requires audio extra")
class RefinementTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "music"
        self.root.mkdir()
        self.path = self.root / "test.mp3"
        self.path.write_bytes(b"fixture")
        self.track = tags.Track(self.path.resolve(), duration=180)
        self.entry = organize.organize([self.track]).entries[0]

    def test_section_change_alone_does_not_invalidate_a_stable_winner(self):
        result = routing.route(self.entry, [BEAT, QUIET, BEAT, BEAT, BEAT])
        self.assertEqual(result["preset"], "kinetic_pulse")
        self.assertEqual(len(set(result["sections"])), 2)
        self.assertFalse(result["unstable"])
        self.assertFalse(result["weak"])
        self.assertIsNone(routing.next_pass(result, 180))

    def test_leave_one_out_and_duration_limits(self):
        result = routing.route(self.entry, [QUIET, BEAT, BEAT])
        self.assertTrue(result["unstable"])
        self.assertTrue(result["weak"])
        self.assertEqual(routing.next_pass(result, 180), "extra")
        self.assertEqual(routing.next_pass(result, 30), "full")
        self.assertEqual(routing.next_pass(dict(result, stage="extra"), 180), "full")
        self.assertEqual(routing.next_pass(dict(result, stage="extra"), 775), "full")
        self.assertIsNone(routing.next_pass(dict(result, stage="extra"), 1201))
        self.assertIsNone(routing.next_pass(dict(result, stage="full"), 180))
        self.assertIsNone(routing.next_pass(result, 0))

    def test_tech_trance_beats_repetitive_bass(self):
        result = routing.route(self.entry, [TRANCE] * 3)
        self.assertEqual(result["preset"], "cosmic_drift")

    def test_chronological_merge_skips_silence(self):
        combined = routing.merge_sections(
            [QUIET, BEAT, TRANCE], [dict(BEAT, position=0.1), dict(QUIET, position=0.6)]
        )
        self.assertEqual([w["position"] for w in combined], [0.1, 0.2, 0.5, 0.6, 0.8])
        self.assertNotIn("position", QUIET)

    def run_workspace(self, analyzer, refine):
        out = self.root.parent / "out"
        with (
            patch("mso_analyzer.tags.read", return_value=self.track),
            patch("mso_analyzer.decoder.ffmpeg", return_value="ffmpeg"),
            patch("mso_analyzer.routing.Analyzer", return_value=analyzer),
        ):
            ws = workspace.Workspace(self.root, out, state=out / "mso-state.db")
            ws.autosort(refine=refine)
        return ws

    def test_three_stage_cache_and_fallback(self):
        from unittest.mock import Mock

        analyzer = Mock(version="unit", name="test")
        analyzer.observe.return_value = [QUIET, BEAT, BEAT]
        analyzer.supplement.return_value = [dict(QUIET, position=0.1)]
        analyzer.full.side_effect = ValueError("short decode")
        ws = self.run_workspace(analyzer, False)
        self.assertEqual(ws.audio[self.track.path]["stage"], "initial")
        analyzer.supplement.assert_not_called()
        ws = self.run_workspace(analyzer, True)
        self.assertEqual(ws.audio_hits, 1)
        self.assertEqual(len(ws.refinement_errors), 1)
        self.assertTrue(ws.audio[self.track.path]["weak"])
        self.assertEqual(ws.audio[self.track.path]["stage"], "extra")
        self.assertEqual(len(ws.library.entries), 1)
        self.assertFalse(ws.errors)
        analyzer.full.side_effect = None
        analyzer.full.return_value = [TRANCE] * 30
        ws = self.run_workspace(analyzer, True)
        self.assertEqual(ws.refinement_hits, 1)
        result = ws.audio[self.track.path]
        self.assertEqual(result["preset"], "cosmic_drift")
        self.assertEqual(result["sections"], ["cosmic_drift"] * 30)
        self.assertEqual(result["stage"], "full")
        ws = self.run_workspace(analyzer, True)
        self.assertEqual(ws.refinement_hits, 1)  # reuse the full cached pass directly
        self.assertEqual(ws.audio[self.track.path], result)
        self.assertEqual(analyzer.observe.call_count, 1)
        self.assertEqual(analyzer.supplement.call_count, 1)
        self.assertEqual(analyzer.full.call_count, 2)


if __name__ == "__main__":
    unittest.main()
