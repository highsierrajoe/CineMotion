import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.client import CineMotionClient


class PreviewClientTests(unittest.TestCase):
    def test_backend_payload_includes_pause_for_preview(self):
        client = CineMotionClient(backend_url="https://backend.test")
        posted = {}

        def fake_backend(method, path, fields=None, files=None, json_body=None):
            if method == "POST":
                posted["fields"] = fields
                return {
                    "jobId": "job-preview",
                    "status": "processing",
                    "stage": 1,
                    "stageLabel": "Generating daytime camera move",
                    "progress": 8,
                }
            return {
                "status": "awaiting_preview",
                "previewReady": True,
                "startFrameUrl": "/api/moving-twilight/job-preview/preview/start",
                "endFrameUrl": "/api/moving-twilight/job-preview/preview/end",
                "progress": 64,
                "stageLabel": "Ready for review",
            }

        with mock.patch.object(client, "_backend", side_effect=fake_backend):
            result = client.generate(
                "start.jpg",
                feature="transition",
                transition="day-to-night",
                timelapse_motion="dolly-forward",
                pause_for_preview=True,
            )
        self.assertEqual(posted["fields"]["pauseForPreview"], "true")
        self.assertEqual(result["status"], "awaiting_preview")

    def test_continue_and_regenerate_hit_preview_endpoints(self):
        client = CineMotionClient(backend_url="https://backend.test")
        calls = []

        def fake_backend(method, path, fields=None, files=None, json_body=None):
            calls.append((method, path, json_body))
            if path.endswith("/continue"):
                return {"status": "processing", "jobId": "job-preview"}
            if path.endswith("/regenerate-end-frame"):
                return {"status": "awaiting_preview", "previewReady": True}
            return {"status": "completed", "videoUrl": "https://cdn/video.mp4", "progress": 100}

        with mock.patch.object(client, "_backend", side_effect=fake_backend):
            continued = client.continue_moving_twilight("job-preview")
            regenerated = client.regenerate_moving_twilight_end_frame("job-preview", "warmer lights")
        self.assertEqual(continued["videoUrl"], "https://cdn/video.mp4")
        self.assertEqual(regenerated["status"], "awaiting_preview")
        self.assertIn(("POST", "/api/moving-twilight/job-preview/continue", None), calls)
        self.assertIn(
            ("POST", "/api/moving-twilight/job-preview/regenerate-end-frame", {"customPrompt": "warmer lights"}),
            calls,
        )

    def test_save_data_uri_end_frame(self):
        client = CineMotionClient(backend_url="")
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "end.jpg")
            client.save_image_url("data:image/jpeg;base64,Zm9v", dest)
            with open(dest, "rb") as handle:
                self.assertEqual(handle.read(), b"foo")


if __name__ == "__main__":
    unittest.main()
