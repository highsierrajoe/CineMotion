import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.batch import (
    batch_progress_label,
    collect_batch_stills,
    collect_batch_videos,
    failed_items,
    run_batch,
    summarize_results,
)
from cinemotion.workflow import BATCH_MODE_LABELS
from cinemotion.kling import GenerationCancelled


class FakeClip:
    def __init__(self, name, path, clip_type="Still", marks=None):
        self._name = name
        self._path = path
        self._type = clip_type
        self._marks = marks

    def GetName(self):
        return self._name

    def GetClipProperty(self):
        return {"File Path": self._path, "Type": self._type}

    def GetMarkInOut(self):
        return self._marks or {"video": {}, "audio": {}}


class FakeFolder:
    def __init__(self, clips):
        self._clips = clips

    def GetClipList(self):
        return self._clips


class FakeBridge:
    def stills_in_folder(self, folder):
        return [clip for clip in folder.GetClipList() if True]

    def videos_in_folder(self, folder):
        from cinemotion.resolve_bridge import is_video_clip
        return [clip for clip in folder.GetClipList() if is_video_clip(clip)]


class BatchTests(unittest.TestCase):
    def test_detects_stills_by_extension_and_type(self):
        folder = FakeFolder([
            FakeClip("a", "/tmp/a.jpg", "Video"),
            FakeClip("b", "/tmp/b.PNG", "Video"),
            FakeClip("c", "/tmp/c.mov", "Still"),
            FakeClip("d", "/tmp/d.mov", "Video"),
            FakeClip("e", "/tmp/e.webp", ""),
        ])
        stills = collect_batch_stills(FakeBridge(), folder)
        names = [item["name"] for item in stills]
        self.assertEqual(names, ["a", "b", "c", "e"])

    def test_progress_label_and_failed_retry_list(self):
        self.assertEqual(batch_progress_label(3, 12), "3 / 12")
        results = [
            {"item": {"name": "one"}, "ok": True},
            {"item": {"name": "two"}, "ok": False, "error": "quota"},
        ]
        self.assertEqual(failed_items(results), [{"name": "two"}])
        summary = summarize_results(results)
        self.assertIn("1 succeeded, 1 failed", summary)
        self.assertIn("FAIL  two", summary)

    def test_batch_logs_failures_without_aborting(self):
        items = [{"name": "ok"}, {"name": "bad"}, {"name": "later"}]

        def process(item, index, total):
            if item["name"] == "bad":
                raise RuntimeError("boom")
            return item["name"]

        results = run_batch(items, process)
        self.assertEqual(len(results), 3)
        self.assertTrue(results[0]["ok"])
        self.assertFalse(results[1]["ok"])
        self.assertTrue(results[2]["ok"])

    def test_cancel_stops_remaining_items(self):
        stop = {"value": False}

        def process(item, index, total):
            stop["value"] = True
            raise GenerationCancelled("Generation stopped")

        results = run_batch(
            [{"name": "one"}, {"name": "two"}],
            process,
            should_stop=lambda: stop["value"],
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["error"], "Cancelled")

    def test_batch_modes_cover_four_workflows(self):
        self.assertEqual(
            BATCH_MODE_LABELS,
            (
                "Image to Video",
                "Image → Camera Move → AI Effect",
                "Static Image → AI Effect",
                "Video Clip → AI Effect",
            ),
        )

    def test_collects_video_clips_and_source_viewer_marks(self):
        folder = FakeFolder([
            FakeClip("still", "/tmp/a.jpg", "Still"),
            FakeClip("clip", "/tmp/b.mov", "Video", marks={"video": {"in": 12, "out": 48}, "audio": {}}),
            FakeClip("plain", "/tmp/c.mp4", "Video"),
        ])
        videos = collect_batch_videos(FakeBridge(), folder)
        names = [item["name"] for item in videos]
        self.assertEqual(names, ["clip", "plain"])
        self.assertEqual(videos[0]["in_frame"], 12)
        self.assertEqual(videos[0]["out_frame"], 48)
        self.assertIsNone(videos[1]["in_frame"])


if __name__ == "__main__":
    unittest.main()
