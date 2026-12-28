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
    DURATION_KIND_SPIN,
    build_main_layout,
    configure_duration_widget,
    create_main_window,
    duration_field_label,
    duration_spin_attrs,
    duration_widget_candidates,
    read_duration_widget,
)


class FakeWidget:
    def __init__(self, spec=None, kind="widget"):
        spec = spec or {}
        self.kind = kind
        self.ID = spec.get("ID")
        self.Text = spec.get("Text", "")
        self.Value = spec.get("Value", 0)
        self.Minimum = spec.get("Minimum", 0)
        self.Maximum = spec.get("Maximum", 99)
        self.SingleStep = spec.get("SingleStep", 1)
        self.Suffix = spec.get("Suffix", "")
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
    def __init__(self, spin_box=True):
        self.spin_box = spin_box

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
    def __init__(self, reject_spin=False):
        self.reject_spin = reject_spin
        self.attempts = []

    def _contains_spin(self, node):
        if isinstance(node, list):
            return any(self._contains_spin(child) for child in node)
        if isinstance(node, dict):
            return self._contains_spin(node.get("children") or [])
        if getattr(node, "kind", None) == "SpinBox":
            return True
        return self._contains_spin(getattr(node, "children", None) or [])

    def AddWindow(self, props, layout):
        spin = self._contains_spin(layout)
        self.attempts.append("spin" if spin else "combo")
        if spin and self.reject_spin:
            raise RuntimeError("unknown widget SpinBox")
        return FakeWindow(layout)


class DurationHelperTests(unittest.TestCase):
    def test_default_duration_is_three_seconds(self):
        self.assertEqual(DEFAULT_DURATION, 3)
        self.assertEqual(duration_bounds("kling-4.0")["default"], 3)
        self.assertEqual(duration_spin_attrs()["Value"], 3)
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
    def test_layout_uses_spinbox_with_three_second_default(self):
        ui = FakeUI(spin_box=True)
        self.assertEqual(duration_widget_candidates(ui)[0], DURATION_KIND_SPIN)
        layout = build_main_layout(ui, duration_kind=DURATION_KIND_SPIN)
        window = FakeWindow(layout)
        duration = window.GetItems()["Duration"]
        self.assertEqual(duration.kind, "SpinBox")
        self.assertEqual(duration.Minimum, 3)
        self.assertEqual(duration.Maximum, 30)
        self.assertEqual(duration.Value, 3)
        self.assertEqual(duration.Suffix, "")
        self.assertEqual(duration.Value, 3)
        self.assertEqual(duration_spin_attrs()["MinimumSize"], [58, 28])
        self.assertEqual(duration_spin_attrs()["MaximumSize"], [68, 32])
        self.assertIn("color: #f2f2f2", duration_spin_attrs()["StyleSheet"])
        self.assertEqual(window.GetItems()["DurationLabel"].Text, "Duration (3–30s)")
        self.assertEqual(window.GetItems()["EffectsDuration"].Value, 3)
        self.assertEqual(window.GetItems()["BatchDuration"].Value, 3)

    def test_switching_models_updates_max_and_clamps_value(self):
        items = {
            "Duration": FakeWidget({"ID": "Duration", "Value": 28, "Minimum": 3, "Maximum": 30}, kind="SpinBox"),
            "DurationLabel": FakeWidget({"ID": "DurationLabel", "Text": "Duration (3–30s)"}, kind="Label"),
        }
        clamped = configure_duration_widget(items, "kling-4.0-flash", DURATION_KIND_SPIN)
        self.assertEqual(clamped, 20)
        self.assertEqual(items["Duration"].Maximum, 20)
        self.assertEqual(items["Duration"].Value, 20)
        self.assertEqual(items["Duration"].Suffix, "")
        self.assertEqual(items["DurationLabel"].Text, "Duration (3–20s)")

        configure_duration_widget(items, "kling-2.6", DURATION_KIND_SPIN)
        self.assertEqual(items["Duration"].Minimum, 5)
        self.assertEqual(items["Duration"].Maximum, 10)
        self.assertIn(items["Duration"].Value, (5, 10))
        self.assertEqual(items["DurationLabel"].Text, "Duration (5 or 10s)")

    def test_spinbox_rejection_falls_back_to_combo(self):
        ui = FakeUI(spin_box=True)
        dispatcher = FakeDispatcher(reject_spin=True)
        window, _kind = create_main_window(dispatcher, ui)
        self.assertEqual(dispatcher.attempts[0], "spin")
        self.assertIn("combo", dispatcher.attempts)
        self.assertEqual(window.GetItems()["Duration"].kind, "ComboBox")
        self.assertEqual(getattr(window, "_cinemotion_duration_kind"), DURATION_KIND_COMBO)

    def test_read_duration_widget_uses_spinbox_value(self):
        widget = FakeWidget({"ID": "Duration", "Value": 7}, kind="SpinBox")
        self.assertEqual(read_duration_widget(widget, "kling-4.0"), 7)

    def test_configure_duration_widget_keeps_numeric_value_visible_with_suffix(self):
        widget = FakeWidget({"ID": "Duration", "Value": 0, "Minimum": 0, "Maximum": 99, "Suffix": ""}, kind="SpinBox")
        items = {
            "Duration": widget,
            "DurationLabel": FakeWidget({"ID": "DurationLabel", "Text": ""}, kind="Label"),
        }
        clamped = configure_duration_widget(items, "kling-4.0", DURATION_KIND_SPIN)
        self.assertEqual(clamped, 3)
        self.assertEqual(widget.Value, 3)
        self.assertEqual(widget.Suffix, "")
        self.assertEqual(widget.Minimum, 3)
        self.assertEqual(widget.Maximum, 30)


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
