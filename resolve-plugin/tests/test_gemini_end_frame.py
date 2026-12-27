import base64
import json
import os
import sys
import tempfile
import unittest
from io import BytesIO
from unittest import mock
from urllib.error import HTTPError

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.client import CineMotionClient
from cinemotion.end_frame import generate_end_frame, resolve_end_frame_provider
from cinemotion.gemini import (
    GeminiClient,
    GeminiError,
    closest_gemini_aspect_ratio,
    extract_inline_image,
    image_dimensions,
)
from cinemotion.kling import KlingClient, KlingError


TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
TINY_PNG_B64 = base64.b64encode(TINY_PNG).decode("ascii")


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def read(self):
        if isinstance(self.payload, (bytes, bytearray)):
            return self.payload
        return json.dumps(self.payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class GeminiClientTests(unittest.TestCase):
    def test_edit_image_sends_generate_content_request_and_parses_inline_image(self):
        calls = []

        def opener(request, timeout=180):
            calls.append({
                "url": request.full_url,
                "headers": request.headers,
                "body": json.loads(request.data.decode()),
            })
            return FakeResponse({
                "candidates": [{
                    "content": {
                        "parts": [
                            {"text": "Converted to twilight."},
                            {"inlineData": {"mimeType": "image/png", "data": TINY_PNG_B64}},
                        ]
                    }
                }]
            })

        client = GeminiClient(
            api_key="gemini-secret",
            model="gemini-nano-banana-2.1",
            base_url="https://generativelanguage.googleapis.com/v1",
            opener=opener,
        )
        result = client.edit_image(TINY_PNG_B64, "Convert to twilight", width=1920, height=1080)
        self.assertTrue(calls[0]["url"].endswith("/models/gemini-nano-banana-2.1:generateContent"))
        self.assertEqual(calls[0]["headers"].get("X-goog-api-key") or calls[0]["headers"].get("x-goog-api-key"), "gemini-secret")
        self.assertEqual(calls[0]["body"]["contents"][0]["parts"][1]["inlineData"]["data"], TINY_PNG_B64)
        self.assertEqual(calls[0]["body"]["generationConfig"]["imageConfig"]["aspectRatio"], "16:9")
        self.assertIn("architecture", calls[0]["body"]["contents"][0]["parts"][0]["text"])
        self.assertEqual(result["base64"], TINY_PNG_B64)
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(image_dimensions(TINY_PNG), (1, 1))

    def test_parses_snake_case_inline_data(self):
        image = extract_inline_image({
            "candidates": [{"content": {"parts": [{"inline_data": {"mime_type": "image/jpeg", "data": "xyz"}}]}}],
        })
        self.assertEqual(image["base64"], "xyz")
        self.assertEqual(image["mediaType"], "image/jpeg")

    def test_maps_aspect_ratio(self):
        self.assertEqual(closest_gemini_aspect_ratio(1920, 1080), "16:9")
        self.assertEqual(closest_gemini_aspect_ratio(1200, 800), "3:2")

    def test_surfaces_invalid_key_billing_and_quota_errors(self):
        cases = [
            (400, {"error": {"message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}, "API key is invalid"),
            (403, {"error": {"message": "Billing has not been enabled for this project.", "status": "PERMISSION_DENIED"}}, "billing or permission"),
            (429, {"error": {"message": "Quota exceeded for quota metric.", "status": "RESOURCE_EXHAUSTED"}}, "quota or rate limit"),
        ]
        for status, payload, expected in cases:
            def opener(request, timeout=180, payload=payload, status=status):
                raise HTTPError(request.full_url, status, "error", hdrs=None, fp=BytesIO(json.dumps(payload).encode()))

            client = GeminiClient(api_key="bad", model="gemini-nano-banana-2.1", base_url="https://example.test", opener=opener)
            with self.assertRaises(GeminiError) as raised:
                client.edit_image(TINY_PNG_B64, "night")
            self.assertIn(expected, str(raised.exception))
            self.assertEqual(raised.exception.status, status)

    def test_missing_gemini_key_raises(self):
        client = GeminiClient(api_key="", model="gemini-nano-banana-2.1")
        with self.assertRaises(GeminiError) as raised:
            client.edit_image(TINY_PNG_B64, "night")
        self.assertIn("GEMINI_API_KEY is not configured", str(raised.exception))


class EndFrameProviderTests(unittest.TestCase):
    def test_auto_prefers_gemini_when_key_is_set(self):
        self.assertEqual(resolve_end_frame_provider("auto", "g-key"), "gemini")
        self.assertEqual(resolve_end_frame_provider("auto", ""), "kling")
        self.assertEqual(resolve_end_frame_provider("gemini", ""), "gemini")
        self.assertEqual(resolve_end_frame_provider("kling", "g-key"), "kling")

    def test_explicit_gemini_without_key_errors(self):
        previous = os.environ.get("END_FRAME_PROVIDER")
        os.environ["END_FRAME_PROVIDER"] = "gemini"
        try:
            gemini = GeminiClient(api_key="", model="gemini-nano-banana-2.1")
            kling = KlingClient(api_key="kling", base_url="https://example.test")
            with self.assertRaises(GeminiError) as raised:
                generate_end_frame(TINY_PNG_B64, "night", kling=kling, gemini=gemini)
            self.assertIn("GEMINI_API_KEY is not configured", str(raised.exception))
        finally:
            if previous is None:
                os.environ.pop("END_FRAME_PROVIDER", None)
            else:
                os.environ["END_FRAME_PROVIDER"] = previous

    def test_explicit_kling_without_credentials_errors(self):
        previous = os.environ.get("END_FRAME_PROVIDER")
        os.environ["END_FRAME_PROVIDER"] = "kling"
        try:
            gemini = GeminiClient(api_key="g-key", model="gemini-nano-banana-2.1")
            kling = KlingClient(api_key="", access_key="", secret_key="", base_url="https://example.test")
            with self.assertRaises(KlingError) as raised:
                generate_end_frame(TINY_PNG_B64, "night", kling=kling, gemini=gemini)
            self.assertIn("Kling credentials missing", str(raised.exception))
        finally:
            if previous is None:
                os.environ.pop("END_FRAME_PROVIDER", None)
            else:
                os.environ["END_FRAME_PROVIDER"] = previous

    def test_auto_falls_back_to_kling_without_gemini_key(self):
        previous_provider = os.environ.get("END_FRAME_PROVIDER")
        previous_key = os.environ.get("GEMINI_API_KEY")
        os.environ["END_FRAME_PROVIDER"] = "auto"
        os.environ.pop("GEMINI_API_KEY", None)
        calls = []

        def opener(request, timeout=60):
            calls.append(request.full_url)
            if request.full_url.endswith("/image-generation/kling-4.0"):
                return FakeResponse({"code": 0, "data": {"id": "img-1", "status": "submitted"}})
            return FakeResponse({
                "code": 0,
                "data": [{"id": "img-1", "status": "succeeded", "outputs": [{"type": "image", "url": "https://cdn/end.jpg"}]}],
            })

        try:
            kling = KlingClient(api_key="kling", base_url="https://example.test", opener=opener)
            gemini = GeminiClient(api_key="", model="gemini-nano-banana-2.1")
            result = generate_end_frame(TINY_PNG_B64, "night", kling=kling, gemini=gemini)
        finally:
            if previous_provider is None:
                os.environ.pop("END_FRAME_PROVIDER", None)
            else:
                os.environ["END_FRAME_PROVIDER"] = previous_provider
            if previous_key is None:
                os.environ.pop("GEMINI_API_KEY", None)
            else:
                os.environ["GEMINI_API_KEY"] = previous_key

        self.assertEqual(result["provider"], "kling")
        self.assertEqual(result["imageUrl"], "https://cdn/end.jpg")
        self.assertTrue(any(url.endswith("/image-generation/kling-4.0") for url in calls))

    def test_direct_client_uses_gemini_bytes_for_generated_end_frame(self):
        previous_provider = os.environ.get("END_FRAME_PROVIDER")
        os.environ["END_FRAME_PROVIDER"] = "gemini"
        gemini_calls = []
        kling_calls = []

        def gemini_opener(request, timeout=180):
            gemini_calls.append(request.full_url)
            return FakeResponse({
                "candidates": [{
                    "content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": TINY_PNG_B64}}]}
                }]
            })

        def kling_opener(request, timeout=60):
            kling_calls.append((request.full_url, json.loads(request.data.decode()) if request.data else None))
            if "/image-to-video/" in request.full_url:
                return FakeResponse({"code": 0, "data": {"id": "vid-1", "status": "submitted"}})
            return FakeResponse({
                "code": 0,
                "data": [{"id": "vid-1", "status": "succeeded", "outputs": [{"type": "video", "url": "https://cdn/video.mp4"}]}],
            })

        start = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        start.write(TINY_PNG)
        start.close()
        previous_backend = os.environ.pop("CINEMOTION_API_URL", None)
        try:
            client = CineMotionClient(
                backend_url="",
                kling=KlingClient(api_key="kling", base_url="https://example.test", opener=kling_opener),
                gemini=GeminiClient(api_key="g-key", model="gemini-nano-banana-2.1", base_url="https://example.test", opener=gemini_opener),
            )
            with mock.patch("cinemotion.kling.interruptible_sleep", return_value=None), mock.patch(
                "cinemotion.client.interruptible_sleep", return_value=None
            ):
                result = client._generate_via_kling(
                    start.name, None, "transition", 5, "1080p", "kling-4.0",
                    "dolly-forward", "day-to-night", "summer-autumn", "generated-end-frame",
                    "", "day to night", None,
                )
        finally:
            os.unlink(start.name)
            end_tmp = start.name + ".end.jpg"
            if os.path.exists(end_tmp):
                os.unlink(end_tmp)
            if previous_provider is None:
                os.environ.pop("END_FRAME_PROVIDER", None)
            else:
                os.environ["END_FRAME_PROVIDER"] = previous_provider
            if previous_backend is None:
                os.environ.pop("CINEMOTION_API_URL", None)
            else:
                os.environ["CINEMOTION_API_URL"] = previous_backend

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["endFrameProvider"], "gemini")
        self.assertTrue(gemini_calls)
        self.assertTrue(any("/image-to-video/" in url for url, _body in kling_calls))
        self.assertFalse(any("/image-generation/" in url for url, _body in kling_calls))
        video_body = next(body for url, body in kling_calls if "/image-to-video/" in url)
        types = [item["type"] for item in video_body["contents"]]
        self.assertEqual(types, ["prompt", "first_frame", "last_frame"])

    def test_backend_generate_reports_end_frame_provider(self):
        client = CineMotionClient(backend_url="https://backend.test")
        progress = []

        def fake_backend(method, path, fields=None, files=None, json_body=None):
            if method == "POST":
                return {"jobId": "job-1", "endFrameProvider": "gemini"}
            return {"status": "completed", "videoUrl": "https://cdn/video.mp4", "progress": 100}

        with mock.patch.object(client, "_backend", side_effect=fake_backend):
            result = client._generate_via_backend(
                "start.jpg", None, "transition", 5, "1080p", "pro", "kling-4.0",
                "dolly-forward", "day-to-night", "summer-autumn", "generated-end-frame",
                "", "prompt", progress.append,
            )
        self.assertEqual(result["endFrameProvider"], "gemini")
        self.assertTrue(any(item.get("endFrameProvider") == "gemini" for item in progress))


if __name__ == "__main__":
    unittest.main()
