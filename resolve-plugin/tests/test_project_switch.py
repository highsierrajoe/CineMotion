import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.resolve_bridge import ResolveBridge, ResolveBridgeError


class Clip:
    def __init__(self, path):
        self.path = path

    def GetName(self):
        return os.path.basename(self.path)

    def GetClipProperty(self, _name=None):
        return {"File Path": self.path, "Type": "Still"}


class Project:
    def __init__(self, name, photo):
        self.name, self.photo = name, photo

    def GetName(self):
        return self.name

    def GetUniqueId(self):
        return f"id-{self.name}"

    def GetMediaPool(self):
        return self

    def GetSelectedClips(self):
        return [Clip(self.photo)]


class Resolve:
    def __init__(self, project):
        self.project = project

    def GetProjectManager(self):
        return self

    def GetCurrentProject(self):
        return self.project


class ProjectSwitchTests(unittest.TestCase):
    def setUp(self):
        self.resolve = Resolve(Project("Scratch", "/a/kitchen.jpg"))
        self.bridge = ResolveBridge(self.resolve)

    def test_finds_the_photo_selected_in_the_newly_opened_project(self):
        self.assertFalse(self.bridge.follow_project())
        self.resolve.project = Project("Annie Dr", "/b/drone-14.jpg")
        self.assertTrue(self.bridge.follow_project())
        self.assertEqual(self.bridge.project_name(), "Annie Dr")
        self.assertEqual(self.bridge.detect_source(prefer_still=True)["path"], "/b/drone-14.jpg")
        self.assertFalse(self.bridge.follow_project())

    def test_reopened_project_gets_fresh_handles(self):
        again = self.resolve.project = Project("Scratch", "/a/kitchen.jpg")
        self.assertFalse(self.bridge.follow_project())
        self.assertIs(self.bridge.project, again)

    def test_import_stops_when_another_project_is_open(self):
        self.bridge.require_project()
        self.resolve.project = Project("Annie Dr", "/b/drone-14.jpg")
        with self.assertRaisesRegex(ResolveBridgeError, "saved to /clips/x.mp4.*belongs to Scratch"):
            self.bridge.require_project("/clips/x.mp4")

    def test_no_open_project(self):
        self.resolve.project = None
        with self.assertRaisesRegex(ResolveBridgeError, "No Resolve project"):
            self.bridge.follow_project()


if __name__ == "__main__":
    unittest.main()
