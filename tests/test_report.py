"""Exercise the report without opening a browser or accessing a real library."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer import organize, report  # noqa: E402
from mso_analyzer.tags import Track  # noqa: E402


def payload(document: str) -> dict:
    return json.loads(document.split('id="data">', 1)[1].split("</script>", 1)[0])


class ReportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name).resolve()
        self.workspace = SimpleNamespace(
            root=directory / "音 乐 #1",
            out=directory / "output",
            engine="模型 A",
            library=organize.Library(),
            errors=[],
            audio={},
        )

    def test_scores_and_unsafe_metadata_round_trip_without_writes(self):
        workspace = self.workspace
        path = workspace.root / "曲目 #7 & 50%.mp3"
        attack = '</ScRiPt><img src="https://example.invalid/" onerror="alert(0)">'
        track = Track(
            path, title=attack, artist="甲 & 乙", album="精选", genres=("Ambient",), duration=122.3
        )
        workspace.library = organize.organize([track])
        workspace.audio = {
            path: {
                "scores": {
                    "calm_flow": 0.42,
                    "kinetic_pulse": 0.4,
                    "cosmic_drift": 0.1,
                    "bass_impact": 0.08,
                },
                "weak": True,
                "reason": "两类接近 < 要求",
                "metrics": {
                    "bass": 0,
                    "motion": 0.36,
                    "brightness": 0.61,
                    "drive": 0.49,
                    "pulse": 0.5,
                },
            }
        }
        playlist = workspace.out / "play lists" / "calm_flow.m3u8"
        html = report.render(
            workspace, [playlist, playlist.with_suffix(".xspf"), workspace.out / "notes.md"]
        ).decode()
        data = payload(html)
        self.assertNotIn("<img", html.lower())
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("autoplay", html)
        self.assertIn('preload="none"', html)
        self.assertEqual(data["engine"], workspace.engine)
        self.assertEqual(data["root"], str(workspace.root))
        self.assertEqual(len(data["tracks"]), 1)
        row = data["tracks"][0]
        self.assertEqual(row["title"], attack)
        self.assertEqual(row["artist"], track.artist)
        self.assertEqual(row["uri"], path.as_uri())
        self.assertEqual(row["genres"], ["Ambient"])
        self.assertEqual(row["scene"], "calm_flow")
        self.assertTrue(row["weak"])
        self.assertEqual(row["reason"], workspace.audio[path]["reason"])
        self.assertEqual(row["scores"], workspace.audio[path]["scores"])
        self.assertEqual(set(row["metrics"]), {"bass", "motion", "brightness", "drive"})
        self.assertEqual([p["format"] for p in data["playlists"]], ["M3U8", "XSPF"])
        self.assertEqual(data["playlists"][0]["uri"], playlist.as_uri())
        self.assertFalse(workspace.out.exists())
        self.assertFalse(workspace.root.exists())

    def test_errors_and_unreadable_files_are_counted_once(self):
        workspace = self.workspace
        ok, bad, missing = [
            workspace.root / name for name in ("tagged.flac", "broken.wav", "missing.mp3")
        ]
        workspace.library = organize.organize(
            [
                Track(ok, genres=("Dubstep",)),
                Track(bad, readable=False),
                Track(missing, readable=False),
            ]
        )
        workspace.errors = [
            {"path": str(ok), "error": "音频解码失败"},
            {"path": str(bad), "error": "文件损坏"},
            {"path": bad.name, "error": "文件损坏"},
        ]
        rows = payload(report.render(workspace, []).decode())["tracks"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["scene"], "bass_impact")
        self.assertEqual(rows[0]["error"], "音频解码失败")
        self.assertEqual(rows[0]["scores"], {})
        self.assertEqual(rows[1]["error"], "文件损坏")
        self.assertIsNone(rows[1]["uri"])
        self.assertFalse(rows[1]["side_path"])
        self.assertIsNone(rows[1]["sampler_rank"])
        self.assertFalse(rows[1]["mixed"])
        self.assertIsNone(rows[1]["margin"])
        self.assertTrue(rows[2]["error"])

    def test_extra_playlists_preserve_scene_and_explanation(self):
        workspace = self.workspace
        ranks = [12, 1, 0, 13, True, "2", None]
        tracks = [
            Track(workspace.root / f"{n}.mp3", genres=("Dubstep",)) for n in range(len(ranks))
        ]
        workspace.library = organize.organize(tracks)
        workspace.audio = {
            track.path: {
                "sampler_rank": rank,
                "side_path": i == 1,
                "reason": "鼓点密集，低频冲击强",
            }
            for i, (track, rank) in enumerate(zip(tracks, ranks))
        }
        files = [workspace.out / f"{key}.m3u8" for key in ("side_paths", "sampler")]
        html = report.render(workspace, files).decode()
        data = payload(html)
        self.assertEqual(
            data["scenes"],
            {
                "calm_flow": "平静纯音乐",
                "kinetic_pulse": "动感跃动曲",
                "cosmic_drift": "星云漫游境",
                "bass_impact": "震撼我自己",
            },
        )
        self.assertEqual([p["label"] for p in data["playlists"]], ["未定风格", "先听这 12 首"])
        rows = data["tracks"]
        self.assertEqual([r["sampler_rank"] for r in rows], [12, 1, None, None, None, None, None])
        self.assertEqual([r["title"] for r in rows if r["side_path"]], ["1"])
        self.assertTrue(all(r["scene"] == "bass_impact" for r in rows))
        self.assertEqual(rows[1]["reason"], "鼓点密集，低频冲击强")
        self.assertNotIn("autoplay", html)
        self.assertIn('id="samplerPlay" hidden', html)

    def test_section_changes_and_weak_matches_are_independent(self):
        workspace = self.workspace
        tracks = [Track(workspace.root / f"{n}.flac", genres=("Ambient",)) for n in range(4)]
        workspace.library = organize.organize(tracks)
        sections = ["calm_flow", "cosmic_drift", "bass_impact", "calm_flow", "calm_flow"]
        workspace.audio = {
            tracks[0].path: {
                "sections": sections,
                "refined": True,
                "weak": False,
                "scores": {"kinetic_pulse": 0.2, "calm_flow": 0.75, "bass_impact": 0.35},
            },
            tracks[1].path: {
                "sections": ["calm_flow", "invalid", "calm_flow"],
                "weak": True,
                "scores": {"calm_flow": 0.50001, "cosmic_drift": 0.5},
            },
            tracks[2].path: {
                "sections": ["cosmic_drift", "calm_flow"],
                "weak": True,
                "scores": {"cosmic_drift": 0.5, "calm_flow": 0.5},
            },
            tracks[3].path: {"scores": {"calm_flow": 0.7}},
        }
        rows = payload(report.render(workspace, []).decode())["tracks"]
        self.assertEqual(rows[0]["sections"], sections)
        self.assertEqual(rows[1]["sections"], ["calm_flow", "calm_flow"])
        self.assertEqual([r["mixed"] for r in rows], [True, False, True, False])
        self.assertEqual([r["weak"] for r in rows], [False, True, True, False])
        self.assertEqual([r["refined"] for r in rows], [True, False, False, False])
        self.assertEqual([r["margin"] for r in rows], [0.4, 0.00001, 0, None])

    def test_empty_and_large_libraries(self):
        workspace = self.workspace
        self.assertEqual(payload(report.render(workspace, []).decode())["tracks"], [])
        tracks = [Track(workspace.root / f"{n}.flac") for n in range(1376)]
        workspace.library = organize.organize(tracks)
        rows = payload(report.render(workspace, []).decode())["tracks"]
        self.assertEqual([row["uri"] for row in rows], [t.path.as_uri() for t in tracks])
        self.assertTrue(all(row["scene"] is None for row in rows))


if __name__ == "__main__":
    unittest.main()
