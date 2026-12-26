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


if __name__ == "__main__":
    unittest.main()
