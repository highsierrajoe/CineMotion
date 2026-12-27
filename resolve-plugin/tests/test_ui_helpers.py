import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.ui import (
    APPEND_TO_TIMELINE_DEFAULT,
    append_checkbox_attrs,
    append_log_line,
    scroll_log_to_bottom,
    set_generation_controls,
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
            "Grab": FakeWidget(True),
            "Generate": FakeWidget(True),
            "Stop": FakeWidget(False),
            "Close": FakeWidget(True),
            "Feature": FakeWidget(True),
            "Move": FakeWidget(True),
            "Transition": FakeWidget(True),
            "TimelapseMotion": FakeWidget(True),
            "Season": FakeWidget(True),
            "Source": FakeWidget(True),
            "Workflow": FakeWidget(True),
            "Duration": FakeWidget(True),
            "Resolution": FakeWidget(True),
            "Mode": FakeWidget(True),
            "Model": FakeWidget(True),
            "Append": FakeWidget(True),
        }
        set_generation_controls(items, running=True)
        self.assertFalse(items["Generate"].Enabled)
        self.assertFalse(items["Grab"].Enabled)
        self.assertTrue(items["Stop"].Enabled)
        self.assertTrue(items["Close"].Enabled)

        set_generation_controls(items, running=False)
        self.assertTrue(items["Generate"].Enabled)
        self.assertTrue(items["Grab"].Enabled)
        self.assertFalse(items["Stop"].Enabled)
        self.assertTrue(items["Append"].Enabled)


if __name__ == "__main__":
    unittest.main()
