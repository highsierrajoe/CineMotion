import json
import os
import sys
import unittest
from io import BytesIO
from unittest import mock
from urllib.error import HTTPError

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.client import CineMotionClient
from cinemotion.kling import GenerationCancelled


class CineMotionClientTests(unittest.TestCase):
    def _http_error(self, url, code, payload, reason="Bad Request"):
        body = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload).encode("utf-8")
        return HTTPError(url, code, reason, hdrs=None, fp=BytesIO(body))

    def test_backend_surfaces_json_error_field_on_http_400(self):
        client = CineMotionClient(backend_url="https://backend.test")
        error = self._http_error(
            "https://backend.test/api/generate-video",
            400,
            {"error": "audio mode 'off' is not supported by the current model", "code": 1201},
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(RuntimeError) as raised:
                client._backend("POST", "/api/generate-video", json_body={"prompt": "x"})
        self.assertEqual(
            str(raised.exception),
            "HTTP 400: audio mode 'off' is not supported by the current model",
        )

    def test_backend_surfaces_json_message_field_on_http_500(self):
        client = CineMotionClient(backend_url="https://backend.test")
        error = self._http_error(
            "https://backend.test/api/status/job-1",
            500,
            {"message": "Kling request failed"},
            reason="Internal Server Error",
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(RuntimeError) as raised:
                client._backend("GET", "/api/status/job-1")
        self.assertEqual(str(raised.exception), "HTTP 500: Kling request failed")

    def test_backend_falls_back_to_raw_body_when_json_is_missing(self):
        client = CineMotionClient(backend_url="https://backend.test")
        error = self._http_error(
            "https://backend.test/api/generate-video",
            400,
            b"upstream unavailable",
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(RuntimeError) as raised:
                client._backend("POST", "/api/generate-video", json_body={"prompt": "x"})
        self.assertEqual(str(raised.exception), "HTTP 400: upstream unavailable")

    def test_backend_that_is_not_running_is_explained(self):
        client = CineMotionClient(backend_url="http://localhost:3001")
        refused = urllib.error.URLError(ConnectionRefusedError(61, "Connection refused"))
        with mock.patch("urllib.request.urlopen", side_effect=refused):
            with self.assertRaisesRegex(RuntimeError, "server is not running.*node server.js"):
                client._backend("GET", "/health")

    def test_backend_poll_stops_when_cancel_requested(self):
        client = CineMotionClient(backend_url="https://backend.test")
        stop = {"value": False}
        polls = {"count": 0}

        def fake_backend(method, path, fields=None, files=None, json_body=None):
            if method == "POST":
                return {"jobId": "job-1"}
            polls["count"] += 1
            stop["value"] = True
            return {"status": "processing", "progress": 20}

        with mock.patch.object(client, "_backend", side_effect=fake_backend), mock.patch(
            "cinemotion.client.interruptible_sleep", side_effect=GenerationCancelled("Generation stopped")
        ):
            with self.assertRaises(GenerationCancelled):
                client._generate_via_backend(
                    "start.jpg", None, "camera", 5, "1080p", "pro", "kling-4.0",
                    "dolly-forward", "day-to-night", "summer-autumn", "single-frame",
                    "", "prompt", None, should_stop=lambda: stop["value"],
                )
        self.assertEqual(polls["count"], 1)

    def test_generate_raises_before_work_when_already_stopped(self):
        client = CineMotionClient(backend_url="https://backend.test")
        with self.assertRaises(GenerationCancelled):
            client.generate("start.jpg", should_stop=lambda: True)


if __name__ == "__main__":
    unittest.main()
