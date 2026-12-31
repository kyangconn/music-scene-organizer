"""Read-only CLI checks with tiny fixtures and temporary libraries."""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer import cli, tags

FIXTURES = Path(__file__).parent / "fixtures"


class InspectLibraryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "音乐"
        self.root.mkdir()

    def invoke(self, command, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main([command, "--root", str(self.root), *args])
        self.assertEqual(code, expected, stderr.getvalue())
        return stderr.getvalue() if expected else stdout.getvalue()

    def test_scan_reports_size_order_and_recursion_without_reading_tags(self):
        album = self.root / "album"
        album.mkdir()
        files = [album / "一.FLAC", self.root / "two.mp3", self.root / "ignore.txt"]
        for i, path in enumerate(files, 1):
            path.write_bytes(b"x" * i)
        before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in files}
        with patch.object(tags, "read", side_effect=AssertionError("scan read tags")):
            result = json.loads(self.invoke("scan", "--json"))
            self.assertEqual(
                result["summary"],
                {
                    "tracks": 2,
                    "bytes": 3,
                    "issues": 0,
                    "skipped_too_recent": 0,
                },
            )
            self.assertEqual([row["path"] for row in result["tracks"]], list(map(str, files[:2])))
            self.assertIn("modified_at", result["tracks"][0])
            self.assertNotIn("two.mp3", self.invoke("scan"))
            listing = self.invoke("scan", "--no-recursive", "--list")
            self.assertIn("two.mp3", listing)
            self.assertNotIn("一.FLAC", listing)
        after = {
            p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob("*") if p.is_file()
        }
        self.assertEqual(before, after)

    def test_age_filter_is_opt_in(self):
        old, new = self.root / "old.mp3", self.root / "new.mp3"
        old.touch()
        new.touch()
        os.utime(old, (1000000000, 1000000000))
        os.utime(new, (1000000010, 1000000010))
        with patch(
            "mso_analyzer.inspect_library.time.time_ns", return_value=1_000_000_015_000_000_000
        ):
            result = json.loads(self.invoke("scan", "--json", "--min-file-age-seconds", "15"))
            self.assertEqual(result["summary"]["skipped_too_recent"], 1)
            self.assertEqual([row["path"] for row in result["tracks"]], [str(old)])

    def test_readable_tagless_and_corrupt_counts_are_disjoint(self):
        for name in ("tagged.mp3", "tagged.flac", "untagged.mp3"):
            shutil.copyfile(FIXTURES / name, self.root / name)
        broken = self.root / "bad.flac"
        broken.write_bytes(b"not audio")
        before = {path: path.read_bytes() for path in self.root.iterdir()}
        result = json.loads(self.invoke("stats", "--json", "--top", "1"))
        self.assertEqual(result["tracks"], 4)
        self.assertEqual((result["tagged"], result["no_tags"], result["unreadable"]), (2, 1, 1))
        for field in ("title", "artist", "album", "genre", "year"):
            self.assertEqual(result["with_" + field], 2)
        self.assertEqual(result["distinct_genres"], 2)
        self.assertEqual(result["distinct_albums"], 1)
        self.assertEqual(result["distinct_years"], 2)
        self.assertEqual(result["genres"], [{"Value": "Ambient", "Count": 2}])
        self.assertEqual(result["artists"], [{"Value": "Test Artist", "Count": 2}])
        self.assertEqual(result["years"], [{"Value": "2019", "Count": 1}])
        self.assertEqual([row["path"] for row in result["issues"]], [str(broken)])
        self.assertTrue(result["issues"][0]["error"])
        text = self.invoke("stats")
        self.assertIn("50.0%", text)
        self.assertIn("Chillout", text)
        self.assertIn("bad.flac", text)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})

    def test_distinct_values_are_folded_once_per_file_and_top_zero_keeps_all(self):
        a, b = self.root / "a.wav", self.root / "b.wav"
        a.touch()
        b.touch()
        records = {
            a: tags.Track(a, artist="One", album="Same", genres=("Rock/rock; Drum & Bass", "ROCK")),
            b: tags.Track(b, artist="ONE", album="same", genres=(r"rock|Unknown\drum & bass",)),
        }
        with patch.object(tags, "read", side_effect=records.__getitem__):
            result = json.loads(self.invoke("stats", "--top", "0", "--json"))
        self.assertEqual(
            result["genres"],
            [
                {"Value": "Drum & Bass", "Count": 2},
                {"Value": "Rock", "Count": 2},
                {"Value": "Unknown", "Count": 1},
            ],
        )
        self.assertEqual(result["artists"], [{"Value": "One", "Count": 2}])
        self.assertEqual(result["distinct_albums"], 1)
        self.assertEqual(result["issues"], [])

    def test_empty_root_and_invalid_inputs(self):
        empty = json.loads(self.invoke("stats", "--json"))
        self.assertEqual(empty["tracks"], 0)
        self.assertEqual(empty["genres"], [])
        self.assertIn("0.0%", self.invoke("stats"))
        self.assertIn("--top", self.invoke("stats", "--top", "-1", expected=2))
        self.assertIn(
            "--min-file-age-seconds",
            self.invoke(
                "scan",
                "--min-file-age-seconds",
                "-1",
                expected=2,
            ),
        )
        self.root = self.root / "missing"
        self.assertIn("missing", self.invoke("scan", expected=2))

    def test_default_top_and_utf8_json_on_a_legacy_pipe(self):
        records = [
            tags.Track(self.root / f"{i}.mp3", artist=f"🎧 {i}", year=1980 + i) for i in range(26)
        ]
        with (
            patch.object(tags, "scan", return_value=[t.path for t in records]),
            patch.object(tags, "read", side_effect=records),
            io.TextIOWrapper(io.BytesIO(), encoding="gbk") as output,
            redirect_stdout(output),
        ):
            self.assertEqual(cli.main(["stats", "--root", str(self.root), "--json"]), 0)
            result = json.loads(output.buffer.getvalue().decode("utf-8"))
        self.assertEqual(result["distinct_artists"], 26)
        self.assertEqual(len(result["artists"]), 25)
        self.assertEqual(result["artists"][0], {"Value": "🎧 0", "Count": 1})
        self.assertEqual(len(result["years"]), 25)

    def test_subdirectory_failure_is_an_issue_not_a_broken_track(self):
        folder = self.root / "denied"
        folder.mkdir()
        shutil.copyfile(FIXTURES / "untagged.mp3", self.root / "ok.mp3")
        real_scandir = os.scandir

        def scan(path):
            if Path(path) == folder:
                raise PermissionError("access denied")
            return real_scandir(path)

        with patch.object(tags.os, "scandir", side_effect=scan):
            result = json.loads(self.invoke("stats", "--json"))
            self.assertEqual((result["tracks"], result["unreadable"]), (1, 0))
            self.assertEqual(result["issues"], [{"path": str(folder), "error": "access denied"}])
            self.assertEqual(json.loads(self.invoke("scan", "--json"))["summary"]["issues"], 1)
            self.assertEqual(
                json.loads(self.invoke("stats", "--no-recursive", "--json"))["issues"], []
            )


if __name__ == "__main__":
    unittest.main()
