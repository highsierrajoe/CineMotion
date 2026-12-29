import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from cinemotion import speed_ramp as sr
from cinemotion.ramp_in_place import BACKUP_BIN, WHIP_BIN, InPlaceRamper
from cinemotion.ramp_panel import RampPanel, settings_from_values
from cinemotion.resolve_bridge import ResolveBridge


class Media:
    def __init__(self, app, name, kind="Video"):
        self.app, self.name, self.kind = app, name, kind

    def GetName(self):
        return self.name

    def GetUniqueId(self):
        return f"media-{id(self)}"

    def GetClipProperty(self):
        used = any(item.media is self for timeline in self.app.timelines for item in timeline.items)
        return {"FPS": 24.0, "Type": self.kind, "Usage": "1" if used else "0"}


class Item:
    def __init__(self, media, start, length, grade="", kind="video", inside=()):
        self.media, self.start, self.length, self.grade = media, start, length, grade
        self.kind, self.inside, self.linked, self.speed = kind, inside, [], 100.0

    def copy(self):
        return Item(self.media, self.start, self.length, self.grade, self.kind, self.inside)

    def GetName(self):
        return self.media.name if self.media else "dissolve"

    def GetType(self):
        return self.kind

    def GetStart(self):
        return self.start

    def GetEnd(self):
        return self.start + self.length

    def GetDuration(self):
        return self.length

    def GetLeftOffset(self):
        return 0

    def GetRightOffset(self):
        return 73

    def GetSourceStartFrame(self):
        return 0

    def GetSpeed(self):
        return {"Percentage": self.speed}

    def GetMediaPoolItem(self):
        return self.media

    def GetLinkedItems(self):
        return list(self.linked)

    def CopyAttributes(self, targets, options):
        assert "retimeEffect" not in options
        for target in targets:
            target.grade = self.grade
        return True


class Timeline:
    exported = None

    def __init__(self, app, name, items, audio=()):
        self.app, self.name, self.items, self.audio = app, name, items, list(audio)
        self.timecode, self.blobs = "01:00:02:00", {}
        self.media = Media(app, name, "Timeline")

    def GetName(self):
        return self.name

    def SetName(self, name):
        self.name = name
        return True

    def GetUniqueId(self):
        return f"timeline-{id(self)}"

    def GetMediaPoolItem(self):
        return self.media

    def GetStartFrame(self):
        return 86400

    def GetStartTimecode(self):
        return "01:00:00:00"

    def GetCurrentTimecode(self):
        return self.timecode

    def SetCurrentTimecode(self, value):
        self.timecode = value
        return True

    def GetSettings(self):
        return {"timelineFrameRate": 24.0}

    def GetTrackCount(self, kind):
        return {"video": 1, "audio": 1}.get(kind, 0)

    def GetItemListInTrack(self, kind, index):
        return sorted(self.items if kind == "video" else self.audio, key=lambda item: item.start)

    def GetIsTrackLocked(self, kind, index):
        return self.app.locked

    def SetClipsLinked(self, items, linked):
        for item in items:
            item.linked = [other for other in items if other is not item] if linked else []
        return True

    def DeleteClips(self, items, ripple):
        self.items = [item for item in self.items if item not in items]
        return True

    def CreateCompoundClip(self, clips, options):
        media = Media(self.app, options["name"], "Compound")
        media.inside = tuple((item.GetName(), item.grade, self.blobs.get(item.start)) for item in clips)
        self.app.folder.clips.append(media)
        self.DeleteClips(clips, False)
        item = Item(media, clips[0].start, sum(clip.length for clip in clips), inside=media.inside)
        self.items.append(item)
        return item

    def DuplicateTimeline(self, name):
        copy = Timeline(self.app, name, [item.copy() for item in self.items], self.audio)
        self.app.timelines.append(copy)
        self.app.current = copy
        return copy

    def ExportFrame(self, frame, options):
        parts = []
        for item in self.items:
            if item.kind != "transition":
                parts += item.inside or [(item.GetName(), item.grade, self.blobs.get(item.start))]
        return {"success": True, "data": repr(sorted(parts, key=str))}

    def Export(self, path, kind, subtype):
        from test_speed_ramp import PLAIN, write_drt

        Timeline.exported = self
        write_drt(path, [
            (item.GetName(), item.start, self.blobs.get(item.start, PLAIN)) for item in self.items if item.kind == "video"
        ])
        return True


class Folder:
    def __init__(self, name):
        self.name, self.clips, self.folders = name, [], []

    def GetName(self):
        return self.name

    def GetClipList(self):
        return list(self.clips)

    def GetSubFolderList(self):
        return list(self.folders)


class App:
    EXPORT_DRT, EXPORT_NONE = "drt", "none"

    def __init__(self):
        self.root = self.folder = Folder("Master")
        self.locked, self.page, self.fail_appends = False, "cut", 0
        clips = [Item(Media(self, name), 86400 + 48 * index, 48) for index, name in enumerate("abcd")]
        clips[1].grade = "teal"
        audio = [Item(Media(self, "b-audio"), 86448, 48)]
        clips[1].linked, audio[0].linked = [audio[0]], [clips[1]]
        self.main = self.current = Timeline(self, "Edit", clips, audio)
        self.timelines = [self.main]

    def __getattr__(self, name):
        if name in ("GetProjectManager", "GetCurrentProject", "GetMediaPool"):
            return lambda: self
        raise AttributeError(name)

    def GetCurrentTimeline(self):
        return self.current

    def SetCurrentTimeline(self, timeline):
        self.current = timeline
        return True

    def GetTimelineCount(self):
        return len(self.timelines)

    def GetTimelineByIndex(self, index):
        return self.timelines[index - 1]

    def GetCurrentPage(self):
        return self.page

    def OpenPage(self, page):
        self.page = page
        return True

    def GetRootFolder(self):
        return self.root

    def GetCurrentFolder(self):
        return self.folder

    def SetCurrentFolder(self, folder):
        self.folder = folder
        return True

    def AddSubFolder(self, parent, name):
        parent.folders.append(Folder(name))
        return parent.folders[-1]

    def MoveClips(self, clips, folder):
        folder.clips += clips
        return True

    def DeleteClips(self, clips):
        for folder in [self.root, *self.root.folders]:
            folder.clips = [clip for clip in folder.clips if clip not in clips]
        return True

    def DeleteTimelines(self, timelines):
        self.timelines = [timeline for timeline in self.timelines if timeline not in timelines]
        return True

    def ImportTimelineFromFile(self, path):
        with open(path, "rb") as handle:
            assert handle.read(2) == b"PK"
        maps = sr.read_timemaps(path)
        items = [item.copy() for item in self.original]
        created = Timeline(self, "import", items, self.main.audio)
        created.items[1].linked = [Item(Media(self, "b-audio"), 86448, 48)]
        created.blobs = {start: blobs[0].hex() for (_, start), blobs in maps.items() if len(blobs[0]) > 9}
        self.timelines.append(created)
        self.current, self.page = created, "edit"
        return created

    original = None

    def AppendToTimeline(self, infos):
        info = infos[0]
        if self.fail_appends and info["mediaPoolItem"].kind == "Compound":
            self.fail_appends -= 1
            return []
        media = info["mediaPoolItem"]
        item = Item(media, info["recordFrame"], info["endFrame"] - info["startFrame"], inside=getattr(media, "inside", ()))
        self.current.items.append(item)
        return [item]


class InPlaceTests(unittest.TestCase):
    def setUp(self):
        self.app = App()
        self.app.original = [item.copy() for item in self.app.main.items]
        self.panel = RampPanel(lambda: ResolveBridge(self.app))
        self.addCleanup(self.panel.close)

    def layout(self):
        return [(item.GetName(), item.start, item.length, item.grade) for item in self.app.main.GetItemListInTrack("video", 1)]

    def bin(self, name):
        return next((folder.clips for folder in self.app.root.folders if folder.name == name), [])

    def test_whip_replaces_the_pair_on_the_same_timeline(self):
        done, message = self.panel.apply()
        self.assertTrue(done)
        self.assertIn("Added 1 whip to Edit.", message)
        self.assertIn("Decompose in Place", message)
        self.assertIn("no longer linked", message)
        self.assertIs(self.app.current, self.app.main)
        self.assertEqual(self.app.page, "cut")
        self.assertEqual([entry[:3] for entry in self.layout()], [("Whip a", 86400, 96), ("c", 86496, 48), ("d", 86544, 48)])
        self.assertEqual([timeline.name for timeline in self.app.timelines], ["Edit", "Edit (before whips)"])
        self.assertEqual([clip.name for clip in self.bin(BACKUP_BIN)], ["Edit (before whips)"])
        self.assertEqual(len(self.app.main.audio), 1)

    def test_only_one_backup_is_made(self):
        self.panel.apply()
        self.app.main.timecode = "01:00:06:00"
        self.app.original = [item.copy() for item in self.app.main.items]
        self.app.original.sort(key=lambda item: item.start)
        self.panel.apply()
        self.assertEqual([entry[0] for entry in self.layout()], ["Whip a", "Whip c"])
        self.assertEqual([timeline.name for timeline in self.app.timelines], ["Edit", "Edit (before whips)"])

    def test_undo_brings_back_clips_grade_and_link(self):
        before = self.layout()
        self.panel.apply()
        self.assertIn("Your original clips are back", self.panel.undo())
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.bin(WHIP_BIN), [])
        restored = self.app.main.GetItemListInTrack("video", 1)[1]
        self.assertEqual([item.GetName() for item in restored.linked], ["b-audio"])
        with self.assertRaisesRegex(sr.SpeedRampError, "no whip to undo"):
            self.panel.undo()

    def test_redo_uses_the_new_settings_and_leaves_one_compound(self):
        self.panel.apply()
        self.panel.settings = settings_from_values([4, 0, 0, 0])
        self.assertIn("Click Redo Whip", self.panel.check())
        self.assertIn("Redid 01:00:02:00  a → b", self.panel.redo())
        self.assertEqual(len(self.bin(WHIP_BIN)), 1)
        self.assertEqual(len(self.layout()), 3)

    def test_redo_and_undo_ask_before_replacing_changes(self):
        for action in (self.panel.redo, self.panel.undo):
            with self.subTest(action=action.__name__):
                if not self.panel._runs:
                    self.panel.apply()
                whip = self.app.main.GetItemListInTrack("video", 1)[0]
                whip.inside = (*whip.inside, ("handle", "moved", None))
                self.assertIn("again", action())
                self.assertEqual(self.app.main.GetItemListInTrack("video", 1)[0], whip)
                self.assertNotIn("again", action())

    def test_undo_works_after_decompose(self):
        before = self.layout()
        self.panel.apply()
        whip = self.app.main.GetItemListInTrack("video", 1)[0]
        blobs = [blob for _, _, blob in whip.inside]
        self.app.main.DeleteClips([whip], False)
        self.app.main.items += [item.copy() for item in self.app.original[:2]]
        self.app.main.blobs = {86400: blobs[0], 86448: blobs[1]}
        self.assertFalse(InPlaceRamper(ResolveBridge(self.app)).changed(self.app.main, self.panel._runs[0].whips[0]))
        self.app.main.blobs = {}
        self.panel.undo()
        self.assertEqual(self.layout(), before)

    def test_failed_placement_puts_the_originals_back(self):
        before = self.layout()
        self.app.fail_appends = 1
        with self.assertRaisesRegex(sr.SpeedRampError, "Your original clips were put back"):
            self.panel.apply()
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.bin(WHIP_BIN), [])
        self.assertEqual(self.app.page, "cut")

    def test_risky_cuts_are_refused_before_anything_changes(self):
        before = self.layout()
        self.app.locked = True
        with self.assertRaisesRegex(sr.SpeedRampError, "locked"):
            self.panel.apply()
        self.app.locked = False
        self.app.main.items.append(Item(None, 86390, 20, kind="transition"))
        with self.assertRaisesRegex(sr.SpeedRampError, "has a transition"):
            self.panel.apply()
        self.app.main.items.pop()
        self.app.main.items[0].media.kind = "Compound"
        with self.assertRaisesRegex(sr.SpeedRampError, "compound clip"):
            self.panel.apply()
        self.assertEqual(self.layout(), before)
        self.assertEqual(len(self.app.timelines), 1)

    def test_moved_whips_are_left_alone(self):
        self.panel.apply()
        self.app.main.GetItemListInTrack("video", 1)[0].start += 5
        with self.assertRaisesRegex(sr.SpeedRampError, "moved, trimmed or removed"):
            self.panel.undo()


if __name__ == "__main__":
    unittest.main()
