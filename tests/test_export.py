"""Exercise playlist formats with local paths only. No decoder is needed."""

import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer import export  # noqa: E402

NS = "{http://xspf.org/ns/0/}"


class ExportTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.out = self.root / "歌单"
        self.track = self.root / "音乐" / "风 #01 & 100%.flac"
        self.groups = {"calm_flow": [self.track], "review": [self.track], "empty": []}
        self.settings = export.ExportSettings(output_dir=self.out)

    def test_implicit_switches_never_write(self):
        self.assertEqual(export.export_playlists(self.groups, self.settings), [])
        self.assertFalse(self.out.exists())

    def test_m3u8_relative_to_sibling_and_pending_opt_in(self):
        self.settings.m3u8 = True
        (path,) = export.export_playlists(self.groups, self.settings)
        self.assertEqual(path, self.out / "calm_flow.m3u8")
        self.assertEqual(
            path.read_text("utf-8").splitlines(),
            ["#EXTM3U", str(Path("..") / "音乐" / self.track.name)],
        )
        self.settings.pending_playlist = True
        self.assertEqual(
            export.export_playlists(self.groups, self.settings), [path, self.out / "review.m3u8"]
        )

    def test_xspf_alone_uri_roundtrip(self):
        self.settings.xspf = True
        (path,) = export.export_playlists(self.groups, self.settings)
        self.assertEqual(path, self.out / "calm_flow.xspf")
        root = ET.parse(path).getroot()
        self.assertEqual(root.tag, NS + "playlist")
        self.assertEqual(root.get("version"), "1")
        self.assertEqual(root.findtext(NS + "title"), "平静纯音乐")
        uri = root.findtext(f"{NS}trackList/{NS}track/{NS}location")
        self.assertTrue(uri.startswith("../"))
        self.assertEqual(urljoin(path.as_uri(), uri), self.track.as_uri())

    def test_scene_and_extra_playlists_keep_ids_and_display_titles(self):
        names = {
            "calm_flow": "平静纯音乐",
            "kinetic_pulse": "动感跃动曲",
            "cosmic_drift": "星云漫游境",
            "bass_impact": "震撼我自己",
            "side_paths": "未定风格",
            "sampler": "先听这 12 首",
        }
        self.settings.xspf = True
        files = export.export_playlists({key: [self.track] for key in names}, self.settings)
        self.assertEqual(
            {path.stem: ET.parse(path).findtext(NS + "title") for path in files}, names
        )

    def test_independent_directories_and_modes(self):
        self.settings.m3u8 = self.settings.xspf = True
        self.settings.xspf_output_dir = self.root / "xspf"
        self.settings.xspf_path_mode = export.PathMode.ABSOLUTE
        m3u8, xspf = export.export_playlists(self.groups, self.settings)
        self.assertEqual(xspf.parent, self.settings.xspf_output_dir)
        self.assertEqual(ET.parse(xspf).findtext(f".//{NS}location"), self.track.as_uri())
        self.assertTrue(m3u8.read_text("utf-8").splitlines()[1].startswith(".."))

    def test_cross_drive_fallback(self):
        self.settings.m3u8 = self.settings.xspf = True
        with patch("os.path.relpath", side_effect=ValueError("different drives")):
            m3u8, xspf = export.export_playlists(self.groups, self.settings)
        self.assertEqual(m3u8.read_text("utf-8").splitlines()[1], str(self.track))
        self.assertEqual(ET.parse(xspf).findtext(f".//{NS}location"), self.track.as_uri())

    def test_empty_groups_clear_existing_playlists_only(self):
        self.settings.m3u8 = self.settings.xspf = True
        initial = export.export_playlists(self.groups, self.settings)
        self.groups["calm_flow"] = []
        self.assertEqual(export.export_playlists(self.groups, self.settings), initial)
        m3u8, xspf = initial
        self.assertEqual(m3u8.read_text("utf-8"), "#EXTM3U\n")
        self.assertEqual(ET.parse(xspf).findall(f".//{NS}track"), [])
        self.assertEqual(set(self.out.iterdir()), set(initial))

    def test_reject_unsafe_names_before_first_write(self):
        self.settings.m3u8 = True
        for name in ("", "..", "../escape", r"..\escape", "NUL", "C:escape", "x\n#EXTINF"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                export.export_playlists(self.groups | {name: [self.track]}, self.settings)
        self.assertFalse(self.out.exists())

    def test_m3u8_does_not_confuse_tracks_and_directives(self):
        path = self.out / "example.m3u8"
        export.write_m3u8(path, [self.out / "#abc.flac"])
        self.assertEqual(path.read_text("utf-8").splitlines()[1], "." + os.sep + "#abc.flac")
        with self.assertRaises(ValueError):
            export.write_m3u8(path, [self.out / "a\n#EXTINF.flac"])

    def test_replace_does_not_write_through_hardlink(self):
        source = self.root / "source.txt"
        source.write_bytes(b"do not overwrite")
        target = self.root / "example.m3u8"
        try:
            target.hardlink_to(source)
        except OSError as error:
            self.skipTest(f"hard links unavailable: {error}")
        export.write_m3u8(target, [self.track])
        self.assertEqual(source.read_bytes(), b"do not overwrite")
        self.assertFalse(target.samefile(source))

    def test_replace_does_not_write_through_symlink(self):
        source = self.root / "source.txt"
        source.write_bytes(b"do not overwrite")
        link = self.root / "example.xspf"
        try:
            link.symlink_to(source)
        except OSError as error:
            self.skipTest(f"symlinks unavailable: {error}")
        export.write_xspf(link, [self.track])
        self.assertEqual(source.read_bytes(), b"do not overwrite")
        self.assertFalse(link.is_symlink())

    def test_replace_failure_keeps_old_playlist_and_removes_temporary(self):
        target = self.root / "example.m3u8"
        target.write_bytes(b"original")
        with (
            patch.object(Path, "replace", side_effect=PermissionError),
            self.assertRaises(PermissionError),
        ):
            export.write_m3u8(target, [self.track])
        self.assertEqual(list(self.root.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b"original")


if __name__ == "__main__":
    unittest.main()
