import inspect
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion.ui import (
    CARD_STYLESHEET,
    WINDOW_GEOMETRY,
    WINDOW_MIN_SIZE,
    WINDOW_STYLESHEET,
    apply_window_layout,
    build_batch_page,
    build_effects_page,
    build_main_layout,
    create_main_window,
    run_ui,
    tab_bar_label,
    window_creation_attrs,
)
from cinemotion.workflow import TAB_LABELS
from test_timelapse_motion import FakeUI, _collect_ids, _collect_text


def _walk(node, found=None):
    found = found if found is not None else []
    if isinstance(node, list):
        for child in node:
            _walk(child, found)
        return found
    if isinstance(node, dict):
        found.append(node)
        _walk(node.get("children") or [], found)
        return found
    found.append(node)
    children = getattr(node, "children", None)
    if children:
        _walk(children, found)
    return found


def _find_by_id(layout, widget_id):
    for node in _walk(layout):
        if isinstance(node, dict) and (node.get("spec") or {}).get("ID") == widget_id:
            return node
        if getattr(node, "ID", None) == widget_id:
            return node
    return None


class RecordingWindow:
    def __init__(self, layout):
        self.layout = layout
        self.Geometry = None
        self.MinimumSize = None
        self.resized = []
        self.recalculated = 0
        self._items = {}
        self._collect(layout)

    def _collect(self, node):
        if isinstance(node, list):
            for child in node:
                self._collect(child)
            return
        if isinstance(node, dict):
            spec = node.get("spec") or {}
            if spec.get("ID"):
                self._items[spec["ID"]] = node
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

    def Resize(self, size, height=None):
        if height is None:
            self.resized.append(list(size) if isinstance(size, (list, tuple)) else size)
        else:
            self.resized.append([size, height])

    def RecalcLayout(self):
        self.recalculated += 1


class RecordingDispatcher:
    def __init__(self):
        self.props = None
        self.layout = None

    def AddWindow(self, props, layout):
        self.props = props
        self.layout = layout
        return RecordingWindow(layout)


class LayoutTests(unittest.TestCase):
    def test_three_tab_layout_hides_irrelevant_controls_by_page(self):
        layout = build_main_layout(FakeUI())
        ids = _collect_ids(layout)
        labels = _collect_text(layout)
        self.assertIn("Tabs", ids)
        self.assertIn("Stack", ids)
        self.assertIn("Move", ids)
        self.assertIn("EffectsWorkflow", ids)
        self.assertIn("EffectsMove", ids)
        self.assertIn("EffectPreset", ids)
        self.assertIn("CustomPrompt", ids)
        self.assertNotIn("Season", ids)
        self.assertNotIn("Season Pair", labels)
        self.assertIn("PreviewCheck", ids)
        self.assertIn("PreviewStart", ids)
        self.assertIn("PreviewEnd", ids)
        self.assertIn("ApprovePreview", ids)
        self.assertIn("BatchBin", ids)
        self.assertIn("RetryFailed", ids)
        self.assertIn("ImageFill", ids)
        self.assertIn("VideoFill", ids)
        self.assertIn("EffectsVideoFill", ids)
        self.assertIn("Camera Move", labels)
        self.assertNotIn("Grab Frames", labels)

    def test_run_ui_tracks_tab_index_in_python_state(self):
        source = inspect.getsource(run_ui)
        self.assertIn('state["tab"]', source)
        self.assertIn("pause_for_preview", source)
        self.assertIn("Approve & Send to Kling", inspect.getsource(build_effects_page))
        self.assertIn("Retry Failed", inspect.getsource(build_batch_page))
        self.assertNotIn("Stack.CurrentIndex", source.replace('stack.CurrentIndex = state["tab"]', ""))

    def test_tabbar_enables_current_changed_and_run_ui_binds_that_event(self):
        layout = build_main_layout(FakeUI())
        tabs = _find_by_id(layout, "Tabs")
        self.assertIsNotNone(tabs)
        events = (tabs.get("spec") or {}).get("Events") if isinstance(tabs, dict) else getattr(tabs, "Events", None)
        self.assertEqual(events, {"CurrentChanged": True})
        source = inspect.getsource(run_ui)
        self.assertIn("CurrentChanged", source)
        self.assertIn("bind_tab_handler", source)
        self.assertIn('stack.CurrentIndex = state["tab"]', source)

    def test_tab_labels_escape_ampersand_for_qt_mnemonics(self):
        self.assertEqual(TAB_LABELS[1], "AI Effects & Transitions")
        self.assertEqual(tab_bar_label(TAB_LABELS[1]), "AI Effects && Transitions")
        self.assertEqual(tab_bar_label("Camera Motion"), "Camera Motion")
        source = inspect.getsource(run_ui)
        self.assertIn("tab_bar_label", source)

    def test_card_stylesheet_does_not_cascade_borders_onto_labels(self):
        self.assertIn("QLabel", CARD_STYLESHEET)
        self.assertIn("background: transparent", CARD_STYLESHEET)
        self.assertIn("border: none", CARD_STYLESHEET)
        self.assertIn("padding: 0", CARD_STYLESHEET)
        self.assertIn("QLabel { background: transparent; border: none; padding: 0;", WINDOW_STYLESHEET)
        layout = build_main_layout(FakeUI())
        advanced = _find_by_id(layout, "Advanced")
        self.assertEqual((advanced.get("spec") or {}).get("StyleSheet"), CARD_STYLESHEET)
        source_card = _find_by_id(layout, "SourceCard")
        self.assertEqual((source_card.get("spec") or {}).get("StyleSheet"), CARD_STYLESHEET)

    def test_initial_window_geometry_and_minimum_size_fit_three_tabs(self):
        attrs = window_creation_attrs()
        self.assertEqual(attrs["Geometry"], WINDOW_GEOMETRY)
        self.assertEqual(attrs["MinimumSize"], WINDOW_MIN_SIZE)
        self.assertGreaterEqual(WINDOW_GEOMETRY[2], 780)
        self.assertGreaterEqual(WINDOW_GEOMETRY[3], 720)
        self.assertLessEqual(WINDOW_GEOMETRY[3], 780)
        self.assertGreaterEqual(WINDOW_MIN_SIZE[0], 760)
        dispatcher = RecordingDispatcher()
        window, _kind = create_main_window(dispatcher, FakeUI())
        self.assertEqual(dispatcher.props["Geometry"], WINDOW_GEOMETRY)
        self.assertEqual(dispatcher.props["MinimumSize"], WINDOW_MIN_SIZE)
        self.assertEqual(window.MinimumSize, WINDOW_MIN_SIZE)
        self.assertTrue(window.resized)
        self.assertGreaterEqual(window.recalculated, 1)
        root = dispatcher.layout[0]
        self.assertEqual((root.get("spec") or {}).get("MinimumSize"), WINDOW_MIN_SIZE)
        stack = _find_by_id(dispatcher.layout, "Stack")
        stack_weight = (stack.get("spec") or {}).get("Weight") if isinstance(stack, dict) else getattr(stack, "Weight", None)
        self.assertEqual(stack_weight, 0)

    def test_apply_window_layout_resizes_and_recalculates(self):
        window = RecordingWindow([])
        self.assertTrue(apply_window_layout(window))
        self.assertEqual(window.MinimumSize, WINDOW_MIN_SIZE)
        self.assertEqual(window.Geometry[2:], WINDOW_GEOMETRY[2:])
        self.assertEqual(window.resized[-1], WINDOW_GEOMETRY[2:])
        self.assertEqual(window.recalculated, 1)

    def test_preview_panel_starts_hidden_and_batch_results_stay_compact(self):
        layout = build_main_layout(FakeUI())
        preview = _find_by_id(layout, "PreviewPanel")
        self.assertTrue((preview.get("spec") or {}).get("Hidden"))
        results = _find_by_id(layout, "BatchResults")
        results_weight = (results.get("spec") or {}).get("Weight") if isinstance(results, dict) else getattr(results, "Weight", None)
        results_min = (results.get("spec") or {}).get("MinimumSize") if isinstance(results, dict) else getattr(results, "MinimumSize", None)
        self.assertEqual(results_weight, 0)
        self.assertEqual(results_min, [0, 72])


if __name__ == "__main__":
    unittest.main()
