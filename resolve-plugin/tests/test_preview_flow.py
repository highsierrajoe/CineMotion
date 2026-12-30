"""Run the real window code against fakes, through an AI end frame review."""

import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion import ui as plugin_ui
from cinemotion.prefs import DEFAULT_PREFS
from cinemotion.workflow import (
    TAB_BATCH,
    TAB_EFFECTS,
    TAB_RAMPS,
    WORKFLOW_IMAGE_MOVE_EFFECT,
    WORKFLOW_STATIC_EFFECT,
    WORKFLOW_VIDEO_EFFECT,
)


class Widget:
    def __init__(self, spec, children=()):
        self.Text, self.Enabled, self.Hidden, self.Checked = "", True, False, False
        self.CurrentText, self.CurrentIndex, self.items = "", 0, []
        self.children = list(children)
        for key, value in spec.items():
            setattr(self, key, value)

    def AddItem(self, text):
        self.items.append(text)
        self.CurrentText = self.CurrentText or text

    def AddItems(self, texts):
        for text in texts:
            self.AddItem(text)

    def Clear(self):
        self.items, self.CurrentText = [], ""

    def Append(self, text):
        self.Text += text + "\n"


class FakeUI:
    def __getattr__(self, name):
        if name in ("Timer", "HGap", "VGap"):
            raise AttributeError(name)
        return lambda spec=None, children=(): Widget(spec or {}, children)


class Handlers:
    def __getattr__(self, name):
        handler = type("Handler", (), {})()
        setattr(self, name, handler)
        return handler


class Window(Widget):
    def __init__(self, layout):
        super().__init__({})
        self.On, self.size, self.widgets = Handlers(), [820, 780], {}
        self.collect(layout)

    def collect(self, widgets):
        for widget in widgets:
            if getattr(widget, "ID", None):
                self.widgets[widget.ID] = widget
            self.collect(widget.children)

    def GetItems(self):
        return self.widgets

    def GetGeometry(self):
        return {1: 0, 2: 0, 3: self.size[0], 4: self.size[1]}

    def Resize(self, size):
        self.size = list(size)

    def Show(self):
        pass

    Hide = Show


class Bridge:
    still = True

    def __init__(self, folder):
        self.folder, self.imported = folder, []
        self.name = self.open_name = "Scratch"
        self.photo = "/photos/kitchen.jpg"

    def project_name(self):
        return self.name

    def follow_project(self):
        changed, self.name = self.name != self.open_name, self.open_name
        return changed

    def require_project(self, saved_path=None):
        if self.name != self.open_name:
            raise plugin_ui.ResolveBridgeError(f"{saved_path} belongs to {self.name}")

    def list_bins(self):
        return [{"path": f"{self.name}/photos"}]

    def folder_by_path(self, _path):
        return None

    def output_dir(self):
        return self.folder

    def fps(self):
        return 24.0

    def detect_source(self, **_options):
        return {"kind": "still" if self.still else "video", "name": "photo", "path": "/photos/kitchen.jpg"}

    detect_camera_source = detect_source

    def grab_source_frames(self, _folder, _source):
        return {"before": self.photo, "after": None if self.still else "/photos/last.jpg"}

    def source_summary(self, _source):
        return "kitchen"

    def source_duration_seconds(self, _source):
        return None

    def import_clip(self, dest, append, bin_name):
        self.imported.append(dest)


class Client:
    def __init__(self):
        self.calls, self.fail_regenerate = [], False

    def generate(self, **options):
        self.calls.append(("generate", options))
        if options.get("pause_for_preview"):
            return {"status": "awaiting_preview", "jobId": "job-1"}
        return {"videoUrl": "http://video"}

    def generate_end_frame(self, start_path, dest, **options):
        self.calls.append(("end_frame", start_path))
        if self.fail_regenerate and len(self.calls) > 1:
            raise RuntimeError("Nano Banana is busy")
        return {"path": f"/frames/end-{len(self.calls)}.jpg"}

    def download_preview_frames(self, _status, _start, _end):
        return {"start": "/frames/clip-first.jpg", "end": "/frames/twilight.jpg"}

    def continue_moving_twilight(self, job_id, **_options):
        self.calls.append(("continue", job_id))
        return {"videoUrl": "http://video"}

    def cancel_active_job(self):
        self.calls.append(("cancel", self.last_job_id))

    def download_video(self, _url, dest, **_options):
        return dest


class PreviewFlowTests(unittest.TestCase):
    def run_window(self, script, still=True):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bridge, self.client = Bridge(folder.name), Client()
        self.bridge.still = still
        test = self

        class Dispatcher:
            On = Handlers()

            def AddWindow(self, _attrs, layout):
                test.window = Window(layout)
                return test.window

            def RunLoop(self):
                script()

            def ExitLoop(self):
                pass

        patches = {
            "_get_resolve": lambda *_a, **_k: object(),
            "_get_fusion": lambda *_a, **_k: type("Fusion", (), {"UIManager": FakeUI()})(),
            "_dispatcher": lambda *_a, **_k: Dispatcher(),
            "ResolveBridge": lambda _resolve: self.bridge,
            "CineMotionClient": lambda: self.client,
            "load_prefs": lambda: {**DEFAULT_PREFS, "tab": TAB_EFFECTS},
            "save_prefs": lambda _prefs: None,
            "source_is_still": lambda source: bool(source) and source.get("kind") == "still",
        }
        with mock.patch.multiple(plugin_ui, **patches):
            plugin_ui.run_ui()

    def click(self, widget_id):
        getattr(self.window.On, widget_id).Clicked({})

    def widget(self, widget_id):
        return self.window.widgets[widget_id]

    def choose(self, workflow, checked=True):
        self.widget("EffectsWorkflow").CurrentText = workflow
        self.window.On.EffectsWorkflow.CurrentIndexChanged({})
        self.widget("PreviewCheck").Checked = checked
        self.click("PreviewCheck")

    def open_tab(self, index):
        self.window.On.Tabs.CurrentChanged({"Index": index})

    def pump_until(self, ready):
        for _ in range(200):
            self.click("Pump")
            if ready():
                return
            time.sleep(0.01)
        self.fail(self.widget("Log").Text)

    def reviewing(self):
        return self.widget("ApprovePreview").Enabled

    def generated(self):
        return [options for name, options in self.client.calls if name == "generate"]

    def test_section_follows_the_workflow_and_the_checkbox(self):
        def script():
            for workflow, available in (
                (WORKFLOW_IMAGE_MOVE_EFFECT, True),
                (WORKFLOW_STATIC_EFFECT, True),
                (WORKFLOW_VIDEO_EFFECT, False),
            ):
                for checked in (True, False):
                    with self.subTest(workflow=workflow, checked=checked):
                        self.choose(workflow, checked)
                        self.assertEqual(self.widget("PreviewCheck").Hidden, not available)
                        self.assertEqual(self.widget("PreviewPanel").Hidden, not (available and checked))

        self.run_window(script)

    def test_static_image_is_reviewed_then_sent_to_kling(self):
        def script():
            self.choose(WORKFLOW_STATIC_EFFECT)
            self.click("EffectsGenerate")
            self.pump_until(self.reviewing)
            self.assertEqual(self.generated(), [])
            self.assertIn("/photos/kitchen.jpg", self.widget("PreviewStart").Text)
            self.assertIn("/frames/end-1.jpg", self.widget("PreviewEnd").Text)
            self.assertFalse(self.widget("PreviewPanel").Hidden)
            self.assertFalse(self.widget("EffectsGenerate").Enabled)
            self.assertFalse(self.widget("EffectsRefreshSource").Enabled)
            self.click("ApprovePreview")
            self.pump_until(lambda: self.bridge.imported)
            sent = self.generated()[0]
            self.assertEqual((sent["start_path"], sent["end_path"]), ("/photos/kitchen.jpg", "/frames/end-1.jpg"))
            self.pump_until(lambda: self.widget("EffectsGenerate").Enabled)
            self.assertEqual(self.widget("PreviewEnd").Text, "AI end image")

        self.run_window(script)

    def test_camera_move_is_reviewed_and_the_next_run_starts_from_the_photo(self):
        def script():
            self.choose(WORKFLOW_IMAGE_MOVE_EFFECT)
            self.click("EffectsGenerate")
            self.pump_until(self.reviewing)
            self.assertTrue(self.generated()[0]["pause_for_preview"])
            self.assertIn("/frames/clip-first.jpg", self.widget("PreviewStart").Text)
            self.assertIn("/frames/twilight.jpg", self.widget("PreviewEnd").Text)
            self.click("ApprovePreview")
            self.pump_until(lambda: self.widget("EffectsGenerate").Enabled)
            self.assertIn(("continue", "job-1"), self.client.calls)
            self.click("EffectsGenerate")
            self.pump_until(self.reviewing)
            self.assertEqual(self.generated()[-1]["start_path"], "/photos/kitchen.jpg")

        self.run_window(script)

    def test_switching_tabs_does_not_disturb_a_review(self):
        def script():
            self.choose(WORKFLOW_STATIC_EFFECT)
            self.click("EffectsGenerate")
            self.pump_until(self.reviewing)
            self.bridge.grab_source_frames = lambda *_args: {"before": "/photos/other.jpg", "after": None}
            for tab in (0, TAB_BATCH, TAB_EFFECTS):
                self.open_tab(tab)
            self.click("EffectsRefreshSource")
            self.assertTrue(self.reviewing())
            self.click("ApprovePreview")
            self.pump_until(lambda: self.bridge.imported)
            self.assertEqual(self.generated()[0]["start_path"], "/photos/kitchen.jpg")

        self.run_window(script)

    def test_regenerate_shows_the_new_image_or_keeps_the_old_one(self):
        def script():
            self.choose(WORKFLOW_STATIC_EFFECT)
            self.click("EffectsGenerate")
            self.pump_until(self.reviewing)
            self.click("RegeneratePreview")
            self.pump_until(self.reviewing)
            self.assertIn("/frames/end-2.jpg", self.widget("PreviewEnd").Text)
            self.client.fail_regenerate = True
            self.click("RegeneratePreview")
            self.pump_until(self.reviewing)
            self.assertIn("/frames/end-2.jpg", self.widget("PreviewEnd").Text)
            self.assertIn("Nano Banana is busy", str(vars(self.widget("Log"))))

        self.run_window(script)

    def test_cancel_clears_the_review(self):
        def script():
            self.choose(WORKFLOW_IMAGE_MOVE_EFFECT)
            self.click("EffectsGenerate")
            self.pump_until(self.reviewing)
            self.click("CancelPreview")
            self.assertFalse(self.reviewing())
            self.assertIn(("cancel", "job-1"), self.client.calls)
            self.assertEqual(self.widget("PreviewEnd").Text, "AI end image")
            self.assertTrue(self.widget("EffectsGenerate").Enabled)

        self.run_window(script)

    def test_video_clip_and_unchecked_runs_never_stop_for_review(self):
        def video():
            self.choose(WORKFLOW_VIDEO_EFFECT, True)
            self.click("EffectsGenerate")
            self.pump_until(lambda: self.bridge.imported)

        def unchecked():
            self.choose(WORKFLOW_STATIC_EFFECT, False)
            self.click("EffectsGenerate")
            self.pump_until(lambda: self.bridge.imported)

        self.run_window(video, still=False)
        self.run_window(unchecked)

    def test_server_that_is_not_running_is_one_plain_line(self):
        def script():
            self.choose(WORKFLOW_STATIC_EFFECT)

            def offline(*_args, **_options):
                raise plugin_ui.BackendOfflineError("http://localhost:3001")

            self.client.generate_end_frame = offline
            self.click("EffectsGenerate")
            self.pump_until(lambda: self.widget("EffectsGenerate").Enabled)
            shown = str(vars(self.widget("Log")))
            self.assertIn("server is not running", shown)
            self.assertNotIn("Traceback", shown)

        self.run_window(script)

    def switch_project(self, name, photo):
        self.bridge.open_name, self.bridge.photo = name, photo

    def test_refresh_uses_the_project_that_is_open_now(self):
        def script():
            self.choose(WORKFLOW_STATIC_EFFECT)
            self.switch_project("Annie Dr", "/photos/drone-14.jpg")
            self.click("EffectsRefreshSource")
            self.assertIn("drone-14.jpg", self.widget("SourceThumb").Text)
            self.assertIn("Annie Dr/photos", self.widget("BatchBin").items)

        self.run_window(script)

    def test_generate_does_not_spend_credits_on_an_unseen_source(self):
        def script():
            self.choose(WORKFLOW_STATIC_EFFECT, False)
            self.switch_project("Annie Dr", "/photos/drone-14.jpg")
            self.click("EffectsGenerate")
            self.assertEqual(self.client.calls, [])
            self.assertTrue(self.widget("EffectsGenerate").Enabled)
            self.click("EffectsGenerate")
            self.pump_until(lambda: self.bridge.imported)
            self.assertEqual(self.generated()[0]["start_path"], "/photos/drone-14.jpg")

        self.run_window(script)

    def test_a_review_waits_for_its_own_project(self):
        def script():
            self.choose(WORKFLOW_STATIC_EFFECT)
            self.click("EffectsGenerate")
            self.pump_until(self.reviewing)
            self.switch_project("Annie Dr", "/photos/drone-14.jpg")
            self.open_tab(TAB_EFFECTS)
            self.click("ApprovePreview")
            self.assertEqual(self.generated(), [])
            self.assertTrue(self.reviewing())
            self.bridge.open_name = "Scratch"
            self.click("ApprovePreview")
            self.pump_until(lambda: self.bridge.imported)
            self.assertEqual(self.generated()[0]["start_path"], "/photos/kitchen.jpg")

        self.run_window(script)

    def test_window_grows_for_the_review_and_shrinks_back(self):
        def script():
            self.window.size = [560, 781]
            self.choose(WORKFLOW_STATIC_EFFECT)
            self.assertEqual(self.window.size, [560, plugin_ui.PREVIEW_WINDOW_HEIGHT])
            self.click("EffectsGenerate")
            self.pump_until(self.reviewing)
            self.assertEqual(self.window.size, [560, plugin_ui.REVIEW_WINDOW_HEIGHT])
            self.assertTrue(self.widget("Advanced").Hidden)
            self.click("CancelPreview")
            self.open_tab(TAB_RAMPS)
            self.assertEqual(self.window.size, [560, 781])
            self.assertTrue(self.widget("Advanced").Hidden)
            for tab in (0, TAB_BATCH):
                self.open_tab(tab)
                self.assertFalse(self.widget("Advanced").Hidden)
            self.open_tab(TAB_EFFECTS)
            self.choose(WORKFLOW_STATIC_EFFECT, False)
            self.assertEqual(self.window.size, [560, 781])
            self.assertFalse(self.widget("Advanced").Hidden)

        self.run_window(script)


if __name__ == "__main__":
    unittest.main()
