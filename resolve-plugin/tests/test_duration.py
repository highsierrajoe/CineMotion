import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.kling import (
    DEFAULT_DURATION,
    KlingClient,
    clamp_duration,
    duration_bounds,
    duration_label,
    normalize_duration,
)
from cinemotion.ui import (
    DURATION_KIND_COMBO,
    DURATION_KIND_LINE,
    DURATION_LINE_MAX_SIZE,
    DURATION_LINE_MIN_SIZE,
    build_main_layout,
    configure_duration_widget,
    create_main_window,
    duration_field_label,
    duration_line_attrs,
    duration_widget_candidates,
    read_duration_widget,
    set_duration_value,
)


class FakeWidget:
    def __init__(self, spec=None, kind="widget"):
        spec = spec or {}
        self.kind = kind
        self.ID = spec.get("ID")
        self.Text = spec.get("Text", "")
        self.PlaceholderText = spec.get("PlaceholderText", "")
        self.Value = spec.get("Value", 0)
        self.Minimum = spec.get("Minimum", 0)
        self.Maximum = spec.get("Maximum", 99)
        self.SingleStep = spec.get("SingleStep", 1)
        self.Suffix = spec.get("Suffix", "")
        self.Alignment = spec.get("Alignment")
        self.MinimumSize = spec.get("MinimumSize")
        self.MaximumSize = spec.get("MaximumSize")
        self.Events = spec.get("Events")
        self.CurrentText = ""
        self.items = []
        if kind == "ComboBox":
            self.AddItems = self._add_items
            self.Clear = self._clear

    def _add_items(self, values):
        self.items.extend(values)
        if values and not self.CurrentText:
            self.CurrentText = values[0]

    def _clear(self):
        self.items = []
        self.CurrentText = ""


class FakeUI:
    def __init__(self, line_edit=True):
        self.line_edit = line_edit

    def VGroup(self, spec, children=None):
        return {"kind": "VGroup", "spec": spec, "children": children or []}

    def HGroup(self, spec, children=None):
        return {"kind": "HGroup", "spec": spec, "children": children or []}

    def Label(self, spec):
        return FakeWidget(spec, kind="Label")

    def ComboBox(self, spec):
        return FakeWidget(spec, kind="ComboBox")

    def CheckBox(self, spec):
        return FakeWidget(spec, kind="CheckBox")

    def TextEdit(self, spec):
        return FakeWidget(spec, kind="TextEdit")

    def LineEdit(self, spec):
        if not self.line_edit:
            raise AttributeError("LineEdit")
        return FakeWidget(spec, kind="LineEdit")

    def TabBar(self, spec):
        return FakeWidget(spec, kind="TabBar")

    def Stack(self, spec, children=None):
        widget = FakeWidget(spec, kind="Stack")
        widget.children = children or []
        return widget

    def Button(self, spec):
        return FakeWidget(spec, kind="Button")

    def SpinBox(self, spec):
        if not self.spin_box:
            raise AttributeError("SpinBox")
        return FakeWidget(spec, kind="SpinBox")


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


class FakeDispatcher:
    def __init__(self, reject_line=False):
        self.reject_line = reject_line
        self.attempts = []

    def _contains_line(self, node):
        if isinstance(node, list):
            return any(self._contains_line(child) for child in node)
        if isinstance(node, dict):
            return self._contains_line(node.get("children") or [])
        if getattr(node, "kind", None) == "LineEdit" and getattr(node, "ID", None) in {
            "Duration",
            "EffectsDuration",
            "BatchDuration",
        }:
            return True
        return self._contains_line(getattr(node, "children", None) or [])

    def AddWindow(self, props, layout):
        line = self._contains_line(layout)
        self.attempts.append("line" if line else "combo")
        if line and self.reject_line:
            raise RuntimeError("unknown widget LineEdit")
        return FakeWindow(layout)


class DurationHelperTests(unittest.TestCase):
    def test_default_duration_is_three_seconds(self):
        self.assertEqual(DEFAULT_DURATION, 3)
        self.assertEqual(duration_bounds("kling-4.0")["default"], 3)
        self.assertEqual(duration_line_attrs()["Text"], "3")
        self.assertEqual(duration_field_label("kling-4.0"), "Duration (3–30s)")
        self.assertEqual(duration_label("kling-4.5-preview"), "3–45s")
        self.assertEqual(duration_label("kling-4.0-flash"), "3–20s")
        self.assertEqual(duration_label("kling-3.0"), "3–15s")
        self.assertEqual(duration_label("kling-2.6"), "5 or 10s")

    def test_arbitrary_valid_durations_are_kept(self):
        for duration in (3, 4, 6, 7, 8, 10, 18, 30):
            self.assertEqual(normalize_duration(duration, "kling-4.0"), duration)
        self.assertEqual(normalize_duration(45, "kling-4.5-preview"), 45)
        self.assertEqual(normalize_duration(20, "kling-4.0-flash"), 20)

    def test_out_of_range_values_clamp_to_the_model_bounds(self):
        self.assertEqual(clamp_duration(1, "kling-4.0"), 3)
        self.assertEqual(clamp_duration(31, "kling-4.0"), 30)
        self.assertEqual(clamp_duration(25, "kling-4.0-flash"), 20)
        self.assertEqual(clamp_duration(7, "kling-2.6"), 5)
        self.assertEqual(clamp_duration(9, "kling-2.6"), 10)
        self.assertEqual(clamp_duration(None, "kling-4.0"), 3)


class DurationUiTests(unittest.TestCase):
    def test_layout_uses_lineedit_with_three_second_default(self):
        ui = FakeUI(line_edit=True)
        self.assertEqual(duration_widget_candidates(ui)[0], DURATION_KIND_LINE)
        layout = build_main_layout(ui, duration_kind=DURATION_KIND_LINE)
        window = FakeWindow(layout)
        duration = window.GetItems()["Duration"]
        self.assertEqual(duration.kind, "LineEdit")
        self.assertEqual(duration.Text, "3")
        self.assertEqual(duration.PlaceholderText, "3")
        self.assertEqual(duration.Alignment, {"AlignHCenter": True, "AlignVCenter": True})
        self.assertEqual(duration_line_attrs()["MinimumSize"], [52, 28])
        self.assertEqual(duration_line_attrs()["MaximumSize"], [58, 32])
        self.assertEqual(DURATION_LINE_MIN_SIZE, [52, 28])
        self.assertEqual(DURATION_LINE_MAX_SIZE, [58, 32])
        self.assertIn("color: #f2f2f2", duration_line_attrs()["StyleSheet"])
        self.assertEqual(window.GetItems()["DurationLabel"].Text, "Duration (3–30s)")
        self.assertEqual(window.GetItems()["EffectsDuration"].Text, "3")
        self.assertEqual(window.GetItems()["BatchDuration"].Text, "3")
        self.assertNotEqual(duration.kind, "SpinBox")

    def test_typed_duration_is_read_and_clamped_per_model(self):
        widget = FakeWidget({"ID": "Duration", "Text": "8"}, kind="LineEdit")
        self.assertEqual(read_duration_widget(widget, "kling-4.0"), 8)
        widget.Text = "45"
        self.assertEqual(read_duration_widget(widget, "kling-4.5-preview"), 45)
        widget.Text = "31"
        self.assertEqual(read_duration_widget(widget, "kling-4.0"), 30)
        widget.Text = "abc"
        self.assertEqual(read_duration_widget(widget, "kling-4.0"), 3)

    def test_switching_models_updates_label_and_clamps_text(self):
        items = {
            "Duration": FakeWidget({"ID": "Duration", "Text": "28"}, kind="LineEdit"),
            "DurationLabel": FakeWidget({"ID": "DurationLabel", "Text": "Duration (3–30s)"}, kind="Label"),
        }
        clamped = configure_duration_widget(items, "kling-4.0-flash", DURATION_KIND_LINE)
        self.assertEqual(clamped, 20)
        self.assertEqual(items["Duration"].Text, "20")
        self.assertEqual(items["DurationLabel"].Text, "Duration (3–20s)")

        configure_duration_widget(items, "kling-4.5-preview", DURATION_KIND_LINE)
        items["Duration"].Text = "45"
        self.assertEqual(configure_duration_widget(items, "kling-4.5-preview", DURATION_KIND_LINE), 45)
        self.assertEqual(items["Duration"].Text, "45")
        self.assertEqual(items["DurationLabel"].Text, "Duration (3–45s)")

        configure_duration_widget(items, "kling-2.6", DURATION_KIND_LINE)
        self.assertIn(items["Duration"].Text, ("5", "10"))
        self.assertEqual(items["DurationLabel"].Text, "Duration (5 or 10s)")

    def test_lineedit_rejection_falls_back_to_combo(self):
        ui = FakeUI(line_edit=True)
        dispatcher = FakeDispatcher(reject_line=True)
        window, _kind = create_main_window(dispatcher, ui)
        self.assertEqual(dispatcher.attempts[0], "line")
        self.assertIn("combo", dispatcher.attempts)
        self.assertEqual(window.GetItems()["Duration"].kind, "ComboBox")
        self.assertEqual(getattr(window, "_cinemotion_duration_kind"), DURATION_KIND_COMBO)

    def test_configure_duration_widget_rewrites_invalid_text_to_default(self):
        widget = FakeWidget({"ID": "Duration", "Text": ""}, kind="LineEdit")
        items = {
            "Duration": widget,
            "DurationLabel": FakeWidget({"ID": "DurationLabel", "Text": ""}, kind="Label"),
        }
        clamped = configure_duration_widget(items, "kling-4.0", DURATION_KIND_LINE)
        self.assertEqual(clamped, 3)
        self.assertEqual(widget.Text, "3")

    def test_set_duration_value_writes_lineedit_text(self):
        items = {"EffectsDuration": FakeWidget({"ID": "EffectsDuration", "Text": "3"}, kind="LineEdit")}
        self.assertEqual(set_duration_value(items, "EffectsDuration", 8, "kling-4.0"), 8)
        self.assertEqual(items["EffectsDuration"].Text, "8")
        self.assertEqual(set_duration_value(items, "EffectsDuration", 99, "kling-4.0"), 30)
        self.assertEqual(items["EffectsDuration"].Text, "30")


class DurationClientForwardingTests(unittest.TestCase):
    def test_direct_kling_client_forwards_custom_duration(self):
        calls = []

        def opener(request, timeout=60):
            import json
            calls.append(json.loads(request.data.decode()))
            class Response:
                status = 200
                def read(self_inner):
                    return b'{"code":0,"data":{"id":"abc","status":"submitted"}}'
                def __enter__(self_inner):
                    return self_inner
                def __exit__(self_inner, *args):
                    return False
            return Response()

        client = KlingClient(api_key="secret", base_url="https://example.test", opener=opener)
        client.create_image_to_video("startb64", "slow dolly in", duration=7, resolution="1080p")
        self.assertEqual(calls[0]["settings"]["duration"], 7)

        client.create_image_to_video("startb64", "slow dolly in", resolution="1080p")
        self.assertEqual(calls[1]["settings"]["duration"], 3)


if __name__ == "__main__":
    unittest.main()
