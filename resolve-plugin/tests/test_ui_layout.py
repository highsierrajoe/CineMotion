import inspect
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion.ui import (
    CAMERA_SOURCE_PLACEHOLDER,
    CAMERA_THUMB_HEIGHT,
    CAMERA_THUMB_WIDTH,
    CARD_STYLESHEET,
    IMAGE_SOURCE_PLACEHOLDER,
    RAMP_FIELDS,
    THUMB_STACK_DUAL,
    THUMB_STACK_SINGLE,
    WINDOW_GEOMETRY,
    WINDOW_MIN_SIZE,
    WINDOW_STYLESHEET,
    apply_effects_thumb_mode,
    in_out_thumb_texts,
    apply_window_layout,
    build_batch_page,
    build_camera_page,
    build_effects_page,
    build_main_layout,
    create_main_window,
    effects_thumb_stack_index,
    run_ui,
    tab_bar_label,
    window_creation_attrs,
)
from cinemotion.workflow import thumbnail_html
from cinemotion.workflow import (
    TAB_LABELS,
    TAB_RAMPS,
    WORKFLOW_IMAGE_MOVE_EFFECT,
    WORKFLOW_STATIC_EFFECT,
    WORKFLOW_VIDEO_EFFECT,
)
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
        self.assertNotIn("SetIn", ids)
        self.assertNotIn("SetOut", ids)
        self.assertNotIn("Set In @ Playhead", labels)
        self.assertNotIn("Set Out @ Playhead", labels)
        self.assertNotIn("DifferentOut", ids)
        self.assertNotIn("Use a different Out photo", labels)
        self.assertIn("BrowseSource", ids)
        self.assertIn("EffectsBrowseSource", ids)
        self.assertIn("Browse…", labels)
        self.assertIn("EffectsThumbStack", ids)
        self.assertIn("SourceThumb", ids)
        self.assertIn("CameraThumb", ids)
        self.assertIn("InThumb", ids)
        self.assertIn("OutThumb", ids)
        self.assertIn(IMAGE_SOURCE_PLACEHOLDER, labels)
        self.assertIn(CAMERA_SOURCE_PLACEHOLDER, labels)

    def test_speed_ramps_tab_controls_and_wiring(self):
        layout = build_main_layout(FakeUI())
        ids = _collect_ids(layout)
        source = inspect.getsource(run_ui)
        self.assertEqual(TAB_LABELS[TAB_RAMPS], "Speed Ramps")
        self.assertEqual(len(TAB_LABELS), 4)
        for widget_id in ("RampsPage", "RampCut", "RampList", "RampStatus"):
            self.assertIn(widget_id, ids)
        for button_id in ("RampCheck", "RampAdd", "RampClear", "RampApply", "RampClose"):
            self.assertIn(button_id, ids)
            self.assertIn(f'("{button_id}", ', source)
        self.assertNotIn("(0, 1, 2)", source)
        for field in RAMP_FIELDS:
            for widget_id in (field, f"{field}Down", f"{field}Up"):
                self.assertIn(widget_id, ids)
        for button_id in ("RampRedo", "RampReset", "RampInPlace", "RampWholeClip"):
            self.assertIn(button_id, ids)
            self.assertIn(f'("{button_id}", ', source)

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
        self.assertIn('stack.CurrentIndex = page', source)

    def test_speed_ramps_tab_has_no_ai_settings(self):
        layout = build_main_layout(FakeUI())
        generation, ramps = _find_by_id(layout, "BottomStack").children
        for control in ("Model", "Mode", "Resolution", "Log"):
            self.assertIsNotNone(_find_by_id(generation, control))
            self.assertIsNone(_find_by_id(ramps, control))
        self.assertIsNotNone(_find_by_id(ramps, "RampLog"))

    def test_no_group_holds_two_stacks(self):
        # Resolve merges sibling Stacks into one, which hides the pages of both.
        found = []

        def check(widget):
            if isinstance(widget, (list, tuple)):
                for child in widget:
                    check(child)
                return
            children = getattr(widget, "children", None) or []
            stacks = [child for child in children if str(getattr(child, "spec", {}).get("ID")).endswith("Stack")]
            found.extend(stacks)
            self.assertLessEqual(len(stacks), 1)
            check(children)

        check(build_main_layout(FakeUI()))
        self.assertGreaterEqual(len(found), 3)

    def test_tab_labels_escape_ampersand_for_qt_mnemonics(self):
        self.assertEqual(TAB_LABELS, ("Image to Video", "AI Effects", "Batch Bin", "Speed Ramps"))
        self.assertEqual(tab_bar_label("Stills & Video"), "Stills && Video")
        self.assertEqual(tab_bar_label("AI Effects"), "AI Effects")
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

    def test_effects_thumbnails_switch_between_single_and_dual_modes(self):
        layout = build_main_layout(FakeUI())
        stack = _find_by_id(layout, "EffectsThumbStack")
        self.assertIsNotNone(stack)
        children = getattr(stack, "children", None) or []
        self.assertEqual(len(children), 2)
        self.assertEqual(getattr(stack, "CurrentIndex", None), THUMB_STACK_SINGLE)
        self.assertEqual(effects_thumb_stack_index(WORKFLOW_IMAGE_MOVE_EFFECT), THUMB_STACK_SINGLE)
        self.assertEqual(effects_thumb_stack_index(WORKFLOW_STATIC_EFFECT), THUMB_STACK_SINGLE)
        self.assertEqual(effects_thumb_stack_index(WORKFLOW_VIDEO_EFFECT), THUMB_STACK_DUAL)

        items = {"EffectsThumbStack": stack}
        self.assertEqual(apply_effects_thumb_mode(items, WORKFLOW_IMAGE_MOVE_EFFECT), THUMB_STACK_SINGLE)
        self.assertEqual(stack.CurrentIndex, THUMB_STACK_SINGLE)
        self.assertEqual(apply_effects_thumb_mode(items, WORKFLOW_STATIC_EFFECT), THUMB_STACK_SINGLE)
        self.assertEqual(stack.CurrentIndex, THUMB_STACK_SINGLE)
        self.assertEqual(apply_effects_thumb_mode(items, WORKFLOW_VIDEO_EFFECT), THUMB_STACK_DUAL)
        self.assertEqual(stack.CurrentIndex, THUMB_STACK_DUAL)
        for workflow in (WORKFLOW_IMAGE_MOVE_EFFECT, WORKFLOW_STATIC_EFFECT):
            self.assertEqual(in_out_thumb_texts(None, None, workflow), ("Source", ""))
            in_text, out_text = in_out_thumb_texts("/tmp/a.png", None, workflow)
            self.assertIn("a.png", in_text)
            self.assertEqual(out_text, "")
        self.assertEqual(in_out_thumb_texts(None, None, WORKFLOW_VIDEO_EFFECT), ("In", "Out"))
        self.assertIn("b.png", in_out_thumb_texts("/tmp/a.png", "/tmp/b.png", WORKFLOW_VIDEO_EFFECT)[1])
        source = inspect.getsource(run_ui)
        self.assertIn("apply_effects_thumb_mode", source)
        self.assertNotIn("SetIn", source)
        self.assertNotIn("SetOut", source)
        self.assertNotIn("DifferentOut", source)
        self.assertNotIn("different_out", source)

    def test_camera_motion_source_card_has_confirmation_thumbnail(self):
        layout = build_camera_page(FakeUI(), "line")
        ids = _collect_ids(layout)
        labels = _collect_text(layout)
        self.assertIn("SourceCard", ids)
        self.assertIn("RefreshSource", ids)
        self.assertIn("BrowseSource", ids)
        self.assertIn("CameraThumb", ids)
        self.assertIn(CAMERA_SOURCE_PLACEHOLDER, labels)
        thumb = _find_by_id(layout, "CameraThumb")
        spec = thumb.get("spec") if isinstance(thumb, dict) else {
            "Text": getattr(thumb, "Text", None),
            "MinimumSize": getattr(thumb, "MinimumSize", None),
        }
        self.assertEqual(spec.get("Text"), "Source")
        self.assertEqual(spec.get("MinimumSize"), [CAMERA_THUMB_WIDTH, CAMERA_THUMB_HEIGHT])
        self.assertGreaterEqual(CAMERA_THUMB_WIDTH, 160)
        self.assertLessEqual(CAMERA_THUMB_WIDTH, 200)
        self.assertEqual(CAMERA_THUMB_HEIGHT, int(round(CAMERA_THUMB_WIDTH * 9 / 16)))
        source_card = _find_by_id(layout, "SourceCard")
        card_ids = _collect_ids(source_card)
        self.assertIn("CameraThumb", card_ids)
        self.assertLess(card_ids.index("SourceSummary"), card_ids.index("CameraThumb"))
        run_source = inspect.getsource(run_ui)
        self.assertIn('thumbnail_html(state.get("before"), width=CAMERA_THUMB_WIDTH)', run_source)
        self.assertIn('"CameraThumb"', run_source)
        self.assertIn('or "Source"', run_source)
        self.assertIn("detect_camera_source()", run_source)
        html = thumbnail_html("/tmp/camera-source.png", width=CAMERA_THUMB_WIDTH)
        self.assertIn('width="180"', html)
        self.assertIn("file:///tmp/camera-source.png", html)


if __name__ == "__main__":
    unittest.main()
