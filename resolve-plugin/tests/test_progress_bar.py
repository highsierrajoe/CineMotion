import inspect
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.prompts import LISTED_CAMERA_MOVES
from cinemotion.progress_ui import apply_styled_progress, progress_fill_width
from cinemotion.ui import (
    PROGRESS_KIND_LABEL,
    PROGRESS_KIND_NATIVE,
    PROGRESS_KIND_STYLED,
    apply_progress,
    build_main_layout,
    create_main_window,
    estimate_display_progress,
    native_progress_bar_available,
    progress_bar_text,
    progress_status_label,
    progress_widget_candidates,
    reset_progress,
    run_ui,
)


class FakeWidget:
    def __init__(self, spec=None, kind="widget"):
        spec = spec or {}
        self.kind = kind
        self.ID = spec.get("ID")
        self.Text = spec.get("Text", "")
        self.Value = spec.get("Value", 0)
        self.Enabled = spec.get("Enabled", True)
        self.Checked = spec.get("Checked", False)
        self.CurrentText = ""
        self.MinimumSize = spec.get("MinimumSize", [0, 11])
        self.MaximumSize = spec.get("MaximumSize", [0, 11])
        self.items = []

    def AddItems(self, values):
        self.items.extend(values)
        if values and not self.CurrentText:
            self.CurrentText = values[0]


class FakeUI:
    def __init__(self, progress_bar="missing"):
        self.progress_bar = progress_bar
        self.created = []

    def _make(self, kind, spec=None):
        widget = FakeWidget(spec, kind=kind)
        self.created.append(widget)
        return widget

    def VGroup(self, spec, children=None):
        return {"kind": "VGroup", "spec": spec, "children": children or []}

    def HGroup(self, spec, children=None):
        return {"kind": "HGroup", "spec": spec, "children": children or []}

    def Label(self, spec):
        return self._make("Label", spec)

    def ComboBox(self, spec):
        return self._make("ComboBox", spec)

    def SpinBox(self, spec):
        widget = self._make("SpinBox", spec)
        widget.Minimum = spec.get("Minimum", 0)
        widget.Maximum = spec.get("Maximum", 99)
        widget.SingleStep = spec.get("SingleStep", 1)
        widget.Suffix = spec.get("Suffix", "")
        return widget

    def CheckBox(self, spec):
        return self._make("CheckBox", spec)

    def TextEdit(self, spec):
        return self._make("TextEdit", spec)

    def LineEdit(self, spec):
        return self._make("LineEdit", spec)

    def TabBar(self, spec):
        return self._make("TabBar", spec)

    def Stack(self, spec, children=None):
        widget = self._make("Stack", spec)
        widget.children = children or []
        return widget

    def Button(self, spec):
        return self._make("Button", spec)

    def ProgressBar(self, spec):
        if self.progress_bar == "missing":
            raise AttributeError("ProgressBar")
        if self.progress_bar == "raises":
            raise RuntimeError("unknown widget ProgressBar")
        return self._make("ProgressBar", spec)


class FakeWindow:
    def __init__(self, layout):
        self.layout = layout
        self._items = {}
        self._collect(layout)

    def _collect(self, node):
        if isinstance(node, list):
            for child in node:
                self._collect(child)
            return
        if isinstance(node, dict):
            self._collect(node.get("children") or [])
            return
        widget_id = getattr(node, "ID", None)
        if widget_id:
            self._items[widget_id] = node
        children = getattr(node, "children", None)
        if children:
            self._collect(children)

    def GetItems(self):
        return self._items


class UIWithoutProgressBar:
    """Fusion UIManager stand-in that does not expose ProgressBar at all."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        if name == "ProgressBar":
            raise AttributeError(name)
        return getattr(self._inner, name)


class FakeDispatcher:
    def __init__(self, reject_native=False):
        self.reject_native = reject_native
        self.attempts = []

    def _contains_progress_bar(self, node):
        if isinstance(node, list):
            return any(self._contains_progress_bar(child) for child in node)
        if isinstance(node, dict):
            return self._contains_progress_bar(node.get("children") or [])
        return getattr(node, "kind", None) == "ProgressBar" or self._contains_progress_bar(
            getattr(node, "children", None) or []
        )

    def AddWindow(self, props, layout):
        native = self._contains_progress_bar(layout)
        self.attempts.append("native" if native else "label")
        if native and self.reject_native:
            raise RuntimeError("unknown widget ProgressBar")
        return FakeWindow(layout)


class ProgressHelperTests(unittest.TestCase):
    def test_progress_bar_text_fills_from_empty_to_full(self):
        empty = progress_bar_text(0, width=10)
        half = progress_bar_text(50, width=10)
        full = progress_bar_text(100, width=10)
        self.assertEqual(empty, "░" * 10)
        self.assertEqual(half, "█████░░░░░")
        self.assertEqual(full, "█" * 10)

    def test_status_label_shows_stage_elapsed_and_percent(self):
        self.assertEqual(
            progress_status_label("processing", 12, 48),
            "processing  ·  12s  ·  48%",
        )

    def test_placeholder_kling_progress_uses_elapsed_time_instead_of_jumping_to_50(self):
        started = 1000.0
        early = estimate_display_progress(
            {"status": "processing", "progress": 50},
            started_at=started,
            last_percent=0,
            now=started + 4,
        )
        later = estimate_display_progress(
            {"status": "processing", "progress": 50},
            started_at=started,
            last_percent=early,
            now=started + 20,
        )
        self.assertGreaterEqual(early, 8)
        self.assertLess(early, 50)
        self.assertGreater(later, early)
        self.assertLessEqual(later, 99)

    def test_real_backend_progress_is_honored_and_completion_is_100(self):
        started = 50.0
        reported = estimate_display_progress(
            {"status": "processing", "progress": 35},
            started_at=started,
            last_percent=10,
            now=started + 2,
        )
        self.assertGreaterEqual(reported, 35)
        self.assertEqual(
            estimate_display_progress(
                {"status": "completed", "progress": 100},
                started_at=started,
                last_percent=reported,
                now=started + 8,
            ),
            100,
        )

    def test_progress_never_moves_backwards_during_a_run(self):
        value = estimate_display_progress(
            {"status": "processing", "progress": 20},
            started_at=10,
            last_percent=40,
            now=12,
        )
        self.assertEqual(value, 40)


class ProgressWidgetFallbackTests(unittest.TestCase):
    def test_resolve_21_uses_styled_label_progress_bars(self):
        ui = UIWithoutProgressBar(FakeUI(progress_bar="missing"))
        self.assertFalse(native_progress_bar_available(ui))
        self.assertEqual(progress_widget_candidates(ui), [PROGRESS_KIND_STYLED])
        window, kind = create_main_window(FakeDispatcher(), ui)
        self.assertEqual(kind, PROGRESS_KIND_STYLED)
        items = window.GetItems()
        self.assertEqual(items["VideoFill"].kind, "Label")
        self.assertIn("VideoStatus", items)
        self.assertIn("ImageFill", items)
        self.assertIn("ascending-dolly-push-in", LISTED_CAMERA_MOVES)

    def test_window_creation_does_not_require_native_progress_bar(self):
        ui = FakeUI(progress_bar="raises")
        dispatcher = FakeDispatcher()
        window, kind = create_main_window(dispatcher, ui)
        self.assertEqual(kind, PROGRESS_KIND_STYLED)
        self.assertEqual(window.GetItems()["VideoFill"].kind, "Label")

    def test_styled_progress_fill_width_matches_percent(self):
        self.assertEqual(progress_fill_width(0, 200), 0)
        self.assertEqual(progress_fill_width(50, 200), 100)
        self.assertEqual(progress_fill_width(100, 200), 200)

    def test_styled_progress_bar_resets_and_reaches_completion(self):
        ui = FakeUI(progress_bar="native")
        window, kind = create_main_window(FakeDispatcher(), ui)
        items = window.GetItems()
        apply_progress(items, kind, 64, progress_status_label("processing", 9, 64))
        self.assertEqual(items["VideoFill"].MinimumSize[0], progress_fill_width(64))
        self.assertIn("64%", items["VideoStatus"].Text)
        reset_progress(items, kind, stage="Stopped")
        self.assertEqual(items["VideoFill"].MinimumSize[0], 0)
        self.assertIn("Stopped", items["VideoStatus"].Text)

    def test_label_progress_bar_resets_and_reaches_completion(self):
        ui = UIWithoutProgressBar(FakeUI(progress_bar="missing"))
        items = FakeWindow(build_main_layout(ui, PROGRESS_KIND_STYLED)).GetItems()
        apply_styled_progress(items, "Video", 100, progress_status_label("Complete", 18, 100))
        self.assertEqual(items["VideoFill"].MinimumSize[0], progress_fill_width(100))
        reset_progress(items, PROGRESS_KIND_STYLED, stage="Failed")
        self.assertEqual(items["VideoFill"].MinimumSize[0], 0)
        self.assertIn("Failed", items["VideoStatus"].Text)


class CleanerLogTests(unittest.TestCase):
    def test_run_ui_queues_progress_events_instead_of_repeated_status_logs(self):
        source = inspect.getsource(run_ui)
        self.assertNotIn('Status: {task.get("status")}', source)
        self.assertNotIn("Status: {task.get('status')}", source)
        self.assertIn('("progress", task)', source)
        self.assertIn("Submitting generation...", source)
        self.assertIn("Generation stopped", source)
        self.assertIn("Generate failed:", source)
        self.assertIn("Imported {dest} into the CineMotion bin", source)


if __name__ == "__main__":
    unittest.main()
