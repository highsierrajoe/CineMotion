import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.resolve_bridge import ResolveBridge, frames_to_timecode


class FakeClip:
    def __init__(self, start, end, path=None):
        self._start = start
        self._end = end
        self._path = path

    def GetStart(self):
        return self._start

    def GetEnd(self):
        return self._end

    def GetClipProperty(self):
        return {"File Path": self._path} if self._path else {}

    def GetName(self):
        return "clip"


class FakeFolder:
    def __init__(self, name="Master"):
        self._name = name
        self._subs = []

    def GetName(self):
        return self._name

    def GetSubFolderList(self):
        return self._subs


class FakeTimeline:
    def __init__(self):
        self.timecode = "01:00:00:00"
        self.marks = {"video": {"in": 10, "out": 40}}
        self.selected = [FakeClip(10, 20), FakeClip(30, 50)]
        self.fps = "24"
        self.current_frame = 0
        self.current_item = None

    def GetStartTimecode(self):
        return "01:00:00:00"

    def GetMarkInOut(self):
        return self.marks

    def SetCurrentTimecode(self, timecode):
        self.timecode = timecode
        return True

    def GetSelectedClips(self):
        return self.selected

    def GetSetting(self, key):
        return self.fps if key == "timelineFrameRate" else None

    def GetCurrentFrame(self):
        return self.current_frame

    def GetStartFrame(self):
        return 0

    def GetCurrentVideoItem(self):
        return self.current_item


class FakeMediaPool:
    def __init__(self):
        self.root = FakeFolder()
        self.current = self.root
        self.imported = []
        self.appended = []
        self.selected = []

    def GetRootFolder(self):
        return self.root

    def AddSubFolder(self, folder, name):
        child = FakeFolder(name)
        folder._subs.append(child)
        return child

    def SetCurrentFolder(self, folder):
        self.current = folder
        return True

    def ImportMedia(self, paths):
        self.imported.extend(paths)
        return [FakeClip(0, 10, paths[0])]

    def AppendToTimeline(self, items):
        self.appended.extend(items)
        return items

    def GetSelectedClips(self):
        return self.selected


class FakeProject:
    def __init__(self, export_dir):
        self.export_dir = export_dir
        self.timeline = FakeTimeline()
        self.pool = FakeMediaPool()
        self.last_export = None

    def GetName(self):
        return "Demo House"

    def GetCurrentTimeline(self):
        return self.timeline

    def GetMediaPool(self):
        return self.pool

    def GetSetting(self, key):
        return "24"

    def ExportCurrentFrameAsStill(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(b"png")
        self.last_export = path
        return True


class FakeManager:
    def __init__(self, project):
        self.project = project

    def GetCurrentProject(self):
        return self.project


class FakeResolve:
    def __init__(self, project):
        self.project = project

    def GetProjectManager(self):
        return FakeManager(self.project)


class ResolveBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = FakeProject(self.tmp.name)
        self.bridge = ResolveBridge(FakeResolve(self.project))

    def tearDown(self):
        self.tmp.cleanup()

    def test_frames_to_timecode(self):
        self.assertEqual(frames_to_timecode(24, 24, "01:00:00:00"), "01:00:01:00")

    def test_grab_in_out_frames(self):
        frames = self.bridge.grab_before_after(self.tmp.name, mode="in-out")
        self.assertTrue(os.path.exists(frames["before"]))
        self.assertTrue(os.path.exists(frames["after"]))
        self.assertEqual(self.project.timeline.timecode, "01:00:01:16")

    def test_grab_selected_clips(self):
        frames = self.bridge.grab_before_after(self.tmp.name, mode="selected-clips")
        self.assertTrue(os.path.exists(frames["before"]))
        self.assertTrue(os.path.exists(frames["after"]))

    def test_import_into_cinemotion_bin_and_append(self):
        clip_path = os.path.join(self.tmp.name, "clip.mp4")
        with open(clip_path, "wb") as handle:
            handle.write(b"mp4")
        items = self.bridge.import_clip(clip_path, append=True)
        self.assertEqual(len(items), 1)
        self.assertEqual(self.project.pool.current.GetName(), "CineMotion")
        self.assertEqual(self.project.pool.imported, [clip_path])
        self.assertEqual(len(self.project.pool.appended), 1)

    def test_output_dir_uses_project_name(self):
        path = self.bridge.output_dir(self.tmp.name)
        self.assertIn("Demo House", path)
        self.assertTrue(os.path.isdir(path))


if __name__ == "__main__":
    unittest.main()
