"""Routing, real graph contracts and interruption/resume. No music is required."""

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mso_analyzer import desktop, export, organize, presets, tags, workspace

HAS_NUMPY = importlib.util.find_spec("numpy") is not None
if HAS_NUMPY:
    import numpy as np

    from mso_analyzer import models, routing


def observation(drive, bass, motion, brightness, style, mood):
    return dict(
        metrics=dict(drive=drive, bass=bass, motion=motion, brightness=brightness),
        styles={"Electronic---" + style: 0.65},
        moods={mood: 0.3},
        seconds=6.2,
    )


QUIET = observation(0.05, 0, 0.12, 0.13, "Ambient", "relaxing")
BEAT = observation(0.9, 0.14, 0.8, 0.8, "Breakbeat", "groovy")
SPACE = observation(0.5, 0.2, 0.51, 0.55, "Progressive House", "space")
IMPACT = observation(0.98, 0.91, 0.83, 0.43, "Dubstep", "powerful")


@unittest.skipUnless(HAS_NUMPY, "requires audio extra")
class AutoTest(unittest.TestCase):
    def test_broad_tags_and_missing_genre_cannot_force_a_scene(self):
        for genre in ("House", "Electronic", "Soundtrack", "OST", "Classical", ""):
            tracks = [
                tags.Track(
                    Path(f"{i}.wav"),
                    artist="Test",
                    album="Same album",
                    genres=(genre,) if genre else (),
                )
                for i in range(4)
            ]
            entries = organize.organize(tracks).entries
            observations = {t.path: [o] for t, o in zip(tracks, (QUIET, BEAT, SPACE, IMPACT))}
            results = routing.assign(entries, observations)
            self.assertEqual([v["preset"] for v in results.values()], list(presets.PRESETS))
            self.assertTrue(
                all(0 <= score <= 1 for v in results.values() for score in v["scores"].values())
            )

    def test_competing_sections_keep_assignment_and_flag(self):
        entry = organize.organize([tags.Track(Path("x.wav"))]).entries[0]
        result = routing.assign([entry], {entry.track.path: [QUIET, IMPACT, IMPACT]})[
            entry.track.path
        ]
        self.assertEqual(result["preset"], "bass_impact")
        self.assertTrue(result["weak"])
        self.assertEqual(len(result["sections"]), 3)

    def test_no_models_still_routes_and_marks_weak(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(models, "DIRECTORY", Path(folder)),
        ):
            self.assertIn("未安装模型", routing.Analyzer().name)
            entry = organize.organize([tags.Track(Path("x.wav"))]).entries[0]
            record = dict(metrics=BEAT["metrics"], seconds=6.2)
            result = routing.assign([entry], {entry.track.path: [record]})[entry.track.path]
            self.assertTrue(result["weak"])
            self.assertEqual(result["preset"], "kinetic_pulse")
            if importlib.util.find_spec("onnxruntime"):
                (Path(folder) / next(iter(models.FILES))).write_bytes(b"wrong")
                with self.assertRaisesRegex(RuntimeError, "校验失败"):
                    routing.Analyzer()

    def test_mel_frontend_and_optional_local_models(self):
        t = np.arange(99200) / 16000
        tone = 0.1 * np.sin(2 * np.pi * 500 * t)
        features = models.patches(tone)
        self.assertEqual(features.shape, (3, 128, 96))
        self.assertEqual(features.dtype, np.float32)
        self.assertTrue(np.all(features >= 0))
        self.assertTrue(14 <= features[0, 12].argmax() <= 16)
        self.assertFalse(models.patches(np.zeros(16000)).any())
        if not any((models.DIRECTORY / f).exists() for f in models.FILES):
            self.skipTest("optional model files not installed")
        model = models.Models(models.DIRECTORY)
        self.assertEqual((len(model.styles), len(model.moods)), (400, 56))
        windows = [tone, tone[:9000], np.random.default_rng(2).normal(0, 0.12, len(t))]
        output = model.predict(windows)
        self.assertEqual(len(output), 3)
        self.assertNotEqual(output[0]["styles"], output[2]["styles"])
        for row in output:
            self.assertEqual(len(row["moods"]), 56)
            self.assertTrue(all(0 <= v <= 1 for scores in row.values() for v in scores.values()))


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "source"
        self.root.mkdir()
        self.out = desktop.default_out(self.root)
        self.state = self.out / "mso-state.db"
        fixture = Path(__file__).resolve().parent / "fixtures" / "tagged.flac"
        for name in ("a.flac", "b.flac"):
            shutil.copyfile(fixture, self.root / name)

    def open(self):
        return workspace.Workspace(self.root, self.out, state=self.state)

    def test_reject_state_or_export_inside_root_before_writing(self):
        with self.assertRaises(ValueError):
            workspace.Workspace(self.root, self.root / "out")
        with self.assertRaises(ValueError):
            workspace.Workspace(self.root, self.out, state=self.root / "unsafe" / "state.db")
        ws = self.open()
        with self.assertRaises(ValueError):
            ws.export(export.ExportSettings(m3u8=True, output_dir=self.root / "unsafe"))
        self.assertFalse((self.root / "unsafe").exists())

    @unittest.skipUnless(HAS_NUMPY and shutil.which("ffmpeg"), "requires audio extra and ffmpeg")
    def test_interruption_resume_replacement_and_bad_tags(self):
        def stop(index, *args):
            if index == 1:
                raise desktop.Stopped()

        with patch("mso_analyzer.routing.Analyzer") as analyzer:
            analyzer.return_value.version = "test-v1"
            analyzer.return_value.observe.return_value = [SPACE]
            with self.assertRaises(desktop.Stopped):
                self.open().autosort(stop)
            ws = self.open()
            ws.autosort()
            self.assertEqual((ws.hits, ws.audio_hits), (2, 1))
            self.assertEqual(analyzer.return_value.observe.call_count, 2)
            self.assertEqual(len(ws.library.by_preset["cosmic_drift"]), 2)
            self.assertEqual(ws.library.entries[0].automatic.preset, "calm_flow")
            (self.root / "a.flac").write_bytes(b"malformed metadata")
            ws = self.open()
            self.assertEqual(len(ws.library.unreadable), 1)
            ws.autosort()
            self.assertEqual((ws.hits, ws.audio_hits), (1, 1))
            self.assertEqual(len(ws.library.entries), 2)
            self.assertFalse(ws.errors)
            analyzer.return_value.version = "test-v2"
            analyzer.return_value.observe.side_effect = ValueError("decode failed")
            ws = self.open()
            ws.autosort()
            self.assertEqual(ws.audio_hits, 0)
            self.assertEqual(len(ws.errors), 2)
            self.assertFalse(ws.library.entries)

    @unittest.skipUnless(HAS_NUMPY and shutil.which("ffmpeg"), "requires audio extra and ffmpeg")
    def test_wholly_failed_run_keeps_previous_playlists(self):
        target = self.out / "playlists" / "calm_flow.m3u8"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"existing")
        with patch("mso_analyzer.routing.Analyzer") as analyzer:
            analyzer.return_value.version = analyzer.return_value.name = "test-v1"
            analyzer.return_value.observe.side_effect = ValueError("bad file")
            page, count, failed, hits = desktop.process(self.root, self.out, False)
        self.assertEqual((count, failed, hits), (0, 2, 0))
        self.assertTrue(page.is_file())
        self.assertEqual(target.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
