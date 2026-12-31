"""Synthetic test signals only. No music library, model or network access."""

from __future__ import annotations

import importlib.util
import io
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mso_analyzer.wrapped import payload_offset

if importlib.util.find_spec("numpy"):
    import numpy as np

    from mso_analyzer import acoustics
else:
    acoustics = None


class WrappedTest(unittest.TestCase):
    def test_only_accepts_ftyp_at_the_end_of_a_valid_tag(self) -> None:
        ftyp = b"\0\0\0\x10ftypM4A \0\0\0\0"
        header = b"ID3\x03\0\0\0\0\x01\0"  # synchsafe 128
        tag = header + bytes(128)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input.mp3"
            for data in (
                ftyp,
                tag + b"\xff\xfb",
                header + ftyp + bytes(128),
                tag + ftyp[:12],
                tag + b"\0\0\x01\0" + ftyp[4:],
                b"ID3\x03\0\0\0\0\0\x80" + bytes(128) + ftyp,
            ):
                path.write_bytes(data)
                self.assertEqual(payload_offset(path), 0)
            path.write_bytes(tag + ftyp)
            self.assertEqual(payload_offset(path), len(tag))
            tag4 = b"ID3\x04\0\x10\0\0\x01\0" + bytes(128) + b"3DI\x04\0\x10\0\0\x01\0"
            path.write_bytes(tag4 + ftyp)
            self.assertEqual(payload_offset(path), len(tag4))


@unittest.skipIf(acoustics is None, "requires numpy")
class AcousticsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.t = np.arange(99200) / 16000

    def tone(self, hz: float) -> np.ndarray:
        return np.sin(2 * np.pi * hz * self.t).astype("<f4")

    def test_low_drone_is_not_impact(self) -> None:
        low = self.tone(60)
        drone = acoustics.measure(low)
        bursts = acoustics.measure(low * np.exp(-(self.t % 0.5) * 22))
        self.assertGreater(drone["low_share"], 0.95)
        for metric in ("drive", "motion", "pulse", "bass"):
            self.assertLess(drone[metric], 0.1)
            self.assertGreater(bursts[metric], 0.6)

    def test_irregular_noise_bursts_still_register(self) -> None:
        rng = np.random.default_rng(123)
        noise = rng.normal(size=self.t.size)
        envelope = np.zeros_like(self.t)
        for pos in np.arange(0.1, 6, 0.3) + rng.uniform(-0.095, 0.095, size=20):
            envelope += np.exp(-np.maximum(self.t - pos, 0) * 22) * (self.t > pos)
        bursts = acoustics.measure(noise * envelope)
        steady = acoustics.measure(noise)
        self.assertGreater(bursts["drive"], 0.6)
        self.assertGreater(bursts["drive"], steady["drive"] + 0.4)
        self.assertLess(bursts["pulse"], 0.5)
        self.assertLess(bursts["bass"], 0.1)

    def test_gain_invariance_and_brightness(self) -> None:
        signal = self.tone(100) * np.exp(-(self.t % 0.25) * 22)
        low = acoustics.measure(signal)
        quiet = acoustics.measure(signal / 20)
        high = acoustics.measure(self.tone(4000))
        self.assertGreater(high["brightness"], low["brightness"] + 0.6)
        for name, value in low.items():
            self.assertTrue(math.isfinite(value) and 0 <= value <= 1)
            self.assertAlmostEqual(quiet[name], value, places=5)

    def test_silence_dc_and_invalid_samples(self) -> None:
        for signal in (np.zeros(16000), np.ones(16000), np.ones(10), np.full(16000, np.nan)):
            with self.assertRaisesRegex(ValueError, "Silent or insufficient"):
                acoustics.measure(signal)

    def test_missing_duration_is_optional(self) -> None:
        with patch.object(subprocess, "run", side_effect=FileNotFoundError("ffmpeg")):
            self.assertEqual(acoustics._duration(Path("local.wav")), 0)

    def test_timeout_and_local_inputs(self) -> None:
        timeout = subprocess.TimeoutExpired("ffmpeg", 30)
        with (
            patch.object(acoustics, "ffmpeg", return_value="bundled.exe"),
            patch.object(subprocess, "run", side_effect=timeout) as run,
        ):
            with self.assertRaisesRegex(ValueError, "timed out"):
                acoustics.decode(Path(__file__), 120)
            command = run.call_args.args[0]
            self.assertEqual(command[0], "bundled.exe")
            self.assertEqual(command.count("-i"), 3)
            self.assertEqual(command.count("-protocol_whitelist"), 3)
            self.assertEqual(command.count("file"), 3)
            self.assertGreater(run.call_args.kwargs["timeout"], 30)

    @staticmethod
    def save(path: Path, signal: np.ndarray) -> None:
        with wave.open(str(path), "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", ""))
            stream.writeframes((signal * 10000).astype("<i2").tobytes())

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires local ffmpeg")
    def test_windows_and_read_only_decode(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "测试 #1.wav"
            self.save(path, np.tile(self.tone(440), 10))
            original = path.read_bytes()
            windows = acoustics.decode(path, 62)
            self.assertEqual([len(x) for x in windows], [99200] * 3)
            self.assertTrue(all(x.ndim == 1 and x.dtype == np.float32 for x in windows))
            self.assertEqual(list(path.parent.iterdir()), [path])
            self.assertEqual(path.read_bytes(), original)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires local ffmpeg")
    def test_extra_windows_use_six_distinct_seeks_in_one_process(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "diagnostic.wav"
            # Each slice of deterministic noise identifies its exact sample offset.
            signal = np.random.default_rng(6).integers(-5000, 5000, size=100 * 16000, dtype="<i2")
            with wave.open(str(path), "wb") as stream:
                stream.setparams((1, 2, 16000, 0, "NONE", ""))
                stream.writeframes(signal.tobytes())
            for duration, starts in (
                (65, [3.08, 16.4, 22.9, 35.9, 42.4, 55.72]),
                (100, [6.9, 26.9, 36.9, 56.9, 66.9, 86.9]),
            ):
                with patch.object(subprocess, "run", wraps=subprocess.run) as run:
                    windows = acoustics.decode(path, duration, positions=acoustics.EXTRA_POSITIONS)
                    self.assertEqual(run.call_count, 1)
                self.assertEqual(len(windows), 6)
                for result, start in zip(windows, starts, strict=True):
                    index = round(16000 * start)
                    np.testing.assert_array_equal(result, signal[index : index + 99200] / 32768.0)
                combined = sorted(starts + acoustics._starts(duration, (0.2, 0.5, 0.8)))
                self.assertGreaterEqual(min(np.diff(combined)), 6.2 - 1e-6)

    def test_invalid_positions(self) -> None:
        for positions in ((), (-0.1,), (1.1,), (math.nan,)):
            with self.assertRaisesRegex(ValueError, "position"):
                acoustics.decode(Path(__file__), 80, positions=positions)

    def test_full_pass_rejects_invalid_durations_before_launch(self) -> None:
        with patch.object(subprocess, "run") as run:
            for duration in (0, -1, math.nan, math.inf, 1200.001):
                with self.assertRaisesRegex(ValueError, "duration"):
                    acoustics.decode_full(Path(__file__), duration)
            run.assert_not_called()

    def test_full_pass_is_bounded_and_rejects_truncation(self) -> None:
        output = subprocess.CompletedProcess([], 0, stdout=self.tone(440).tobytes(), stderr=b"")
        with (
            patch.object(acoustics, "ffmpeg", return_value="bundled.exe"),
            patch.object(subprocess, "run", return_value=output) as run,
        ):
            indices = []
            for duration in (6.7, 721, 1200):
                with self.assertRaisesRegex(ValueError, "Incomplete decode"):
                    acoustics.decode_full(Path(__file__), duration, indices=indices)
            self.assertEqual(indices, [])
            command = run.call_args.args[0]
            limits = [float(command[i + 1]) for i, arg in enumerate(command) if arg == "-t"]
            self.assertEqual(limits, [1200, 1200])
            self.assertEqual(command[command.index("-protocol_whitelist") + 1], "file")
            self.assertEqual(command[-1], "pipe:1")
            self.assertGreater(run.call_args.kwargs["timeout"], 30)

    def test_full_pass_timeout_and_silence_leave_indices_untouched(self) -> None:
        silent = subprocess.CompletedProcess([], 0, stdout=bytes(16000 * 4), stderr=b"")
        timeout = subprocess.TimeoutExpired("ffmpeg", 180)
        indices = [9]
        with (
            patch.object(acoustics, "ffmpeg", return_value="bundled.exe"),
            patch.object(subprocess, "run", side_effect=[timeout, silent]),
        ):
            with self.assertRaisesRegex(ValueError, "timed out"):
                acoustics.decode_full(Path(__file__), 800, indices=indices)
            with self.assertRaisesRegex(ValueError, "Silent"):
                acoustics.decode_full(Path(__file__), 1, indices=indices)
            self.assertEqual(indices, [9])

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires local ffmpeg")
    def test_full_pass_keeps_chronology_and_partial_tail_after_silence(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.wav"
            head = self.tone(440)
            tail = self.tone(880)[:16000]
            self.save(path, np.concatenate([head, np.zeros_like(head), tail]))
            indices = []
            windows = acoustics.decode_full(path, 13.4, indices=indices)
            self.assertEqual(indices, [0, 2])
            self.assertEqual([i * acoustics.WINDOW_SECONDS for i in indices], [0, 12.4])
            self.assertEqual([len(x) for x in windows], [99200, 16000])
            self.assertIs(windows[0].base, windows[1].base)
            for actual, expected in zip(windows, [head, tail], strict=True):
                self.assertEqual(actual.dtype, np.float32)
                np.testing.assert_allclose(actual, (expected * 10000).astype("<i2") / 32768.0)
            self.assertEqual(list(path.parent.iterdir()), [path])

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires local ffmpeg")
    def test_indices_preserve_positions_after_skipping_silent_sections(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "silence.wav"
            signal = np.zeros(100 * 16000)
            for start in (26.9, 56.9, 86.9):
                index = round(16000 * start)
                signal[index : index + 99200] = self.tone(440)
            self.save(path, signal)
            indices = []
            windows = acoustics.decode(
                path, 100, positions=acoustics.EXTRA_POSITIONS, indices=indices
            )
            self.assertEqual(len(windows), 3)
            self.assertEqual(indices, [1, 3, 5])
            failed = []
            with self.assertRaisesRegex(ValueError, "Silent"):
                acoustics.decode(path, 100, indices=failed)
            self.assertEqual(failed, [])

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires local ffmpeg")
    def test_m4a_mislabeled_mp3_with_external_id3_prefix(self) -> None:
        from mutagen.id3 import ID3, TIT2

        from mso_analyzer import tags

        with tempfile.TemporaryDirectory() as folder:
            wav = Path(folder) / "tone.wav"
            clean = Path(folder) / "tone.m4a"
            path = Path(folder) / "测试, wrapped & nested.mp3"
            self.save(wav, np.tile(self.tone(440), 5))
            subprocess.run(
                [
                    acoustics.ffmpeg(),
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(wav),
                    "-c:a",
                    "aac",
                    "-movflags",
                    "+faststart",
                    str(clean),
                ],
                check=True,
                timeout=15,
                creationflags=acoustics._NO_WINDOW,
            )
            # Real-world files have large ID3 artwork ahead of the ftyp box.
            prefix = io.BytesIO()
            tag = ID3()
            tag.add(TIT2(encoding=3, text=["Diagnostic"]))
            tag.save(prefix, v2_version=3, padding=lambda _: 524288)
            original = prefix.getvalue() + clean.read_bytes()
            path.write_bytes(original)
            offset = payload_offset(path)
            self.assertEqual(offset, len(prefix.getvalue()))
            self.assertAlmostEqual(acoustics._duration(path, offset), 31, delta=0.1)
            track = tags.read(path)
            self.assertEqual(track.title, "Diagnostic")
            self.assertAlmostEqual(track.duration, 31, delta=0.1)
            expected = acoustics.decode(clean, 0)
            indices = []
            windows = acoustics.decode(path, 0, indices=indices)
            self.assertEqual(indices, [0, 1, 2])
            self.assertEqual(len(windows), 3)
            for actual, reference in zip(windows, expected, strict=True):
                np.testing.assert_allclose(actual, reference, atol=1e-6)
            full = acoustics.decode_full(path, track.duration)
            self.assertAlmostEqual(sum(map(len, full)) / 16000, 31, delta=0.1)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(set(path.parent.iterdir()), {wav, clean, path})

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires local ffmpeg")
    def test_omit_silent_sections_and_handle_unknown_length(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "audio.wav"
            self.save(path, np.pad(self.tone(440), (44 * 16000, 10 * 16000)))
            self.assertEqual(len(acoustics.decode(path, 60.2)), 1)
            self.assertEqual(len(acoustics.decode(path, 0)), 1)
            self.save(path, self.tone(440)[:16000])
            with patch.object(acoustics, "_duration", return_value=0):
                windows = acoustics.decode(path, 0)
                self.assertEqual([len(x) for x in windows], [16000])

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires local ffmpeg")
    def test_silent_and_invalid_audio(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "unreadable.wav"
            self.save(path, np.zeros(16000))
            with self.assertRaisesRegex(ValueError, "Silent"):
                acoustics.decode(path, 1)
            path.write_bytes(b"not audio")
            with self.assertRaisesRegex(ValueError, "Cannot decode"):
                acoustics.decode(path, 1)


if __name__ == "__main__":
    unittest.main()
