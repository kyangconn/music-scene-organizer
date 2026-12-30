"""Integration checks against the tiny audio fixtures shared with Go."""

from __future__ import annotations

import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer import organize, tags  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[2] / "internal" / "tags" / "testdata"


class ReadTest(unittest.TestCase):
    def test_flac_and_mp3_metadata(self) -> None:
        flac = tags.read(FIXTURES / "tagged.flac")
        self.assertTrue(flac.readable, flac.error)
        self.assertEqual(flac.album_artist, "Test Album Artist")
        self.assertEqual(flac.genres, ("Ambient",))
        self.assertEqual((flac.year, flac.track_number), (2021, 3))

        mp3 = tags.read(FIXTURES / "tagged.mp3")
        self.assertTrue(mp3.readable, mp3.error)
        self.assertEqual((mp3.artist, mp3.album), ("Test Artist", "Test Album"))
        self.assertEqual(mp3.genres, ("Chillout/Ambient",))
        self.assertEqual(mp3.year, 2019)
        for track in (flac, mp3):
            self.assertGreater(track.duration, 0.0)

    def test_untagged_and_corrupt_are_distinct(self) -> None:
        track = tags.read(FIXTURES / "untagged.mp3")
        self.assertTrue(track.readable, track.error)
        self.assertGreater(track.duration, 0.0)
        self.assertEqual(track.display_title, "untagged")
        self.assertEqual(track.genres, ())
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "broken.mp3"
            path.write_bytes(b"invalid")
            broken = tags.read(path)
            self.assertFalse(broken.readable)
            self.assertTrue(broken.error)
            library = organize.organize([track, broken])
            self.assertEqual(library.unreadable, [path])
            self.assertEqual([entry.track for entry in library.review], [track])

    def test_multivalue_genres(self) -> None:
        self.assertEqual(tags.genre_values({"genre": ["Trance", "Ambient", "Trance"]}), ["Trance", "Ambient"])
        self.assertEqual(tags.genre_values({"Genre": "Trance\0Ambient"}), ["Trance", "Ambient"])
        self.assertEqual(tags.genre_values({"WM/Genre": ["Ambient", "(17)"]}), ["Ambient"])


class ScanTest(unittest.TestCase):
    def test_order_no_writes_and_invalid_roots(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "live").mkdir()
            files = [root / "live" / "曲目.DSF", root / "Z.flac", root / "ignored.txt"]
            for path in files:
                path.write_bytes(b"untouched")
            self.assertEqual(tags.scan(root), files[:2])
            self.assertEqual({p for p in root.rglob("*") if p.is_file()}, set(files))
            self.assertTrue(all(p.read_bytes() == b"untouched" for p in files))
            with self.assertRaises(NotADirectoryError):
                tags.scan(files[0])
            with self.assertRaises(FileNotFoundError):
                tags.scan(root / "absent")

    def test_skip_links_and_junctions_without_special_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(tags.os, "scandir") as scandir:
                for mode, flags in (
                    (stat.S_IFLNK, 0),
                    (stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT),
                    (stat.S_IFREG, stat.FILE_ATTRIBUTE_REPARSE_POINT),
                ):
                    def link_stat(*, follow_symlinks):
                        self.assertFalse(follow_symlinks)
                        return SimpleNamespace(st_mode=mode, st_file_attributes=flags)

                    link = SimpleNamespace(stat=link_stat, path=str(root / "escape.mp3"))
                    scandir.return_value.__enter__.return_value = [link]
                    scandir.side_effect = [scandir.return_value]  # fail if a directory link is followed
                    self.assertEqual(tags.scan(root), [])

    def test_report_directory_errors(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(tags.os, "scandir", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(PermissionError, "denied"):
                    tags.scan(Path(temp))


if __name__ == "__main__":
    unittest.main()
