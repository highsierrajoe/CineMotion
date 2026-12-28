import inspect
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion.ui import build_batch_page, build_effects_page, build_main_layout, run_ui
from test_timelapse_motion import FakeUI, _collect_ids, _collect_text


class LayoutTests(unittest.TestCase):
    def test_three_tab_layout_hides_irrelevant_controls_by_page(self):
        layout = build_main_layout(FakeUI())
        ids = _collect_ids(layout)
        labels = _collect_text(layout)
        self.assertIn("Tabs", ids)
        self.assertIn("Stack", ids)
        self.assertIn("Move", ids)
        self.assertIn("EffectPreset", ids)
        self.assertIn("CustomPrompt", ids)
        self.assertIn("PreviewCheck", ids)
        self.assertIn("PreviewStart", ids)
        self.assertIn("PreviewEnd", ids)
        self.assertIn("ApprovePreview", ids)
        self.assertIn("BatchBin", ids)
        self.assertIn("RetryFailed", ids)
        self.assertIn("ImageFill", ids)
        self.assertIn("VideoFill", ids)
        self.assertIn("EffectsVideoFill", ids)
        self.assertIn("Camera Motion", labels)
        self.assertNotIn("Grab Frames", labels)

    def test_run_ui_tracks_tab_index_in_python_state(self):
        source = inspect.getsource(run_ui)
        self.assertIn('state["tab"]', source)
        self.assertIn("pause_for_preview", source)
        self.assertIn("Approve & Send to Kling", inspect.getsource(build_effects_page))
        self.assertIn("Retry Failed", inspect.getsource(build_batch_page))
        self.assertNotIn("Stack.CurrentIndex", source.replace('stack.CurrentIndex = state["tab"]', ""))


if __name__ == "__main__":
    unittest.main()
