import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.prefs import DEFAULT_PREFS, load_prefs, save_prefs


class PrefsTests(unittest.TestCase):
    def test_defaults_and_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "prefs.json")
            loaded = load_prefs(path)
            self.assertEqual(loaded["model"], "kling-4.0")
            self.assertEqual(loaded["resolution"], "1080p")
            self.assertEqual(loaded["duration"], 3)
            self.assertFalse(loaded["preview"])
            save_prefs({**DEFAULT_PREFS, "model": "kling-4.0-flash", "preview": True, "duration": 7}, path)
            again = load_prefs(path)
            self.assertEqual(again["model"], "kling-4.0-flash")
            self.assertTrue(again["preview"])
            self.assertEqual(again["duration"], 7)
            self.assertEqual(again["ramp"], [0, 0, 0, 0])
            save_prefs({**DEFAULT_PREFS, "ramp": [2, -3, 0, 1]}, path)
            self.assertEqual(load_prefs(path)["ramp"], [2, -3, 0, 1])
            self.assertFalse(load_prefs(path)["ramp_whole_clip"])
            self.assertEqual(load_prefs(path)["ramp_whole"], [0, 0, 0, 0])
            save_prefs({**DEFAULT_PREFS, "ramp_whole_clip": True}, path)
            self.assertTrue(load_prefs(path)["ramp_whole_clip"])
            save_prefs({**DEFAULT_PREFS, "ramp": [2, "x"]}, path)
            self.assertEqual(load_prefs(path)["ramp"], [0, 0, 0, 0])


if __name__ == "__main__":
    unittest.main()
