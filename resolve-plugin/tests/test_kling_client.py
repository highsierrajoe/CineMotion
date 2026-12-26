import json
import os
import sys
import unittest
from io import BytesIO

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.kling import (
    GenerationCancelled,
    KlingClient,
    KlingError,
    encode_jwt,
    interruptible_sleep,
    normalize_resolution,
)
from cinemotion.prompts import build_prompt, camera_prompt, transition_prompt, timelapse_prompt


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def read(self):
        return json.dumps(self.payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class KlingClientTests(unittest.TestCase):
    def test_jwt_has_three_parts(self):
        token = encode_jwt("ak", "sk", now=1700000000)
        self.assertEqual(len(token.split(".")), 3)

    def test_create_image_to_video_sends_first_and_last_frame(self):
        calls = []

        def opener(request, timeout=60):
            body = json.loads(request.data.decode())
            calls.append((request.full_url, body, request.headers))
            return FakeResponse({"code": 0, "data": {"id": "abc", "status": "submitted"}})

        client = KlingClient(api_key="secret", base_url="https://example.test", opener=opener)
        task_id = client.create_image_to_video("startb64", "day to night", duration=10, resolution="1080p", end_image="endb64")
        self.assertEqual(task_id, "abc")
        self.assertTrue(calls[0][0].endswith("/image-to-video/kling-4.0"))
        types = [item["type"] for item in calls[0][1]["contents"]]
        self.assertEqual(types, ["prompt", "first_frame", "last_frame"])
        self.assertEqual(calls[0][1]["settings"]["duration"], 10)
        self.assertEqual(calls[0][1]["settings"]["resolution"], "1080p")
        self.assertNotIn("audio", calls[0][1]["settings"])

    def test_camera_move_stays_on_flagship_model_by_default(self):
        calls = []
        previous = os.environ.get("KLING_CAMERA_CONTROL")
        os.environ.pop("KLING_CAMERA_CONTROL", None)

        def opener(request, timeout=60):
            body = json.loads(request.data.decode())
            calls.append((request.full_url, body))
            return FakeResponse({"code": 0, "data": {"id": "flagship-1", "status": "submitted"}})

        try:
            client = KlingClient(api_key="secret", base_url="https://example.test", opener=opener, model="kling-4.0")
            task_id = client.create_image_to_video(
                "startb64", "slider left", duration=5, resolution="1080p",
                feature="camera", movement="dolly-left", model="kling-4.0",
            )
        finally:
            if previous is None:
                os.environ.pop("KLING_CAMERA_CONTROL", None)
            else:
                os.environ["KLING_CAMERA_CONTROL"] = previous

        self.assertEqual(task_id, "flagship-1")
        self.assertTrue(calls[0][0].endswith("/image-to-video/kling-4.0"))
        self.assertNotIn("camera_control", calls[0][1])
        self.assertEqual(calls[0][1]["settings"]["resolution"], "1080p")
        self.assertNotIn("audio", calls[0][1]["settings"])

    def test_480p_draft_mode_for_kling_45_preview(self):
        calls = []

        def opener(request, timeout=60):
            body = json.loads(request.data.decode())
            calls.append((request.full_url, body))
            return FakeResponse({"code": 0, "data": {"id": "draft-1", "status": "submitted"}})

        client = KlingClient(api_key="secret", base_url="https://example.test", opener=opener)
        task_id = client.create_image_to_video(
            "startb64", "slow dolly in", duration=5, resolution="480p",
            feature="camera", movement="dolly-forward", model="kling-4.5-preview",
        )
        self.assertEqual(task_id, "draft-1")
        self.assertTrue(calls[0][0].endswith("/image-to-video/kling-4.5-preview"))
        self.assertEqual(calls[0][1]["settings"]["resolution"], "480p")
        self.assertEqual(normalize_resolution("kling-4.0-flash", "1080p"), "720p")
        self.assertEqual(normalize_resolution("kling-4.5-preview", "720p"), "480p")

    def test_camera_move_uses_structured_camera_control(self):
        calls = []

        def opener(request, timeout=60):
            body = json.loads(request.data.decode())
            calls.append((request.full_url, body))
            return FakeResponse({"code": 0, "data": {"task_id": "cam-1", "task_status": "submitted"}})

        previous = os.environ.get("KLING_CAMERA_CONTROL")
        os.environ["KLING_CAMERA_CONTROL"] = "auto"
        client = KlingClient(api_key="secret", base_url="https://example.test", opener=opener)
        try:
            task_id = client.create_image_to_video(
                "startb64", "slider left", duration=5, resolution="1080p",
                feature="camera", movement="dolly-left",
            )
        finally:
            if previous is None:
                os.environ.pop("KLING_CAMERA_CONTROL", None)
            else:
                os.environ["KLING_CAMERA_CONTROL"] = previous
        self.assertEqual(task_id, "cam-1")
        self.assertTrue(calls[0][0].endswith("/v1/videos/image2video"))
        self.assertEqual(calls[0][1]["model_name"], "kling-v3")
        self.assertEqual(calls[0][1]["camera_control"]["config"]["horizontal"], -4)
        self.assertIn("warped walls", calls[0][1]["negative_prompt"])

    def test_get_task_maps_success(self):
        def opener(request, timeout=60):
            return FakeResponse({
                "code": 0,
                "data": [{"id": "abc", "status": "succeeded", "outputs": [{"type": "video", "url": "https://cdn/video.mp4"}]}],
            })

        client = KlingClient(api_key="secret", base_url="https://example.test", opener=opener)
        task = client.get_task("abc")
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["videoUrl"], "https://cdn/video.mp4")

    def test_missing_credentials_raise(self):
        client = KlingClient(api_key="", access_key="", secret_key="", base_url="https://example.test")
        with self.assertRaises(KlingError):
            client.create_image_to_video("abc", "prompt")

    def test_http_error_surfaces_json_message(self):
        from urllib.error import HTTPError

        def opener(request, timeout=60):
            raise HTTPError(
                request.full_url,
                400,
                "Bad Request",
                hdrs=None,
                fp=BytesIO(json.dumps({
                    "code": 1201,
                    "message": "audio mode 'off' is not supported by the current model",
                }).encode()),
            )

        client = KlingClient(api_key="secret", base_url="https://example.test", opener=opener)
        with self.assertRaises(KlingError) as raised:
            client.create_image_to_video("startb64", "slow dolly in")
        self.assertIn("HTTP 400", str(raised.exception))
        self.assertIn("audio mode 'off' is not supported by the current model", str(raised.exception))
        self.assertEqual(raised.exception.status, 400)

    def test_wait_for_task_stops_when_cancel_requested(self):
        polls = {"count": 0}

        def opener(request, timeout=60):
            polls["count"] += 1
            return FakeResponse({
                "code": 0,
                "data": [{"id": "abc", "status": "processing", "outputs": []}],
            })

        client = KlingClient(api_key="secret", base_url="https://example.test", opener=opener)
        stop_after = {"count": 0}

        def should_stop():
            stop_after["count"] += 1
            return stop_after["count"] > 1

        with self.assertRaises(GenerationCancelled):
            client.wait_for_task("abc", timeout=30, interval=4, should_stop=should_stop)
        self.assertEqual(polls["count"], 1)

    def test_interruptible_sleep_raises_when_stopped(self):
        with self.assertRaises(GenerationCancelled):
            interruptible_sleep(2, should_stop=lambda: True, interval=0.05)


class PromptTests(unittest.TestCase):
    def test_camera_prompt_mentions_geometry(self):
        prompt = camera_prompt("tilt-up-ceiling", 5)
        self.assertIn("geometry", prompt.lower())
        self.assertIn("tilt-up", prompt.lower())

    def test_removed_moves_are_absent_and_parallax_has_both_directions(self):
        from cinemotion.prompts import CAMERA_MOVES, LISTED_CAMERA_MOVES, MOVE_CONTROLS

        self.assertNotIn("doorway-push", CAMERA_MOVES)
        self.assertNotIn("tilt-up-facade", CAMERA_MOVES)
        self.assertNotIn("doorway-push", LISTED_CAMERA_MOVES)
        self.assertNotIn("tilt-up-facade", LISTED_CAMERA_MOVES)
        self.assertIn("foreground-parallax-left", LISTED_CAMERA_MOVES)
        self.assertIn("foreground-parallax-right", LISTED_CAMERA_MOVES)
        self.assertNotIn("foreground-parallax", LISTED_CAMERA_MOVES)
        self.assertEqual(MOVE_CONTROLS["foreground-parallax-left"]["config"]["horizontal"], -3)
        self.assertEqual(MOVE_CONTROLS["foreground-parallax-right"]["config"]["horizontal"], 3)
        left = camera_prompt("foreground-parallax-left", 5).lower()
        right = camera_prompt("foreground-parallax-right", 5).lower()
        self.assertIn("sliding left", left)
        self.assertIn("sliding right", right)

    def test_ascending_dolly_push_in_is_listed_with_forward_up_control(self):
        from cinemotion.prompts import CAMERA_MOVES, LISTED_CAMERA_MOVES, MOVE_CONTROLS

        self.assertIn("ascending-dolly-push-in", CAMERA_MOVES)
        self.assertIn("ascending-dolly-push-in", LISTED_CAMERA_MOVES)
        self.assertEqual(MOVE_CONTROLS["ascending-dolly-push-in"]["type"], "forward_up")
        prompt = camera_prompt("ascending-dolly-push-in", 5).lower()
        self.assertIn("ascending dolly push-in", prompt)
        self.assertIn("forward", prompt)
        self.assertIn("craning or booming upward", prompt)
        self.assertIn("geometry", prompt)

    def test_ascending_dolly_push_in_sends_forward_up_camera_control(self):
        calls = []

        def opener(request, timeout=60):
            body = json.loads(request.data.decode())
            calls.append((request.full_url, body))
            return FakeResponse({"code": 0, "data": {"task_id": "rise-1", "task_status": "submitted"}})

        previous = os.environ.get("KLING_CAMERA_CONTROL")
        os.environ["KLING_CAMERA_CONTROL"] = "auto"
        client = KlingClient(api_key="secret", base_url="https://example.test", opener=opener)
        try:
            task_id = client.create_image_to_video(
                "startb64", "ascending dolly push-in", duration=5, resolution="1080p",
                feature="camera", movement="ascending-dolly-push-in",
            )
        finally:
            if previous is None:
                os.environ.pop("KLING_CAMERA_CONTROL", None)
            else:
                os.environ["KLING_CAMERA_CONTROL"] = previous
        self.assertEqual(task_id, "rise-1")
        self.assertTrue(calls[0][0].endswith("/v1/videos/image2video"))
        self.assertEqual(calls[0][1]["camera_control"]["type"], "forward_up")
        self.assertNotIn("config", calls[0][1]["camera_control"])

    def test_transition_and_timelapse_prompts(self):
        day = transition_prompt("day-to-night", 5, has_end_frame=True)
        self.assertIn("end frame", day)
        seasons = build_prompt("transition", transition="seasons", season_pair="winter-spring")
        self.assertIn("winter to spring", seasons)
        lapse = timelapse_prompt(10)
        self.assertIn("shadows glide", lapse.lower())
        self.assertIn("no camera move", lapse.lower())


if __name__ == "__main__":
    unittest.main()
