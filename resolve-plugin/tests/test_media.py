import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.kling import GenerationCancelled
from cinemotion.media import (
    allocate_clip_path,
    allocate_unique_path,
    clip_filename,
    find_ffmpeg,
    remux_video_only,
    sanitize_filename_part,
    save_downloaded_clip,
    source_image_stem,
)


def _write(path, data=b"mp4-bytes"):
    with open(path, "wb") as handle:
        handle.write(data)


def _leftover_temps(directory):
    return [
        name
        for name in os.listdir(directory)
        if name.startswith(".") and name.endswith(".tmp.mp4")
    ]


class FilenameTests(unittest.TestCase):
    def test_filename_includes_source_stem_feature_movement_and_timestamp(self):
        name = clip_filename(
            "camera",
            "dolly-forward",
            source_path="/Volumes/Media/DSC05560.JPG",
            timestamp="123345",
        )
        self.assertEqual(name, "DSC05560-camera-dolly-forward-123345.mp4")

    def test_filename_omits_stem_when_source_is_missing_or_generic(self):
        self.assertEqual(
            clip_filename("camera", "dolly-forward", timestamp="123345"),
            "camera-dolly-forward-123345.mp4",
        )
        self.assertEqual(
            clip_filename(
                "camera",
                "dolly-forward",
                source_path="/tmp/frames/before.png",
                timestamp="123345",
            ),
            "camera-dolly-forward-123345.mp4",
        )

    def test_sanitizes_and_truncates_source_stem(self):
        self.assertEqual(sanitize_filename_part("My Photo (1).jpg"), "My-Photo-1")
        long_name = "A" * 80 + ".png"
        stem = source_image_stem("/shots/" + long_name)
        self.assertEqual(len(stem), 48)
        self.assertTrue(stem.startswith("A"))
        name = clip_filename(
            "camera",
            "dolly-forward",
            source_path="/shots/Listing Photo #12!!.png",
            timestamp="010203",
        )
        self.assertEqual(name, "Listing-Photo-12-camera-dolly-forward-010203.mp4")
        self.assertNotIn("#", name)
        self.assertNotIn("!", name)

    def test_collision_appends_incrementing_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = allocate_clip_path(
                tmp, "camera", "dolly-forward", source_path="DSC05560.jpg", timestamp="123345"
            )
            _write(first)
            second = allocate_clip_path(
                tmp, "camera", "dolly-forward", source_path="DSC05560.jpg", timestamp="123345"
            )
            self.assertEqual(os.path.basename(first), "DSC05560-camera-dolly-forward-123345.mp4")
            self.assertEqual(os.path.basename(second), "DSC05560-camera-dolly-forward-123345-2.mp4")
            _write(second)
            third = allocate_unique_path(tmp, os.path.basename(first))
            self.assertEqual(os.path.basename(third), "DSC05560-camera-dolly-forward-123345-3.mp4")


class AtomicWriteTests(unittest.TestCase):
    def test_download_writes_temp_then_replaces_final_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "camera-dolly-forward-123345.mp4")
            seen = {}

            def download(tmp_path):
                seen["tmp"] = tmp_path
                self.assertNotEqual(tmp_path, dest)
                self.assertTrue(os.path.basename(tmp_path).startswith("."))
                self.assertIn(".tmp.mp4", os.path.basename(tmp_path))
                self.assertFalse(os.path.exists(dest))
                _write(tmp_path, b"raw-clip")

            saved = save_downloaded_clip(download, dest, remux=False)
            self.assertEqual(saved, dest)
            self.assertTrue(os.path.isfile(dest))
            with open(dest, "rb") as handle:
                self.assertEqual(handle.read(), b"raw-clip")
            self.assertFalse(os.path.exists(seen["tmp"]))
            self.assertEqual(_leftover_temps(tmp), [])

    def test_existing_final_file_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "camera-dolly-forward-123345.mp4")
            _write(dest, b"original-open-in-resolve")

            saved = save_downloaded_clip(lambda path: _write(path, b"new-clip"), dest, remux=False)
            self.assertEqual(os.path.basename(saved), "camera-dolly-forward-123345-2.mp4")
            with open(dest, "rb") as handle:
                self.assertEqual(handle.read(), b"original-open-in-resolve")
            with open(saved, "rb") as handle:
                self.assertEqual(handle.read(), b"new-clip")

    def test_cleans_temp_files_when_download_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "camera-dolly-forward-123345.mp4")

            def download(tmp_path):
                _write(tmp_path, b"partial")
                raise RuntimeError("network down")

            with self.assertRaisesRegex(RuntimeError, "network down"):
                save_downloaded_clip(download, dest, remux=False)
            self.assertFalse(os.path.exists(dest))
            self.assertEqual(_leftover_temps(tmp), [])
            self.assertEqual(os.listdir(tmp), [])

    def test_cleans_temp_files_when_cancelled_after_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "camera-dolly-forward-123345.mp4")
            stop = {"value": False}

            def download(tmp_path):
                _write(tmp_path, b"raw-clip")
                stop["value"] = True

            with self.assertRaises(GenerationCancelled):
                save_downloaded_clip(
                    download,
                    dest,
                    should_stop=lambda: stop["value"],
                    remux=False,
                )
            self.assertFalse(os.path.exists(dest))
            self.assertEqual(_leftover_temps(tmp), [])


class FfmpegRemuxTests(unittest.TestCase):
    def _make_clip_with_audio(self, path):
        command = [
            "ffmpeg",
            "-y",
            "-f", "lavfi", "-i", "color=c=red:s=64x64:d=0.2:r=10",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-shortest",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            path,
        ]
        subprocess.run(command, check=True, capture_output=True)

    def _stream_types(self, path):
        probe = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-show_entries", "stream=codec_type",
                "-of", "csv=p=0",
                path,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return [line.strip() for line in probe.stdout.splitlines() if line.strip()]

    def test_find_ffmpeg_uses_env_then_which_then_fallbacks(self):
        files = {"/custom/ffmpeg", "/opt/homebrew/bin/ffmpeg"}
        self.assertEqual(
            find_ffmpeg(
                environ={"FFMPEG_PATH": "/custom/ffmpeg"},
                which=lambda _name: "/usr/bin/ffmpeg",
                isfile=lambda path: path in files,
            ),
            "/custom/ffmpeg",
        )
        self.assertEqual(
            find_ffmpeg(
                environ={},
                which=lambda _name: "/from/path/ffmpeg",
                isfile=lambda _path: False,
            ),
            "/from/path/ffmpeg",
        )
        self.assertEqual(
            find_ffmpeg(
                environ={},
                which=lambda _name: None,
                isfile=lambda path: path == "/opt/homebrew/bin/ffmpeg",
            ),
            "/opt/homebrew/bin/ffmpeg",
        )
        self.assertIsNone(
            find_ffmpeg(environ={}, which=lambda _name: None, isfile=lambda _path: False)
        )

    def test_remux_strips_audio_track(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "raw.mp4")
            dest = os.path.join(tmp, "clean.mp4")
            self._make_clip_with_audio(src)
            self.assertIn("audio", self._stream_types(src))
            self.assertTrue(remux_video_only(src, dest))
            types = self._stream_types(dest)
            self.assertIn("video", types)
            self.assertNotIn("audio", types)

    def test_save_downloaded_clip_strips_audio_before_final_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "DSC05560-camera-dolly-forward-123345.mp4")
            raw_holder = {}

            def download(tmp_path):
                raw_holder["path"] = tmp_path
                self._make_clip_with_audio(tmp_path)

            saved = save_downloaded_clip(download, dest)
            self.assertEqual(saved, dest)
            self.assertFalse(os.path.exists(raw_holder["path"]))
            types = self._stream_types(saved)
            self.assertIn("video", types)
            self.assertNotIn("audio", types)
            self.assertEqual(_leftover_temps(tmp), [])

    def test_missing_ffmpeg_falls_back_to_original_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "raw.mp4")
            dest = os.path.join(tmp, "clean.mp4")
            _write(src, b"original-bytes")
            warnings = []
            with mock.patch("cinemotion.media.find_ffmpeg", return_value=None):
                ok = remux_video_only(src, dest, log=warnings.append)
            self.assertFalse(ok)
            self.assertFalse(os.path.exists(dest))
            self.assertTrue(any("ffmpeg was not found" in message for message in warnings))

            final = os.path.join(tmp, "camera-dolly-forward-123345.mp4")
            saved = save_downloaded_clip(
                lambda path: _write(path, b"original-bytes"),
                final,
                remux_fn=lambda *_args, **_kwargs: False,
            )
            with open(saved, "rb") as handle:
                self.assertEqual(handle.read(), b"original-bytes")

    def test_ffmpeg_failure_or_empty_output_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "raw.mp4")
            dest = os.path.join(tmp, "clean.mp4")
            _write(src, b"original-bytes")
            warnings = []

            def failing_runner(_command):
                return SimpleNamespace(returncode=1, stderr="decode error")

            self.assertFalse(
                remux_video_only(
                    src,
                    dest,
                    ffmpeg_path="/usr/bin/ffmpeg",
                    runner=failing_runner,
                    log=warnings.append,
                )
            )
            self.assertTrue(any("ffmpeg audio strip failed" in message for message in warnings))

            def empty_runner(command):
                _write(command[-1], b"")
                return SimpleNamespace(returncode=0, stderr="")

            self.assertFalse(
                remux_video_only(
                    src,
                    dest,
                    ffmpeg_path="/usr/bin/ffmpeg",
                    runner=empty_runner,
                    log=warnings.append,
                )
            )
            self.assertFalse(os.path.exists(dest))

            final = os.path.join(tmp, "camera-dolly-forward-123345.mp4")

            def remux_fail(src_path, dest_path, log=None):
                return remux_video_only(
                    src_path,
                    dest_path,
                    ffmpeg_path="/usr/bin/ffmpeg",
                    runner=failing_runner,
                    log=log,
                )

            saved = save_downloaded_clip(
                lambda path: _write(path, b"original-bytes"),
                final,
                remux_fn=remux_fail,
                log=warnings.append,
            )
            with open(saved, "rb") as handle:
                self.assertEqual(handle.read(), b"original-bytes")
            self.assertEqual(_leftover_temps(tmp), [])


if __name__ == "__main__":
    unittest.main()
