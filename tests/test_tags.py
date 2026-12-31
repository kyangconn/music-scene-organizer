"""Read-only tag and traversal tests against tiny local fixtures."""

from __future__ import annotations

import importlib.util
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer import organize, tags  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
HAS_FIXTURE_WRITER = importlib.util.find_spec("mutagen") is not None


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
        self.assertEqual(
            tags.genre_values({"genre": ["Trance", "Ambient", "Trance"]}), ["Trance", "Ambient"]
        )
        self.assertEqual(tags.genre_values({"Genre": "Trance\0Ambient"}), ["Trance", "Ambient"])
        self.assertEqual(tags.genre_values({"WM/Genre": ["Ambient", "(17)"]}), ["Ambient"])

    @unittest.skipUnless(HAS_FIXTURE_WRITER, "requires development fixture writer")
    def test_repeated_vorbis_genres(self) -> None:
        from mutagen.flac import FLAC

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "多值.flac"
            shutil.copyfile(FIXTURES / "tagged.flac", path)
            metadata = FLAC(path)
            metadata["genre"] = ["Ambient", "Trance", "Ambient", "Doujin"]
            metadata.save()
            source = path.read_bytes()
            with patch.object(tags, "ffmpeg", side_effect=AssertionError("Unexpected FFmpeg call")):
                track = tags.read(path)
            self.assertTrue(track.readable, track.error)
            self.assertEqual(track.genres, ("Ambient", "Trance", "Doujin"))
            self.assertEqual(path.read_bytes(), source)

    @unittest.skipUnless(HAS_FIXTURE_WRITER, "requires development fixture writer")
    def test_id3_multiple_values_and_display_artist(self) -> None:
        from mutagen.id3 import ID3, TCON, TIT2, TPE1, TPE2, TRCK, TXXX

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "多值.mp3"
            shutil.copyfile(FIXTURES / "untagged.mp3", path)
            metadata = ID3()
            metadata.add(TIT2(encoding=3, text=["曲名"]))
            metadata.add(TPE1(encoding=3, text=["甲", "乙"]))
            metadata.add(TPE2(encoding=3, text=["合集"]))
            metadata.add(TXXX(encoding=3, desc="DISPLAY ARTIST", text=["甲 feat. 乙"]))
            metadata.add(TRCK(encoding=3, text=["4/12"]))
            metadata.add(TCON(encoding=3, text=["Future Bass", "House", "Electro"]))
            metadata.save(path, v2_version=4)
            source = path.read_bytes()
            track = tags.read(path)
            self.assertTrue(track.readable, track.error)
            self.assertEqual(track.title, "曲名")
            self.assertEqual(track.artist, "甲 feat. 乙")
            self.assertEqual(track.display_artist, "合集")
            self.assertEqual(track.genres, ("Future Bass", "House", "Electro"))
            self.assertEqual(track.track_number, 4)
            self.assertEqual(path.read_bytes(), source)

    def test_fallback_uses_a_bounded_local_metadata_probe(self) -> None:
        result = subprocess.CompletedProcess(
            [],
            0,
            stdout=b";FFMETADATA1\ntitle=A\\=B\\;C\\#D\\\\E\nalbum_artist=Collection\n"
            b"genre=Trance\ngenre=Ambient\ntrack=5/12\ndate=2020-12\n[STREAM]\ntitle=Ignored\n",
            stderr=b"  Duration: 00:03:05.12, start: 0.000000\n",
        )
        with tempfile.TemporaryDirectory() as temp:
            for suffix in (".aac", ".ape", ".dsf", ".wv"):
                path = Path(temp) / ("本地 & #1" + suffix)
                path.write_bytes(b"test input")
                with (
                    self.subTest(suffix=suffix),
                    patch.object(tags, "ffmpeg", return_value="local"),
                    patch.object(subprocess, "run", return_value=result) as run,
                ):
                    track = tags.read(path)
                    self.assertTrue(track.readable, track.error)
                    self.assertEqual(track.title, "A=B;C#D\\E")
                    self.assertEqual(track.album_artist, "Collection")
                    self.assertEqual(track.genres, ("Trance", "Ambient"))
                    self.assertEqual((track.year, track.track_number), (2020, 5))
                    self.assertAlmostEqual(track.duration, 185.12)
                    cmd = run.call_args.args[0]
                    self.assertEqual(cmd[cmd.index("-protocol_whitelist") + 1], "file")
                    self.assertEqual(cmd[cmd.index("-i") + 1], str(path.resolve()))
                    self.assertEqual(cmd[cmd.index("-t") + 1], "0")
                    self.assertEqual(cmd[-1], "pipe:1")
                    self.assertGreater(run.call_args.kwargs["timeout"], 0)

    def test_probe_failure_is_visible(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "unsupported.ape"
            path.write_bytes(b"invalid")
            with patch.object(tags, "ffmpeg", side_effect=FileNotFoundError("no FFmpeg")):
                track = tags.read(path)
            self.assertFalse(track.readable)
            self.assertIn("no FFmpeg", track.error)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires local ffmpeg")
    def test_wavpack_metadata_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "测试 & #1.wv"
            subprocess.run(
                [
                    tags.ffmpeg(),
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(FIXTURES / "tagged.flac"),
                    "-c:a",
                    "wavpack",
                    "-metadata",
                    "title=标题 #1;A=B",
                    str(path),
                ],
                check=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            source = path.read_bytes()
            track = tags.read(path)
            self.assertTrue(track.readable, track.error)
            self.assertEqual(track.title, "标题 #1;A=B")
            self.assertEqual(track.genres, ("Ambient",))
            self.assertAlmostEqual(track.duration, 0.2, delta=0.02)
            self.assertEqual(path.read_bytes(), source)


class ScanTest(unittest.TestCase):
    def test_order_no_writes_and_invalid_roots(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "live").mkdir()
            files = [root / "live" / "曲目.DSF", root / "Z.flac", root / "ignored.txt"]
            for path in files:
                path.write_bytes(b"untouched")
            self.assertEqual(tags.scan(root), files[:2])
            self.assertEqual(tags.scan(root, recursive=False), [files[1]])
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
                    scandir.side_effect = [
                        scandir.return_value
                    ]  # fail if a directory link is followed
                    self.assertEqual(tags.scan(root), [])

    def test_report_directory_errors(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(tags.os, "scandir", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(PermissionError, "denied"):
                    tags.scan(Path(temp))
                with self.assertRaisesRegex(PermissionError, "denied"):
                    tags.scan(Path(temp), issues=[])

    def test_collect_descendant_errors_only_when_requested(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            valid = root / "song.mp3"
            valid.touch()
            denied = root / "denied"
            denied.mkdir()
            real_scandir = tags.os.scandir

            def simulate_denied(path):
                if path == denied:
                    raise PermissionError("blocked")
                return real_scandir(path)

            issues = []
            with patch.object(tags.os, "scandir", side_effect=simulate_denied):
                with self.assertRaises(PermissionError):
                    tags.scan(root)
                self.assertEqual(tags.scan(root, issues=issues), [valid])
            self.assertEqual(issues, [{"path": str(denied), "error": "blocked"}])


if __name__ == "__main__":
    unittest.main()
