import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion.resolve_bridge import ResolveBridge, unique_frame_path
from test_resolve_bridge import FakeClip, FakeFolder, FakeMediaPool, FakeProject, FakeResolve, FakeTimeline


class ExportClip(FakeClip):
    def __init__(self, start, end, path=None, name="clip"):
        super().__init__(start, end, path)
        self._name = name
        self.exported = []

    def GetName(self):
        return self._name

    def GetDuration(self):
        return self._end - self._start

    def ExportFrame(self, offset, options):
        dest = options["filePath"]
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as handle:
            handle.write(f"frame-{offset}".encode())
        self.exported.append((offset, dest))
        return True

    def GetMediaPoolItem(self):
        return None


class NestedFolder(FakeFolder):
    def __init__(self, name="Master", clips=None):
        super().__init__(name)
        self._clips = clips or []

    def GetClipList(self):
        return self._clips


class SourceGrabTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = FakeProject(self.tmp.name)
        self.bridge = ResolveBridge(FakeResolve(self.project))

    def tearDown(self):
        self.tmp.cleanup()

    def test_unique_frame_paths_never_reuse_before_after_names(self):
        first = unique_frame_path(self.tmp.name, "hero", "in")
        second = unique_frame_path(self.tmp.name, "hero", "in")
        self.assertNotEqual(first, second)
        self.assertNotIn("before.png", first)
        self.assertNotIn("after.png", first)

    def test_detects_timeline_marks_before_playhead_clip(self):
        source = self.bridge.detect_source()
        self.assertEqual(source["kind"], "timeline-marks")
        self.assertEqual(source["in_frame"], 10)
        self.assertEqual(source["out_frame"], 40)

    def test_export_frame_grabs_clip_in_and_out_without_moving_playhead(self):
        timeline = self.project.timeline
        timeline.marks = {}
        clip = ExportClip(100, 148, name="Living Room")
        timeline.GetCurrentVideoItem = lambda: clip
        timeline.GetSelectedClips = lambda: []
        source = self.bridge.detect_source()
        self.assertEqual(source["kind"], "timeline-clip")
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertTrue(os.path.exists(frames["before"]))
        self.assertTrue(os.path.exists(frames["after"]))
        self.assertEqual(clip.exported[0][0], 0)
        self.assertEqual(clip.exported[1][0], 47)
        self.assertEqual(timeline.timecode, "01:00:00:00")
        self.assertNotEqual(os.path.basename(frames["before"]), "before.png")

    def test_falls_back_to_selected_clip_when_playhead_item_is_missing(self):
        timeline = self.project.timeline
        timeline.marks = {}
        clip = ExportClip(10, 20, name="Selected")
        timeline.GetCurrentVideoItem = lambda: None
        timeline.GetSelectedClips = lambda: [clip]
        source = self.bridge.detect_source()
        self.assertEqual(source["name"], "Selected")

    def test_media_pool_still_uses_file_path(self):
        self.project.timeline = None
        self.project.GetCurrentTimeline = lambda: None
        still_path = os.path.join(self.tmp.name, "still.jpg")
        with open(still_path, "wb") as handle:
            handle.write(b"jpg")
        clip = FakeClip(0, 1, still_path)
        clip.GetClipProperty = lambda: {"File Path": still_path, "Type": "Still"}
        clip.GetName = lambda: "still.jpg"
        self.project.pool.selected = [clip]
        source = self.bridge.detect_source()
        self.assertTrue(source["still"])
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertEqual(frames["before"], still_path)

    def test_lists_nested_bins_as_paths_and_counts_stills(self):
        root = NestedFolder("Master")
        exterior = NestedFolder("Exterior Photos", [
            FakeClip(0, 1, "/tmp/a.jpg"),
        ])
        exterior.GetClipList = lambda: [
            type("C", (), {"GetClipProperty": lambda self: {"File Path": "/tmp/a.jpg", "Type": "Still"}, "GetName": lambda self: "a.jpg"})()
        ]
        root._subs = [exterior]
        self.project.pool.root = root
        bins = self.bridge.list_bins()
        paths = [item["path"] for item in bins]
        self.assertIn("Master", paths)
        self.assertIn("Master / Exterior Photos", paths)
        stills = self.bridge.stills_in_folder(exterior)
        self.assertEqual(len(stills), 1)

    def test_import_restores_previous_media_pool_folder(self):
        previous = FakeFolder("Selects")
        self.project.pool.current = previous
        self.project.pool.GetCurrentFolder = lambda: self.project.pool.current
        clip_path = os.path.join(self.tmp.name, "clip.mp4")
        with open(clip_path, "wb") as handle:
            handle.write(b"mp4")
        self.bridge.import_clip(clip_path, append=False)
        self.assertEqual(self.project.pool.current.GetName(), "Selects")


if __name__ == "__main__":
    unittest.main()
