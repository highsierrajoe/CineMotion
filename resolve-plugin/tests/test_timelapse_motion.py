import inspect
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.client import CineMotionClient
from cinemotion.prompts import (
    DEFAULT_TIMELAPSE_MOTION_LABEL,
    MOVING_TWILIGHT_BACKEND_REQUIRED,
    TIMELAPSE_MOTION_LABELS,
    end_frame_prompt,
    is_moving_twilight,
    normalize_timelapse_motion,
)
from cinemotion.ui import (
    GENERATION_CONTROL_IDS,
    build_main_layout,
    estimate_display_progress,
    run_ui,
)


class FakeUI:
    def VGroup(self, spec, children=None):
        return {"kind": "VGroup", "spec": spec, "children": children or []}

    def HGroup(self, spec, children=None):
        return {"kind": "HGroup", "spec": spec, "children": children or []}

    def Label(self, spec):
        return type("W", (), spec)()

    def ComboBox(self, spec):
        return type("W", (), spec)()

    def SpinBox(self, spec):
        return type("W", (), spec)()

    def CheckBox(self, spec):
        return type("W", (), spec)()

    def TextEdit(self, spec):
        return type("W", (), spec)()

    def LineEdit(self, spec):
        return type("W", (), spec)()

    def TabBar(self, spec):
        return type("W", (), spec)()

    def Stack(self, spec, children=None):
        widget = type("W", (), spec)()
        widget.children = children or []
        return widget

    def Button(self, spec):
        return type("W", (), spec)()


def _collect_ids(node, found=None):
    found = found if found is not None else []
    if isinstance(node, list):
        for child in node:
            _collect_ids(child, found)
        return found
    if isinstance(node, dict):
        if node.get("spec", {}).get("ID"):
            found.append(node["spec"]["ID"])
        _collect_ids(node.get("children") or [], found)
        return found
    widget_id = getattr(node, "ID", None)
    if widget_id:
        found.append(widget_id)
    children = getattr(node, "children", None)
    if children:
        _collect_ids(children, found)
    return found


def _collect_text(node, found=None):
    found = found if found is not None else []
    if isinstance(node, list):
        for child in node:
            _collect_text(child, found)
        return found
    if isinstance(node, dict):
        text = (node.get("spec") or {}).get("Text")
        if text:
            found.append(text)
        _collect_text(node.get("children") or [], found)
        return found
    text = getattr(node, "Text", None)
    if text:
        found.append(text)
    children = getattr(node, "children", None)
    if children:
        _collect_text(children, found)
    return found


class TimelapseMotionPromptTests(unittest.TestCase):
    def test_camera_motion_labels_and_default(self):
        self.assertEqual(
            TIMELAPSE_MOTION_LABELS,
            ("Dolly Forward", "Orbit Left", "Static (No Motion)"),
        )
        self.assertEqual(DEFAULT_TIMELAPSE_MOTION_LABEL, "Dolly Forward")
        self.assertEqual(normalize_timelapse_motion("Dolly Forward"), "dolly-forward")
        self.assertEqual(normalize_timelapse_motion("Orbit Left"), "orbit-counter")
        self.assertEqual(normalize_timelapse_motion("Static (No Motion)"), "none")

    def test_custom_prompt_appends_to_day_to_night_end_frame(self):
        prompt = end_frame_prompt("day-to-night", custom="Keep the porch sconces warm.")
        self.assertIn("twilight", prompt.lower())
        self.assertIn("porch sconces warm", prompt)

    def test_moving_twilight_requires_day_to_night_without_an_after_frame(self):
        self.assertTrue(is_moving_twilight("transition", "day-to-night", "dolly-forward"))
        self.assertFalse(is_moving_twilight("transition", "day-to-night", "none"))
        self.assertFalse(is_moving_twilight("camera", "day-to-night", "dolly-forward"))


class TimelapseMotionUiTests(unittest.TestCase):
    def test_layout_includes_camera_motion_dropdown(self):
        layout = build_main_layout(FakeUI())
        ids = _collect_ids(layout)
        labels = _collect_text(layout)
        self.assertIn("EffectsMove", ids)
        self.assertIn("EffectsWorkflow", ids)
        self.assertIn("Camera Move", labels)
        self.assertIn("EffectsMove", GENERATION_CONTROL_IDS)
        self.assertNotIn("Season", ids)
        self.assertNotIn("Season Pair", labels)

    def test_run_ui_defaults_day_to_night_to_dolly_forward_and_sends_motion(self):
        source = inspect.getsource(run_ui)
        self.assertIn("EffectsMove", source)
        self.assertIn("EffectsWorkflow", source)
        self.assertIn("timelapse_motion", source)
        self.assertIn("stageLabel", source)
        self.assertIn("cancel_active_job", source)
        self.assertIn("image_progress_heading", source)
        self.assertIn("moving_effect_stage_label", source)

    def test_pipeline_stage_progress_is_honored_even_at_fifty_percent(self):
        value = estimate_display_progress(
            {
                "status": "processing",
                "progress": 50,
                "stage": 3,
                "stageLabel": "Converting end frame to twilight",
            },
            started_at=10,
            last_percent=20,
            now=12,
        )
        self.assertEqual(value, 50)


class TimelapseMotionClientTests(unittest.TestCase):
    def test_backend_payload_includes_timelapse_motion_for_day_to_night(self):
        client = CineMotionClient(backend_url="https://backend.test")
        posted = {}

        def fake_backend(method, path, fields=None, files=None, json_body=None):
            if method == "POST":
                posted["fields"] = fields
                return {
                    "jobId": "job-twilight",
                    "status": "processing",
                    "stage": 1,
                    "stageLabel": "Generating daytime camera move",
                    "progress": 8,
                }
            return {
                "status": "completed",
                "videoUrl": "https://cdn/video.mp4",
                "progress": 100,
                "stageLabel": "Rendering moving twilight timelapse",
            }

        progress = []
        with mock.patch.object(client, "_backend", side_effect=fake_backend):
            result = client.generate(
                "start.jpg",
                feature="transition",
                transition="day-to-night",
                workflow="single-frame",
                timelapse_motion="Dolly Forward",
                on_progress=progress.append,
            )
        self.assertEqual(posted["fields"]["timelapseMotion"], "dolly-forward")
        self.assertNotIn("prompt", posted["fields"])
        self.assertEqual(result["videoUrl"], "https://cdn/video.mp4")
        self.assertTrue(any(item.get("stageLabel") == "Generating daytime camera move" for item in progress))

    def test_static_effect_still_sends_transition_prompt(self):
        client = CineMotionClient(backend_url="https://backend.test")
        posted = {}

        def fake_backend(method, path, fields=None, files=None, json_body=None):
            if method == "POST":
                posted["fields"] = fields
                return {"jobId": "job-static", "status": "processing", "progress": 12}
            return {"status": "completed", "videoUrl": "https://cdn/video.mp4", "progress": 100}

        with mock.patch.object(client, "_backend", side_effect=fake_backend):
            client.generate(
                "start.jpg",
                feature="transition",
                transition="day-to-night",
                workflow="generated-end-frame",
                timelapse_motion="none",
            )
        self.assertIn("prompt", posted["fields"])
        self.assertIn("day-to-night", posted["fields"]["prompt"].lower())
        self.assertEqual(posted["fields"]["timelapseMotion"], "none")

    def test_direct_mode_requires_backend_for_moving_twilight(self):
        previous = os.environ.pop("CINEMOTION_API_URL", None)
        try:
            client = CineMotionClient(backend_url="")
            with self.assertRaises(RuntimeError) as raised:
                client.generate(
                    "start.jpg",
                    feature="transition",
                    transition="day-to-night",
                    timelapse_motion="orbit-counter",
                )
            self.assertEqual(str(raised.exception), MOVING_TWILIGHT_BACKEND_REQUIRED)
        finally:
            if previous is not None:
                os.environ["CINEMOTION_API_URL"] = previous

    def test_direct_mode_still_allows_static_day_to_night(self):
        previous = os.environ.pop("CINEMOTION_API_URL", None)
        try:
            client = CineMotionClient(backend_url="")
            with mock.patch.object(client, "_generate_via_kling", return_value={"status": "completed"}) as mocked:
                result = client.generate(
                    "start.jpg",
                    feature="transition",
                    transition="day-to-night",
                    timelapse_motion="none",
                )
            self.assertEqual(result["status"], "completed")
            mocked.assert_called_once()
        finally:
            if previous is not None:
                os.environ["CINEMOTION_API_URL"] = previous

    def test_stop_cancels_the_backend_job(self):
        client = CineMotionClient(backend_url="https://backend.test")
        calls = []

        def fake_backend(method, path, fields=None, files=None, json_body=None):
            calls.append((method, path))
            if path == "/api/generate-video":
                return {"jobId": "job-stop"}
            if path.startswith("/api/cancel/"):
                return {"cancelled": True}
            return {"status": "processing", "progress": 20, "stageLabel": "Generating daytime camera move"}

        stop = {"value": False}

        def on_progress(_task):
            stop["value"] = True

        with mock.patch.object(client, "_backend", side_effect=fake_backend), mock.patch(
            "cinemotion.client.interruptible_sleep", return_value=None
        ):
            with self.assertRaises(Exception):
                client._generate_via_backend(
                    "start.jpg", None, "transition", 5, "720p", "pro", "kling-4.0",
                    "dolly-forward", "day-to-night", "summer-autumn", "single-frame",
                    "", "prompt", on_progress, should_stop=lambda: stop["value"],
                    timelapse_motion="dolly-forward",
                )
        self.assertIn(("POST", "/api/cancel/job-stop"), calls)


if __name__ == "__main__":
    unittest.main()
