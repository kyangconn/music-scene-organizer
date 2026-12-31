"""End-to-end analyzer commands against the tiny repository fixtures."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer import cli, organize, presets, tags  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures"


class CommandTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "音乐"
        self.root.mkdir()
        self.out = self.base / "output"
        self.config = self.base / "mso.yaml"
        self.config.write_text("{}", encoding="utf-8")
        for name in ("tagged.flac", "untagged.mp3"):
            shutil.copyfile(FIXTURES / name, self.root / name)

    def invoke(self, *args, expected=0):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(
                [
                    "organize",
                    "--root",
                    str(self.root),
                    "--out",
                    str(self.out),
                    "--config",
                    str(self.config),
                    *args,
                ]
            )
        self.assertEqual(code, expected, stderr.getvalue())
        return stdout.getvalue(), stderr.getvalue()

    def test_defaults_write_only_report_and_expose_parse_failures(self):
        (self.root / "bad.mp3").write_bytes(b"invalid")
        before = {path: path.read_bytes() for path in self.root.iterdir()}
        self.config = REPO / "config-example.yaml"
        output, _ = self.invoke("--json")
        result = json.loads(output)
        self.assertEqual(result["summary"]["calm_flow"], 1)
        self.assertEqual(result["summary"]["review"], 1)
        self.assertEqual(result["summary"]["unreadable"], 1)
        self.assertEqual(result["engine"], "tags")
        self.assertEqual(result["tracks"][1]["title"], "untagged")
        self.assertEqual(result["tracks"][1]["automatic"]["outcome"], "review")
        self.assertIn("bad.mp3", result["errors"][0]["path"])
        self.assertEqual(result["playlists"], [])
        self.assertEqual(list(self.out.iterdir()), [self.out / "needs-review.md"])
        self.assertIn("bad.mp3", Path(result["report"]).read_text("utf-8"))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})

    def test_share_summary_is_optional_and_separate(self):
        (self.root / "private-name.mp3").write_bytes(b"invalid")
        output, _ = self.invoke("--share-summary", "--json")
        path = Path(json.loads(output)["share_summary"])
        self.assertEqual(path, self.out / "share-summary.json")
        data = path.read_text("utf-8")
        self.assertNotIn("private-name", data)
        self.assertNotIn("音乐", data)
        self.assertNotIn("tagged", data)
        self.assertEqual(json.loads(data)["error_count"], 1)

    def test_yaml_directories_switches_and_cache(self):
        self.config.write_text(
            """
state: {enabled: true, path: state/cache.db}
export:
  m3u8: {enabled: true, output_dir: lists, path_mode: relative}
  xspf: {enabled: true, output_dir: xml, path_mode: absolute}
  pending_playlist: true
""",
            encoding="utf-8",
        )
        first, _ = self.invoke("--json")
        self.assertEqual(json.loads(first)["cache_hits"], 0)
        self.assertTrue((self.out / "state" / "cache.db").exists())
        m3u8 = self.out / "lists" / "review.m3u8"
        xspf = self.out / "xml" / "calm_flow.xspf"
        self.assertTrue(m3u8.read_text("utf-8").splitlines()[1].startswith(".."))
        self.assertEqual(
            ET.parse(xspf).findtext(".//{*}location"), (self.root / "tagged.flac").as_uri()
        )

        second, _ = self.invoke(
            "--no-xspf", "--no-pending-playlist", "--path-mode", "absolute", "--json"
        )
        result = json.loads(second)
        self.assertEqual(result["cache_hits"], 2)
        self.assertEqual(result["playlists"], [str(self.out / "lists" / "calm_flow.m3u8")])
        track = Path(result["playlists"][0]).read_text("utf-8").splitlines()[1]
        self.assertEqual(track, str(self.root / "tagged.flac"))
        uncached, _ = self.invoke("--no-state", "--json")
        self.assertEqual(json.loads(uncached)["cache_hits"], 0)

    def test_auto_weak_is_sorted_and_stdout_remains_json(self):
        def autosort(workspace, progress):
            entry = workspace.library.review[0]
            entry.decision = presets.Decision(presets.Outcome.PRESET, "bass_impact", 0.33)
            workspace.engine = "test-engine"
            workspace.audio = {
                entry.track.path: {
                    "weak": True,
                    "model": "fixture",
                    "scores": {"bass_impact": 0.33},
                    "metrics": {"pulse": 0.12},
                    "reason": "low | confidence\n<script>",
                }
            }
            progress(1, 1, "done")

        with patch("mso_analyzer.workspace.Workspace.autosort", autosort):
            output, errors = self.invoke("--auto", "--m3u8", "--pending-playlist", "--json")
        result = json.loads(output)
        self.assertIn("[1/1]", errors)
        self.assertEqual(result["engine"], "test-engine")
        self.assertEqual(result["weak_count"], 1)
        self.assertEqual(result["audio_hits"], 0)
        self.assertEqual(Path(result["html_report"]), self.out / "scenes.html")
        self.assertTrue(Path(result["html_report"]).is_file())
        self.assertEqual(result["summary"]["review"], 0)
        row = result["tracks"][1]
        self.assertEqual(row["source"], "auto")
        self.assertEqual(row["automatic"]["outcome"], "review")
        self.assertEqual(row["preset"], "bass_impact")
        self.assertTrue(row["weak"])
        self.assertEqual(row["audio"]["metrics"], {"pulse": 0.12})
        self.assertTrue((self.out / "mso-state.db").is_file())
        self.assertTrue((self.out / "playlists" / "bass_impact.m3u8").is_file())
        self.assertFalse((self.out / "playlists" / "review.m3u8").exists())
        report = (self.out / "scene-report.md").read_text("utf-8")
        for fragment in (
            "已归类",
            "test-engine",
            "pulse 0.120",
            r"low \| confidence &lt;script&gt;",
        ):
            self.assertIn(fragment, report)

    def test_configured_auto_can_be_disabled_and_does_not_enable_playlist_export(self):
        self.config.write_text("analyzer: {enabled: true, mode: local}", encoding="utf-8")
        with patch("mso_analyzer.workspace.Workspace.autosort") as sort:
            self.invoke("--no-state")
            sort.assert_called_once()
            sort.reset_mock()
            self.invoke("--no-auto")
            sort.assert_not_called()
        self.assertFalse((self.out / "mso-state.db").exists())
        self.assertFalse((self.out / "playlists").exists())

    def test_reject_unsafe_locations_before_any_writes(self):
        for config in (
            f"state: {{enabled: true, path: '{self.root.as_posix()}/db'}}",
            "export: {xspf: {enabled: true, output_dir: '../音乐'}}",
            f"roots: [{{path: '{self.out.as_posix()}'}}]",
        ):
            with self.subTest(config=config):
                self.config.write_text(config, encoding="utf-8")
                self.invoke("--state", expected=2)
                self.assertFalse(self.out.exists())
                self.assertEqual(len(list(self.root.iterdir())), 2)

    def test_cache_cannot_clobber_outputs(self):
        for path in (
            "needs-review.md",
            "scene-report.md",
            "scenes.html",
            "share-summary.json",
            "playlists",
            "playlists/calm_flow.m3u8",
            "playlists/review.xspf",
        ):
            with self.subTest(path=path):
                self.config.write_text(
                    f"state: {{enabled: true, path: '{path}'}}", encoding="utf-8"
                )
                _, error = self.invoke("--m3u8", "--xspf", expected=2)
                self.assertIn("state.path", error)
                self.assertFalse(self.out.exists())

    def test_failed_scan_does_not_empty_an_existing_playlist(self):
        self.invoke("--m3u8")
        path = self.out / "playlists" / "calm_flow.m3u8"
        original = path.read_bytes()
        broken = self.base / "broken"
        broken.mkdir()
        (broken / "error.flac").write_bytes(b"invalid")
        output, stderr = self.invoke("--root", str(broken), "--m3u8", "--json", expected=1)
        self.assertEqual(json.loads(output)["summary"]["unreadable"], 1)
        self.assertIn("歌单未更新", stderr)
        self.assertEqual(original, path.read_bytes())

    def test_normalize_destinations_before_mkdir(self):
        self.config.write_text(
            """
state: {enabled: true, path: "../音乐/new/../../data/cache.db"}
export:
  m3u8: {enabled: true, output_dir: "../音乐/new/../../lists"}
""",
            encoding="utf-8",
        )
        self.invoke()
        self.assertFalse((self.root / "new").exists())
        self.assertTrue((self.base / "lists" / "calm_flow.m3u8").is_file())
        self.assertTrue((self.base / "data" / "cache.db").is_file())

    def test_redirected_json_is_utf8_even_with_a_legacy_code_page(self):
        stdout = io.TextIOWrapper(io.BytesIO(), encoding="gbk")
        with stdout, redirect_stdout(stdout):
            code = cli.main(
                [
                    "organize",
                    "--root",
                    str(self.root),
                    "--out",
                    str(self.out),
                    "--config",
                    str(self.config),
                    "--json",
                ]
            )
            self.assertEqual(code, 0)
            result = json.loads(stdout.buffer.getvalue().decode("utf-8"))
            self.assertIn("音乐", result["tracks"][0]["path"])

    def test_reject_bad_configuration_without_tracebacks(self):
        cases = (
            ("export: {xspf: {enabld: true}}", "enabld"),
            ("export: {m3u8: {enabled: 'false'}}", "enabled"),
            ("export: {xspf: {path_mode: elsewhere}}", "path_mode"),
            ("export: {pending_playlist: true}", "pending_playlist"),
            ("state: {enabled: true, path: ''}", "state.path"),
            ("analyzer: {enabled: true, mode: http}", "HTTP"),
            ("sync: {enabled: true}", "sync.enabled"),
            ("classify: {auto_threshold: .nan}", "auto_threshold"),
            ("classify: {review_margin: 2}", "review_margin"),
            ("classify: []", "mapping"),
            ("[]", "mapping"),
        )
        for config, message in cases:
            with self.subTest(config=config):
                self.config.write_text(config, encoding="utf-8")
                stdout, stderr = self.invoke(expected=2)
                self.assertFalse(stdout)
                self.assertIn(message, stderr)
                self.assertNotIn("Traceback", stderr)
                self.assertFalse(self.out.exists())
        self.config = self.base / "missing.yaml"
        _, error = self.invoke(expected=2)
        self.assertIn("missing.yaml", error)

    def test_manual_and_rule_evidence_are_separate(self):
        track = tags.Track(path=self.root / "tagged.flac", genres=("Ambient",))
        library = organize.organize([track], overrides={track.path: "cosmic_drift"})
        row = cli.decision_dump(library)["tracks"][0]
        self.assertEqual(row["source"], "manual")
        self.assertEqual(row["preset"], "cosmic_drift")
        self.assertEqual(row["automatic"]["preset"], "calm_flow")


if __name__ == "__main__":
    unittest.main()
