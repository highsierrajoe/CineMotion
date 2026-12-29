import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion.ramp_panel import RAMP_LIST_PLACEHOLDER, RampPanel
from cinemotion.resolve_bridge import ResolveBridge
from cinemotion.speed_ramp import SpeedRampError
from test_speed_ramp import FakeApp, FakeItem, FakeTimeline


class RampPanelTests(unittest.TestCase):
    def setUp(self):
        self.items = [FakeItem(name, 86400 + 48 * index, 48) for index, name in enumerate("abcd")]
        self.timeline = FakeTimeline("Edit", self.items)
        self.app = FakeApp(self.timeline)
        self.panel = RampPanel(lambda: ResolveBridge(self.app))

    def park(self, seconds):
        self.timeline.timecode = f"01:00:{seconds:02d}:00"

    def test_check_describes_the_nearest_cut(self):
        text = self.panel.check()
        self.assertIn("01:00:02:00  a → b", text)
        self.assertIn("1300%", text)
        self.assertNotIn("Warning", text)

    def test_one_click_applies_the_nearest_cut(self):
        done, message = self.panel.apply()
        self.assertTrue(done)
        self.assertIn("Added 1 whip in a new timeline: Edit whip", message)
        self.assertIn("Your original is unchanged: Edit", message)

    def test_list_applies_several_cuts_to_one_timeline(self):
        self.park(6)
        self.panel.add()
        self.park(2)
        self.panel.add()
        self.assertEqual(self.panel.list_text(), "1. 01:00:02:00  a → b\n2. 01:00:06:00  c → d")
        self.assertIn("Already in the list", self.panel.add())
        done, message = self.panel.apply()
        self.assertTrue(done)
        self.assertIn("2 whips", message)
        self.assertEqual(len(self.app.timelines), 2)
        self.assertEqual(self.panel.list_text(), RAMP_LIST_PLACEHOLDER)

    def test_neighboring_whips_are_refused_when_added(self):
        self.panel.add()
        self.park(4)
        with self.assertRaisesRegex(SpeedRampError, "b is already in another whip"):
            self.panel.add()

    def test_short_clip_needs_a_second_click(self):
        self.items[0].spare = 25
        done, message = self.panel.apply()
        self.assertFalse(done)
        self.assertIn("500%", message)
        self.assertIn("Click Apply Whips again", message)
        self.assertEqual(len(self.app.timelines), 1)
        self.assertTrue(self.panel.apply()[0])

    def test_warning_already_shown_by_check_is_not_repeated(self):
        self.items[0].spare = 25
        self.panel.check()
        self.assertTrue(self.panel.apply()[0])

    def test_edited_or_switched_timelines_do_not_use_an_old_list(self):
        self.panel.add()
        self.items[0].name = "z"
        with self.assertRaisesRegex(SpeedRampError, "This cut has changed"):
            self.panel.apply()
        self.app.current = FakeTimeline("Other", self.items)
        with self.assertRaisesRegex(SpeedRampError, "list was cleared"):
            self.panel.apply()
        self.assertEqual(len(self.app.timelines), 1)

    def test_refusals_name_the_cut(self):
        self.items[0].speed = -100.0
        with self.assertRaisesRegex(SpeedRampError, "a → b\na already has a speed change"):
            self.panel.check()


if __name__ == "__main__":
    unittest.main()
