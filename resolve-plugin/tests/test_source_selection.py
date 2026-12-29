import inspect
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion.resolve_bridge import ResolveBridge, ResolveBridgeError
from cinemotion.ui import (
    CAMERA_SOURCE_PLACEHOLDER,
    IMAGE_SOURCE_PLACEHOLDER,
    VIDEO_SOURCE_PLACEHOLDER,
    request_image_file,
    run_ui,
    source_matches_effect_workflow,
    source_needs_workflow_refresh,
    source_placeholder_text,
    still_source_mode,
)
from cinemotion.workflow import (
    TAB_CAMERA,
    TAB_EFFECTS,
    WORKFLOW_IMAGE_MOVE_EFFECT,
    WORKFLOW_STATIC_EFFECT,
    WORKFLOW_VIDEO_EFFECT,
    source_is_timeline,
)
from test_in_out import MarkedMediaClip
from test_resolve_bridge import FakeClip, FakeProject, FakeResolve
from test_source_grab import ExportClip, NestedFolder


class StillClip(FakeClip):
    def __init__(self, path, name=None):
        super().__init__(0, 1, path)
        self._name = name or os.path.basename(path)

    def GetName(self):
        return self._name

    def GetClipProperty(self):
        return {"File Path": self._path, "Type": "Still"}


class FakeFusion:
    def __init__(self, path=None, error=None):
        self.path = path
        self.error = error
        self.calls = []

    def RequestFile(self, *args):
        self.calls.append(args)
        if self.error:
            raise self.error
        return self.path


class TimelineStillItem(ExportClip):
    def __init__(self, media, start=0, end=24, name="Still photo"):
        super().__init__(start, end, path=getattr(media, "_path", None), name=name)
        self._media = media

    def GetMediaPoolItem(self):
        return self._media


class SourceSelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = FakeProject(self.tmp.name)
        self.bridge = ResolveBridge(FakeResolve(self.project))

    def tearDown(self):
        self.tmp.cleanup()

    def _still_path(self, name="hero.jpg"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as handle:
            handle.write(b"jpg")
        return path

    def test_image_placeholders_and_still_mode_follow_workflow(self):
        self.assertTrue(still_source_mode(TAB_CAMERA, WORKFLOW_VIDEO_EFFECT))
        self.assertTrue(still_source_mode(TAB_EFFECTS, WORKFLOW_IMAGE_MOVE_EFFECT))
        self.assertTrue(still_source_mode(TAB_EFFECTS, WORKFLOW_STATIC_EFFECT))
        self.assertFalse(still_source_mode(TAB_EFFECTS, WORKFLOW_VIDEO_EFFECT))
        self.assertEqual(
            source_placeholder_text(TAB_CAMERA, WORKFLOW_VIDEO_EFFECT),
            CAMERA_SOURCE_PLACEHOLDER,
        )
        self.assertEqual(
            source_placeholder_text(TAB_EFFECTS, WORKFLOW_IMAGE_MOVE_EFFECT),
            IMAGE_SOURCE_PLACEHOLDER,
        )
        self.assertEqual(
            source_placeholder_text(TAB_EFFECTS, WORKFLOW_VIDEO_EFFECT),
            VIDEO_SOURCE_PLACEHOLDER,
        )

    def test_image_refresh_prefers_media_pool_still_over_timeline_video(self):
        timeline = self.project.timeline
        timeline.marks = {"video": {"in": 10, "out": 40}}
        video = ExportClip(100, 148, name="Living Room")
        timeline.GetCurrentVideoItem = lambda: video
        still_path = self._still_path()
        still = StillClip(still_path)
        self.project.pool.selected = [still]
        source = self.bridge.detect_source(prefer_still=True)
        self.assertTrue(source["still"])
        self.assertEqual(source["path"], still_path)
        self.assertEqual(source["name"], "hero.jpg")
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertEqual(frames["before"], still_path)

    def test_image_refresh_falls_back_to_timeline_frame_when_no_still_selected(self):
        self.project.pool.selected = []
        self.project.timeline.marks = {}
        video = ExportClip(100, 148, name="Living Room")
        self.project.timeline.GetCurrentVideoItem = lambda: video
        source = self.bridge.detect_source(prefer_still=True)
        self.assertEqual(source["kind"], "timeline-frame")
        self.assertTrue(source["still"])
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertTrue(os.path.exists(frames["before"]))

    def test_video_refresh_prefers_source_viewer_marks_and_syncs_duration(self):
        still = StillClip(self._still_path("ignore.jpg"))
        clip = MarkedMediaClip(
            os.path.join(self.tmp.name, "hero.mov"),
            marks={"video": {"in": 8, "out": 31}, "audio": {}},
        )
        self.project.pool.selected = [still, clip]
        source = self.bridge.detect_source(prefer_video=True)
        self.assertEqual(source["kind"], "media-pool-marks")
        self.assertEqual(source["in_frame"], 8)
        self.assertEqual(source["out_frame"], 31)
        self.assertEqual(self.bridge.source_duration_seconds(source), 1)
        summary = self.bridge.source_summary(source)
        self.assertIn("Source Viewer In/Out", summary)
        self.assertIn("In 01:00:00:08", summary)
        self.assertIn("Out 01:00:01:07", summary)

    def test_browse_loads_local_image_as_active_still_source(self):
        still_path = self._still_path("finder.png")
        fusion = FakeFusion(still_path)
        picked = request_image_file(fusion)
        self.assertEqual(picked, still_path)
        self.assertTrue(fusion.calls)
        source = self.bridge.file_still_source(picked)
        self.assertTrue(source["still"])
        self.assertEqual(source["kind"], "file")
        self.assertEqual(source["path"], os.path.abspath(still_path))
        self.assertEqual(self.bridge.source_summary(source), "finder.png  ·  Still photo")
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertEqual(frames["before"], os.path.abspath(still_path))

    def _bind_media_pool_folder(self, folder):
        self.project.pool.root = folder
        self.project.pool.current = folder
        self.project.pool.GetCurrentFolder = lambda: self.project.pool.current
        self.project.pool.GetRootFolder = lambda: self.project.pool.root

    def _place_still_on_timeline(self, still):
        timeline = self.project.timeline
        timeline.marks = {}
        timeline.selected = []
        item = TimelineStillItem(still)
        timeline.GetCurrentVideoItem = lambda: item
        timeline.GetSelectedClips = lambda: []
        return item

    def test_video_detect_finds_marked_clip_when_still_is_selected_and_on_timeline(self):
        still_path = self._still_path("hero.jpg")
        still = StillClip(still_path)
        marked = MarkedMediaClip(
            os.path.join(self.tmp.name, "hero.mov"),
            marks={"video": {"in": 8, "out": 31}, "audio": {}},
            name="hero.mov",
        )
        folder = NestedFolder("Master", clips=[still, marked])
        self._bind_media_pool_folder(folder)
        self.project.pool.selected = [still]
        self._place_still_on_timeline(still)

        source = self.bridge.detect_video_source()
        self.assertEqual(source["kind"], "media-pool-marks")
        self.assertFalse(source["still"])
        self.assertEqual(source["name"], "hero.mov")
        self.assertEqual(source["in_frame"], 8)
        self.assertEqual(source["out_frame"], 31)
        self.assertNotEqual(source.get("type"), "still")

    def test_video_detect_raises_when_only_a_timeline_still_is_available(self):
        still = StillClip(self._still_path("only-still.jpg"))
        folder = NestedFolder("Master", clips=[still])
        self._bind_media_pool_folder(folder)
        self.project.pool.selected = [still]
        self._place_still_on_timeline(still)

        with self.assertRaises(ResolveBridgeError) as raised:
            self.bridge.detect_video_source()
        self.assertIn("Mark I / O on a video clip", str(raised.exception))

    def test_switching_from_image_workflow_to_video_replaces_stale_still_source(self):
        still_path = self._still_path("loaded.jpg")
        still = StillClip(still_path)
        marked = MarkedMediaClip(
            os.path.join(self.tmp.name, "take.mov"),
            marks={"video": {"in": 4, "out": 27}, "audio": {}},
            name="take.mov",
        )
        folder = NestedFolder("Master", clips=[still, marked])
        self._bind_media_pool_folder(folder)
        self.project.pool.selected = [still]
        self._place_still_on_timeline(still)

        loaded = self.bridge.detect_source(prefer_still=True)
        self.assertTrue(loaded["still"])
        self.assertTrue(source_matches_effect_workflow(loaded, WORKFLOW_IMAGE_MOVE_EFFECT))
        self.assertTrue(source_needs_workflow_refresh(loaded, WORKFLOW_VIDEO_EFFECT))

        if source_needs_workflow_refresh(loaded, WORKFLOW_VIDEO_EFFECT):
            refreshed = self.bridge.detect_source(prefer_video=True)
        else:
            refreshed = loaded
        if refreshed and not source_matches_effect_workflow(refreshed, WORKFLOW_VIDEO_EFFECT):
            refreshed = None

        self.assertIsNotNone(refreshed)
        self.assertFalse(refreshed["still"])
        self.assertEqual(refreshed["kind"], "media-pool-marks")
        self.assertEqual(refreshed["name"], "take.mov")
        self.assertTrue(source_matches_effect_workflow(refreshed, WORKFLOW_VIDEO_EFFECT))
        self.assertFalse(source_needs_workflow_refresh(refreshed, WORKFLOW_VIDEO_EFFECT))
        source = inspect.getsource(run_ui)
        self.assertIn("source_needs_workflow_refresh", source)
        self.assertIn("on_effects_workflow_changed", source)
        self.assertIn("refresh_source()", source)

    def test_browse_rejects_non_image_files(self):
        path = os.path.join(self.tmp.name, "clip.mov")
        with open(path, "wb") as handle:
            handle.write(b"mov")
        with self.assertRaises(ResolveBridgeError):
            self.bridge.file_still_source(path)

    def test_request_image_file_falls_back_when_fusion_picker_is_missing(self):
        still_path = self._still_path("fallback.webp")
        picked = request_image_file(fusion=object(), fallback=lambda: still_path)
        self.assertEqual(picked, still_path)

    def test_camera_source_uses_selected_media_pool_still(self):
        still_path = self._still_path("camera-still.jpg")
        still = StillClip(still_path)
        video = ExportClip(100, 148, name="Living Room")
        self.project.timeline.GetCurrentVideoItem = lambda: video
        self.project.pool.selected = [still]
        source = self.bridge.detect_camera_source()
        self.assertTrue(source["still"])
        self.assertEqual(source["kind"], "media-pool")
        self.assertEqual(source["path"], still_path)
        self.assertEqual(source["name"], "camera-still.jpg")
        self.assertFalse(source_is_timeline(source))
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertEqual(frames["before"], still_path)

    def test_camera_source_uses_selected_media_pool_video_i_mark_not_timeline(self):
        timeline_clip = ExportClip(100, 148, name="Timeline Living Room")
        self.project.timeline.GetCurrentVideoItem = lambda: timeline_clip
        self.project.timeline.marks = {"video": {"in": 10, "out": 40}}
        clip = MarkedMediaClip(
            os.path.join(self.tmp.name, "source.mov"),
            marks={"video": {"in": 12}, "audio": {}},
            name="source.mov",
        )
        self.project.pool.selected = [clip]
        source = self.bridge.detect_camera_source()
        self.assertFalse(source["still"])
        self.assertEqual(source["kind"], "media-pool-marks")
        self.assertEqual(source["name"], "source.mov")
        self.assertEqual(source["in_frame"], 12)
        self.assertEqual(source["out_frame"], 12)
        self.assertIsNone(source.get("timeline"))
        self.assertIs(source.get("media"), clip)
        self.assertFalse(source_is_timeline(source))
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertEqual(clip.exported, [12, 12])
        self.assertTrue(os.path.exists(frames["before"]))
        self.assertEqual(timeline_clip.exported, [])
        self.assertIsNone(self.project.last_export)

    def test_camera_source_uses_media_pool_video_frame_zero_when_unmarked(self):
        clip = MarkedMediaClip(os.path.join(self.tmp.name, "plain.mov"), frames=49, name="plain.mov")
        self.project.pool.selected = [clip]
        source = self.bridge.detect_camera_source()
        self.assertEqual(source["kind"], "media-pool")
        self.assertEqual(source["in_frame"], 0)
        self.assertEqual(source["out_frame"], 0)
        frames = self.bridge.grab_source_frames(self.tmp.name, source)
        self.assertEqual(clip.exported, [0, 0])
        self.assertTrue(os.path.exists(frames["before"]))

    def test_camera_source_raises_when_only_timeline_clip_exists(self):
        self.project.pool.selected = []
        video = ExportClip(100, 148, name="Living Room")
        self.project.timeline.GetCurrentVideoItem = lambda: video
        self.project.timeline.marks = {}
        with self.assertRaises(ResolveBridgeError) as raised:
            self.bridge.detect_camera_source()
        self.assertEqual(
            str(raised.exception),
            "Select a photo or source clip in the Media Pool and click Refresh, or click Browse...",
        )
        self.assertIsNone(self.project.last_export)
        source = inspect.getsource(run_ui)
        self.assertIn("detect_camera_source()", source)
        self.assertIn("source_is_timeline", source)


if __name__ == "__main__":
    unittest.main()
