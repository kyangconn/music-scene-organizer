"""Personal scene policies tested on isolated evidence, without a real library."""

import importlib.util
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mso_analyzer import export, organize, presets, tags, workspace

if importlib.util.find_spec("numpy"):
    import numpy as np

    from mso_analyzer import routing
else:
    routing = None

CALM, BEAT, SPACE, IMPACT = presets.PRESETS


def clip(style="Tech Trance", mood="space", bass=0.93, strength=0.7):
    return {
        "seconds": 6.2,
        "metrics": {"drive": 0.93, "motion": 0.56, "brightness": 0.54, "pulse": 0.58, "bass": bass},
        "styles": {"Electronic---" + style: strength},
        "moods": {mood: 0.25},
    }


def song(*genres, album="", artist="", title=""):
    track = tags.Track(
        Path("test.flac"), album=album, artist=artist, title=title, genres=genres, duration=280
    )
    return organize.organize([track]).entries[0]


@unittest.skipUnless(routing, "requires audio extra")
class PolicyTest(unittest.TestCase):
    def test_explicit_impact_can_have_almost_no_bass(self):
        for label in (
            "Hardstyle",
            "Rawstyle",
            "Nightcore",
            "J-Core",
            "Hardcore",
            "Melodic Dubstep",
            "Deadstep",
            "Deathstep",
        ):
            with self.subTest(label=label):
                record = routing.route(song(label), [clip("Electro House", "party", 0.01)] * 3)
                self.assertEqual(record["preset"], IMPACT)
                self.assertEqual(record["policy"], "impact_tag")
        self.assertNotEqual(routing.route(song("Freestyle"), [clip()])["policy"], "impact_tag")
        self.assertEqual(
            routing.route(song(title="Track (Nightcore Edit)"), [clip()])["preset"], IMPACT
        )

    def test_low_frequency_is_insufficient_and_dubstep_can_split(self):
        track = song("Dubstep")
        soft = routing.route(track, [clip("Chillwave", "dream", 1.0)])
        hard = routing.route(track, [clip("Dubstep", "heavy", 0.45)])
        self.assertEqual((soft["preset"], hard["preset"]), (SPACE, IMPACT))
        self.assertNotEqual(routing.route(song(), [clip("House", "party", 1)])["preset"], IMPACT)

    def test_trance_counterexamples_have_no_artist_dependency(self):
        cases = [
            (song("Dubstep", album="AD:TRANCE 2"), clip("Tech Trance", "energetic")),
            (song("Ambient", "Electronic"), clip("Trance", "energetic")),
            (song("Trance", "Ambient"), clip("Hardcore", "heavy")),
        ]
        for entry, sound in cases:
            a = routing.route(entry, [sound] * 3)
            other = replace(
                entry, track=replace(entry.track, artist="other", album_artist="another")
            )
            self.assertEqual(a, routing.route(other, [sound] * 3))
            self.assertEqual(a["preset"], SPACE)
        self.assertNotEqual(routing.route(song(album="Entrance"), [clip()])["policy"], "album")
        self.assertNotEqual(
            routing.route(song(album="AD:TRANCE 8"), [clip("Hardcore", "heavy")])["policy"], "album"
        )

    def test_subgenre_exceptions(self):
        self.assertEqual(routing.route(song("Psy-Trance"), [clip("Psy-Trance")])["preset"], IMPACT)
        for genre, slow, fast in (
            ("Uplifting Trance", "dream", "party"),
            ("Future Bass", "emotional", "energetic"),
        ):
            self.assertEqual(routing.route(song(genre), [clip("Chillwave", slow)])["preset"], SPACE)
            self.assertEqual(
                routing.route(song(genre), [clip("Electro House", fast)])["preset"], BEAT
            )

    def test_preference_cannot_suppress_close_audio_sampling(self):
        windows = [clip("Electro House", "party"), clip("Tech Trance"), clip("Tech Trance")]
        preferred = routing.route(song("Trance"), windows)
        self.assertGreater(preferred["margin"], 0.15)
        self.assertTrue(preferred["sound_unstable"] or preferred["sound_margin"] < 0.15)
        self.assertEqual(routing.next_pass(preferred, 280), "extra")

    def test_local_smoothing_uses_real_neighbours_and_keeps_strong_breaks(self):
        bridge = np.array([[0, 0.2, 0.1, 0.7]] * 5)
        bridge[2] = [0, 0.51, 0.1, 0.5]
        windows = [dict(clip(), start=i * 6.2) for i in range(5)]
        self.assertEqual(routing._bridge(bridge, windows, 31)[1], 1)
        self.assertEqual(routing._bridge(bridge, [clip()] * 5, 31)[1], 1)
        self.assertEqual(routing._bridge(bridge, [clip()] * 5, 37.2)[1], 0)
        gap = [dict(w, start=w["start"] + 6.2 * (i >= 2)) for i, w in enumerate(windows)]
        self.assertEqual(routing._bridge(bridge, gap, 37.2)[1], 0)
        bridge[2, 1] = 0.95
        self.assertEqual(routing._bridge(bridge, windows, 31)[1], 0)
        self.assertEqual(routing.route(song(), [clip()] * 5, stage="extra")["smoothed"], 0)

    def test_side_paths_are_an_optional_overlap(self):
        self.assertTrue(routing.route(song("8-bit"), [clip()])["side_path"])
        self.assertFalse(routing.route(song("Doujin"), [clip()])["side_path"])
        self.assertTrue(routing.route(song("Vocaloid"), [dict(clip(), seconds=2)])["side_path"])
        with TemporaryDirectory() as directory:
            folder = Path(directory).resolve()
            root = folder / "music"
            root.mkdir()
            ws = workspace.Workspace(root, folder / "out")
            files = [root / name for name in ("a.wav", "b.wav")]
            ws.library = organize.organize([tags.Track(p, genres=("Ambient",)) for p in files])
            ws.audio = {
                files[0]: {"side_path": True, "sampler_rank": 2},
                files[1]: {"sampler_rank": 1},
            }
            settings = export.ExportSettings(
                m3u8=True, output_dir=ws.out, path_mode=export.PathMode.ABSOLUTE
            )
            self.assertEqual([p.stem for p in ws.export(settings)], [CALM])
            written = ws.export(settings, include_sampler=True, side_paths=True)
            groups = {p.stem: p.read_text(encoding="utf-8").splitlines()[1:] for p in written}
            self.assertEqual(groups[CALM], list(map(str, files)))
            self.assertEqual(groups["sampler"], list(map(str, reversed(files))))
            self.assertEqual(groups["side_paths"], [str(files[0])])
