import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion.kling import clamp_duration
from cinemotion.resolve_bridge import (
    ResolveBridge,
    duration_seconds_from_frames,
    video_mark_range,
)
from cinemotion.ui import set_duration_value
from test_resolve_bridge import FakeClip, FakeProject, FakeResolve
from test_source_grab import ExportClip


class MarkedMediaClip(FakeClip):
    def __init__(self, path, frames=96, marks=None, name="source.mov"):
        super().__init__(0, frames, path)
        self._name = name
        self._frames = frames
        self._marks = marks or {"video": {}, "audio": {}}
        self.exported = []

    def GetName(self):
        return self._name

    def GetClipProperty(self):
        return {"File Path": self._path, "Type": "Video", "Frames": str(self._frames)}

    def GetMarkInOut(self):
        return self._marks

    def ExportFrame(self, offset, options):
        dest = options["filePath"]
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as handle:
            handle.write(f"media-{offset}".encode())
        self.exported.append(offset)
        return True


class InOutSelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = FakeProject(self.tmp.name)
        self.bridge = ResolveBridge(FakeResolve(self.project))

    def tearDown(self):
        self.tmp.cleanup()

    def test_video_mark_range_requires_both_in_and_out(self):
        self.assertEqual(video_mark_range({"video": {"in": 4, "out": 20}, "audio": {}}), (4, 20))
        self.assertIsNone(video_mark_range({"video": {}, "audio": {}}))
        self.assertIsNone(video_mark_range({"video": {"in": 4}, "audio": {}}))

    def test_source_viewer_marks_outrank_timeline_marks(self):
        clip = MarkedMediaClip(
            os.path.join(self.tmp.name, "hero.mov"),
            marks={"video": {"in": 8, "out": 31}, "audio": {}},
        )
        self.project.pool.selected = [clip]
        source = self.bridge.detect_source(prefer_video=True)
        self.assertEqual(source["kind"], "media-pool-marks")
        self.assertEqual(source["in_frame"], 8)
        self.assertEqual(source["out_frame"], 31)
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertEqual(clip.exported, [8, 31])
        self.assertTrue(os.path.exists(frames["before"]))
        self.assertEqual(self.bridge.source_duration_seconds(source), 1)

    def test_unmarked_media_pool_video_uses_first_and_last_frames(self):
        self.project.timeline.marks = {}
        self.project.timeline.selected = []
        clip = MarkedMediaClip(os.path.join(self.tmp.name, "plain.mov"), frames=49)
        self.project.pool.selected = [clip]
        source = self.bridge.detect_source(prefer_video=True)
        self.assertEqual(source["kind"], "media-pool")
        self.assertEqual(source["in_frame"], 0)
        self.assertEqual(source["out_frame"], 48)
        summary = self.bridge.source_summary(source)
        self.assertIn("Using full clip (mark I/O in Source Viewer and click Refresh to trim)", summary)

    def test_refresh_detects_source_viewer_marks_and_syncs_duration(self):
        clip = MarkedMediaClip(
            os.path.join(self.tmp.name, "hero.mov"),
            marks={"video": {"in": 8, "out": 31}, "audio": {}},
        )
        self.project.pool.selected = [clip]
        source = self.bridge.detect_source(prefer_video=True)
        self.assertEqual(source["kind"], "media-pool-marks")
        self.assertEqual(source["in_frame"], 8)
        self.assertEqual(source["out_frame"], 31)
        summary = self.bridge.source_summary(source)
        self.assertIn("Source Viewer In/Out", summary)
        self.assertIn("In 01:00:00:08", summary)
        self.assertIn("Out 01:00:01:07", summary)
        self.assertEqual(self.bridge.source_duration_seconds(source), 1)
        self.assertEqual(duration_seconds_from_frames(8, 31, 24), 1)
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertEqual(clip.exported, [8, 31])
        self.assertTrue(os.path.exists(frames["before"]))
        self.assertTrue(os.path.exists(frames["after"]))

    def test_auto_duration_clamps_to_model_bounds(self):
        seconds = duration_seconds_from_frames(0, 23, 24)
        self.assertEqual(seconds, 1)
        self.assertEqual(clamp_duration(seconds, "kling-4.0"), 3)
        long_span = duration_seconds_from_frames(0, 24 * 40, 24)
        self.assertEqual(clamp_duration(long_span, "kling-4.0"), 30)

    def test_set_duration_value_writes_compact_lineedit(self):
        class Line:
            kind = "LineEdit"
            Text = "3"

        items = {"EffectsDuration": Line()}
        self.assertEqual(set_duration_value(items, "EffectsDuration", 8, "kling-4.0"), 8)
        self.assertEqual(items["EffectsDuration"].Text, "8")


if __name__ == "__main__":
    unittest.main()
