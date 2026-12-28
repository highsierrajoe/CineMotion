import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion.ui import (
    CAMERA_MOVE_COMBO_MIN_SIZE,
    DURATION_SPIN_MAX_SIZE,
    DURATION_SPIN_MIN_SIZE,
    build_batch_page,
    build_camera_page,
    build_effects_page,
    build_main_layout,
    duration_spin_attrs,
)
from cinemotion.workflow import BATCH_MODE_LABELS, EFFECT_WORKFLOW_LABELS
from test_timelapse_motion import FakeUI, _collect_ids, _collect_text
from test_ui_layout import _find_by_id, _walk


def _spec(node):
    if isinstance(node, dict):
        return node.get("spec") or {}
    return {
        "ID": getattr(node, "ID", None),
        "Weight": getattr(node, "Weight", None),
        "MinimumSize": getattr(node, "MinimumSize", None),
        "MaximumSize": getattr(node, "MaximumSize", None),
        "Suffix": getattr(node, "Suffix", None),
        "Value": getattr(node, "Value", None),
        "Text": getattr(node, "Text", None),
    }


class CompactLayoutTests(unittest.TestCase):
    def test_camera_move_and_duration_are_left_aligned_and_compact(self):
        layout = build_camera_page(FakeUI(), "spin")
        move = _find_by_id(layout, "Move")
        duration = _find_by_id(layout, "Duration")
        self.assertEqual(_spec(move).get("Weight"), 0)
        self.assertEqual(_spec(move).get("MinimumSize"), CAMERA_MOVE_COMBO_MIN_SIZE)
        self.assertEqual(_spec(duration).get("Weight"), 0)
        self.assertEqual(_spec(duration).get("MinimumSize"), DURATION_SPIN_MIN_SIZE)
        self.assertEqual(_spec(duration).get("MaximumSize"), DURATION_SPIN_MAX_SIZE)
        self.assertEqual(_spec(duration).get("Suffix"), "")
        self.assertEqual(_spec(duration).get("Value"), 3)
        rows = [node for node in _walk(layout) if isinstance(node, dict) and node.get("kind") == "HGroup"]
        self.assertTrue(any((_spec(row).get("Spacing") == 8) for row in rows))

    def test_duration_fields_on_all_tabs_are_two_digit_without_suffix(self):
        attrs = duration_spin_attrs()
        self.assertEqual(attrs["Value"], 3)
        self.assertEqual(attrs["Suffix"], "")
        self.assertEqual(attrs["MinimumSize"], [58, 28])
        self.assertEqual(attrs["MaximumSize"], [68, 32])
        layout = build_main_layout(FakeUI())
        for widget_id in ("Duration", "EffectsDuration", "BatchDuration"):
            widget = _find_by_id(layout, widget_id)
            self.assertEqual(_spec(widget).get("Suffix"), "")
            self.assertEqual(_spec(widget).get("Value"), 3)
            self.assertEqual(_spec(widget).get("MaximumSize"), [68, 32])

    def test_effects_tab_has_three_workflows_and_clickable_camera_move(self):
        layout = build_effects_page(FakeUI(), "spin")
        ids = _collect_ids(layout)
        labels = _collect_text(layout)
        self.assertIn("EffectsWorkflow", ids)
        self.assertIn("EffectsMove", ids)
        self.assertIn("Camera Move", labels)
        self.assertNotIn("Season Pair", labels)
        self.assertNotIn("Season", ids)
        self.assertEqual(
            EFFECT_WORKFLOW_LABELS,
            (
                "Image → Camera Move → AI Effect",
                "Video Clip → AI Effect",
                "Static Image → AI Effect",
            ),
        )

    def test_batch_page_lists_four_modes(self):
        layout = build_batch_page(FakeUI(), "spin")
        ids = _collect_ids(layout)
        self.assertIn("BatchMode", ids)
        self.assertIn("BatchMove", ids)
        self.assertIn("BatchEffect", ids)
        self.assertEqual(len(BATCH_MODE_LABELS), 4)


if __name__ == "__main__":
    unittest.main()
