import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion.ramp_panel import (
    RAMP_LIST_PLACEHOLDER,
    RampPanel,
    format_frames,
    parse_frames,
    settings_from_values,
)
from cinemotion.resolve_bridge import ResolveBridge
from cinemotion.speed_ramp import SpeedRampError
from test_speed_ramp import FakeApp, FakeItem, FakeTimeline


class RampPanelTests(unittest.TestCase):
    def setUp(self):
        self.items = [FakeItem(name, 86400 + 48 * index, 48) for index, name in enumerate("abcd")]
        self.timeline = FakeTimeline("Edit", self.items)
        self.app = FakeApp(self.timeline)
        self.panel = RampPanel(lambda: ResolveBridge(self.app))
        self.panel.in_place = False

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
        self.assertIn("Updated in the list", self.panel.add())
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

    def test_typed_frames(self):
        for text, value in (("+2", 2), ("-3", -3), ("−3", -3), ("4", 4), ("", 0), ("abc", 0), ("- 5 f", -5), ("500", 99)):
            self.assertEqual(parse_frames(text), value)
        self.assertEqual([format_frames(value) for value in (2, 0, -3)], ["+2", "0", "-3"])

    def test_settings_change_speeds_and_are_saved_with_each_cut(self):
        self.panel.settings = settings_from_values([-2, 0, 0, 5])
        self.assertIn("up to about 1900%", self.panel.add())
        self.park(6)
        self.panel.settings = settings_from_values([0, 0, 0, 0])
        self.panel.add()
        self.assertEqual(
            self.panel.list_text(),
            "1. 01:00:02:00  a → b  [first -2 / 0, second 0 / +5]\n2. 01:00:06:00  c → d",
        )

    def test_limits_are_explained(self):
        self.panel.settings = settings_from_values([0, 0, -9, 0])
        self.assertIn("Second clip position can only go from -2 to +39 here, so -2 is used.", self.panel.check())

    def test_redo_replaces_an_untouched_timeline(self):
        self.panel.apply()
        self.panel.settings = settings_from_values([2, 0, 0, 0])
        message = self.panel.redo()
        self.assertIn("Now in: Edit whip", message)
        self.assertEqual([timeline.name for timeline in self.app.timelines], ["Edit", "Edit whip"])
        self.assertIs(self.app.current, self.app.timelines[1])
        self.assertEqual(self.app.page, "cut")
        self.panel.redo()
        self.assertEqual(len(self.app.timelines), 2)
        songs = [clip for clip in self.app.folder.clips if clip.kind == "Audio"]
        self.assertEqual([song.usage for song in songs], ["1"])

    def test_changing_settings_after_apply_previews_the_redo(self):
        self.panel.apply()
        self.app.current.items[0].speed = self.app.current.items[1].speed = 250.0
        self.panel.settings = settings_from_values([2, 0, 0, 0])
        text = self.panel.check()
        self.assertIn("up to about 975%", text)
        self.assertIn("Click Redo Whip", text)
        self.app.current.timecode = "01:00:06:00"
        self.assertNotIn("Redo", self.panel.check())

    def test_redo_keeps_a_timeline_the_user_edited(self):
        self.panel.apply()
        self.app.current.items[2].name = "graded"
        message = self.panel.redo()
        self.assertIn("Kept Edit whip because you changed it", message)
        self.assertEqual([timeline.name for timeline in self.app.timelines], ["Edit", "Edit whip", "Edit whip 2"])

    def test_redo_keeps_a_timeline_with_a_new_grade(self):
        self.panel.apply()
        self.app.current.look = "warmer"
        self.assertIn("Kept Edit whip", self.panel.redo())

    def test_redo_changes_only_the_nearest_whip(self):
        for seconds in (2, 6):
            self.park(seconds)
            self.panel.add()
        self.panel.apply()
        self.app.current.timecode = "01:00:06:10"
        self.panel.settings = settings_from_values([4, 0, 0, 0])
        self.assertIn("Redid 01:00:06:00", self.panel.redo())
        self.assertEqual([saved.settings.outgoing.position for saved in self.panel._last.cuts], [0, 4])

    def test_redo_needs_a_whip_and_its_timeline(self):
        with self.assertRaisesRegex(SpeedRampError, "no whip to redo"):
            self.panel.redo()
        self.panel.apply()
        self.app.current = self.timeline
        with self.assertRaisesRegex(SpeedRampError, "Open Edit whip first"):
            self.panel.redo()


if __name__ == "__main__":
    unittest.main()
