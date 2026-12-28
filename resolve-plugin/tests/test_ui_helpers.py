import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.ui import (
    APPEND_TO_TIMELINE_DEFAULT,
    CARD_STYLESHEET,
    DURATION_LINE_MIN_SIZE,
    WINDOW_MIN_SIZE,
    append_checkbox_attrs,
    append_log_line,
    duration_line_attrs,
    scroll_log_to_bottom,
    set_generation_controls,
    set_widget_hidden,
    tab_bar_label,
    window_creation_attrs,
)


class FakeLog:
    def __init__(self, text=""):
        self.PlainText = text
        self.appended = []
        self.cursor_moves = []
        self.ensured = 0
        self.CursorPosition = 0

    def Append(self, message):
        self.appended.append(message)
        current = self.PlainText or ""
        self.PlainText = (current + "\n" + message).strip()

    def MoveCursor(self, operation, mode=None):
        self.cursor_moves.append((operation, mode))
        self.CursorPosition = len(self.PlainText or "")

    def EnsureCursorVisible(self):
        self.ensured += 1


class FakePlainTextLog:
    def __init__(self, text=""):
        self.PlainText = text
        self.CursorPosition = 0
        self.ensured = 0

    def EnsureCursorVisible(self):
        self.ensured += 1


class FakeWidget:
    def __init__(self, enabled=True):
        self.Enabled = enabled


class LogScrollTests(unittest.TestCase):
    def test_append_uses_textedit_append_and_scrolls_to_newest_line(self):
        log = FakeLog("Ready")
        append_log_line(log, "Status: processing (50)")
        self.assertEqual(log.appended, ["Status: processing (50)"])
        self.assertIn("Status: processing (50)", log.PlainText)
        self.assertEqual(log.cursor_moves[-1][0], "End")
        self.assertGreaterEqual(log.ensured, 1)
        self.assertEqual(log.CursorPosition, len(log.PlainText))

    def test_plaintext_fallback_still_scrolls_to_bottom(self):
        log = FakePlainTextLog("Ready")
        append_log_line(log, "Newest entry")
        self.assertTrue(log.PlainText.endswith("Newest entry"))
        self.assertEqual(log.CursorPosition, len(log.PlainText))
        self.assertGreaterEqual(log.ensured, 1)

    def test_scroll_log_to_bottom_is_safe_without_fusion_methods(self):
        class Bare:
            __slots__ = ("PlainText",)

            def __init__(self):
                self.PlainText = "hello"

        self.assertFalse(scroll_log_to_bottom(Bare()))
        self.assertFalse(scroll_log_to_bottom(None))


class AppendDefaultTests(unittest.TestCase):
    def test_append_checkbox_is_checked_by_default(self):
        attrs = append_checkbox_attrs()
        self.assertTrue(APPEND_TO_TIMELINE_DEFAULT)
        self.assertTrue(attrs["Checked"])
        self.assertEqual(attrs["ID"], "Append")
        self.assertIn("timeline", attrs["Text"].lower())


class GenerationControlTests(unittest.TestCase):
    def test_stop_enables_only_while_running_and_controls_reenable_afterward(self):
        items = {
            "RefreshSource": FakeWidget(True),
            "Generate": FakeWidget(True),
            "Stop": FakeWidget(False),
            "Close": FakeWidget(True),
            "Move": FakeWidget(True),
            "EffectPreset": FakeWidget(True),
            "EffectsMove": FakeWidget(True),
            "EffectsWorkflow": FakeWidget(True),
            "Duration": FakeWidget(True),
            "Resolution": FakeWidget(True),
            "Mode": FakeWidget(True),
            "Model": FakeWidget(True),
            "Append": FakeWidget(True),
        }
        set_generation_controls(items, running=True)
        self.assertFalse(items["Generate"].Enabled)
        self.assertFalse(items["RefreshSource"].Enabled)
        self.assertTrue(items["Stop"].Enabled)
        self.assertTrue(items["Close"].Enabled)

        set_generation_controls(items, running=False)
        self.assertTrue(items["Generate"].Enabled)
        self.assertTrue(items["RefreshSource"].Enabled)
        self.assertFalse(items["Stop"].Enabled)
        self.assertTrue(items["Append"].Enabled)


class ResolveUiHelperTests(unittest.TestCase):
    def test_tab_bar_label_escapes_ampersands(self):
        self.assertEqual(tab_bar_label("AI Effects & Transitions"), "AI Effects && Transitions")
        self.assertEqual(tab_bar_label("Batch Bin"), "Batch Bin")

    def test_card_stylesheet_resets_child_labels(self):
        self.assertIn("QWidget", CARD_STYLESHEET)
        self.assertIn("QLabel", CARD_STYLESHEET)
        self.assertIn("background: transparent", CARD_STYLESHEET)
        self.assertIn("border: none", CARD_STYLESHEET)

    def test_duration_line_attrs_keep_text_and_compact_size(self):
        attrs = duration_line_attrs()
        self.assertEqual(attrs["Text"], "3")
        self.assertEqual(attrs["MinimumSize"], DURATION_LINE_MIN_SIZE)
        self.assertEqual(attrs["MinimumSize"], [52, 28])
        self.assertLessEqual(attrs["MaximumSize"][0], 58)
        self.assertEqual(attrs["Alignment"]["AlignHCenter"], True)

    def test_window_creation_attrs_include_geometry_and_minimum_size(self):
        attrs = window_creation_attrs()
        self.assertEqual(attrs["ID"], "CineMotionWin")
        self.assertEqual(attrs["MinimumSize"], WINDOW_MIN_SIZE)
        self.assertEqual(len(attrs["Geometry"]), 4)

    def test_set_widget_hidden_toggles_preview_panel(self):
        class Panel:
            Hidden = False
            Visible = True

        panel = Panel()
        set_widget_hidden(panel, True)
        self.assertTrue(panel.Hidden)
        self.assertFalse(panel.Visible)


if __name__ == "__main__":
    unittest.main()

