import os
import sys
import unittest
import zipfile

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
            (item.GetName(), item.start, self.blobs.get(item.start, PLAIN), item.length)
            for item in self.GetItemListInTrack("video", 1) if item.kind == "video"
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
        with zipfile.ZipFile(path) as archive:
            clips = sr._CLIP_RE.findall(archive.read("SeqContainer/a.xml").decode())
        for item, xml in zip([item for item in created.items if item.kind == "video"], clips):
            item.start = int(sr._START_RE.search(xml).group(1))
            item.length = int(sr._DURATION_RE.search(xml).group(0)[10:-11])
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

    def test_redo_uses_the_new_settings_and_keeps_the_old_version_for_command_z(self):
        self.panel.apply()
        self.panel.settings = settings_from_values([4, 0, 0, 0])
        self.assertIn("Click Redo Whip", self.panel.check())
        self.assertIn("Redid 01:00:02:00  a → b", self.panel.redo())
        self.assertEqual(len(self.bin(WHIP_BIN)), 2)
        self.assertEqual(len(self.layout()), 3)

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

    def command_z(self, items):
        self.app.main.items = items

    def test_redo_asks_before_replacing_changes(self):
        self.panel.apply()
        whip = self.app.main.GetItemListInTrack("video", 1)[0]
        whip.inside = (*whip.inside, ("handle", "moved", None))
        self.assertIn("again", self.panel.redo())
        self.assertIn(whip, self.app.main.items)
        self.assertNotIn("again", self.panel.redo())
        self.assertNotIn(whip, self.app.main.items)

    def test_redo_works_after_decompose(self):
        self.panel.apply()
        whip = self.app.main.GetItemListInTrack("video", 1)[0]
        blobs = [blob for _, _, blob in whip.inside]
        self.app.main.DeleteClips([whip], False)
        clips = [item.copy() for item in self.app.original[:2]]
        for clip in clips:
            clip.speed = 492.0
        self.app.main.items += clips
        self.app.main.blobs = {86400: blobs[0], 86448: blobs[1]}
        self.assertIn("Redid", self.panel.redo())
        self.assertEqual(self.layout()[0][:3], ("Whip a", 86400, 96))

    def test_whip_removed_with_command_z_is_forgotten(self):
        before = list(self.app.main.items)
        self.panel.apply()
        self.command_z(before)
        self.assertNotIn("Redo Whip", self.panel.check())
        with self.assertRaisesRegex(sr.SpeedRampError, "no whip to redo"):
            self.panel.redo()
        for _ in range(2):
            self.panel.apply()
            self.assertIn("Redid", self.panel.redo())
            self.command_z(before)

    def test_redo_works_after_undoing_a_redo(self):
        self.panel.apply()
        first = list(self.app.main.items)
        self.panel.settings = settings_from_values([4, 0, 0, 0])
        self.panel.redo()
        self.command_z(first)
        self.assertIn("Redid", self.panel.redo())

    def lay_long_clips(self):
        for index, item in enumerate(self.app.main.items):
            item.start, item.length = 86400 + 240 * index, 240
        self.app.main.audio[0].start, self.app.main.audio[0].length = 86640, 240
        self.app.main.timecode = "01:00:10:00"
        self.app.original = [item.copy() for item in self.app.main.items]
        self.panel.settings = settings_from_values([0, 0, 0, 0], True)

    def test_whole_clips_shrink_and_leave_a_gap(self):
        self.lay_long_clips()
        self.assertIn("240 and 240 frames become 59 and 73", self.panel.check())
        self.assertIn("gap after the whip", self.panel.apply()[1])
        self.assertEqual(self.app.main.timecode, "01:00:02:11")
        self.assertEqual(
            [entry[:3] for entry in self.layout()], [("Whip a", 86400, 132), ("c", 86880, 240), ("d", 87120, 240)]
        )

    def test_redo_changes_the_length_of_whole_clips(self):
        self.lay_long_clips()
        self.panel.apply()
        self.app.main.timecode = "01:00:01:00"
        self.panel.settings = settings_from_values([10, 0, -5, 0], True)
        self.assertIn("Redid 01:00:02:21", self.panel.redo())
        self.assertEqual(self.layout()[0][:3], ("Whip a", 86400, 137))

    def test_redo_does_not_overwrite_a_clip_moved_into_the_gap(self):
        self.lay_long_clips()
        self.panel.apply()
        self.app.main.timecode = "01:00:01:00"
        self.app.main.items[0].start = 86532
        before = self.layout()
        self.panel.settings = settings_from_values([10, 0, 0, 0], True)
        with self.assertRaisesRegex(sr.SpeedRampError, "would run into c"):
            self.panel.redo()
        self.assertEqual(self.layout(), before)
        self.panel.settings = settings_from_values([-10, 0, 0, 0], True)
        self.assertIn("Redid", self.panel.redo())
        self.assertEqual([entry[:2] for entry in self.layout()], [("Whip a", 86400), ("c", 86532), ("d", 87120)])

    def test_failed_redo_puts_the_previous_whip_back(self):
        self.lay_long_clips()
        self.panel.apply()
        before = self.layout()
        self.app.fail_appends = 1
        with self.assertRaisesRegex(sr.SpeedRampError, "previous whip was put back"):
            self.panel.redo()
        self.assertEqual(self.layout(), before)
        self.assertIn("Redid", self.panel.redo())

    def test_failed_whole_clip_whip_puts_the_originals_back(self):
        self.lay_long_clips()
        before = self.layout()
        self.app.fail_appends = 1
        with self.assertRaisesRegex(sr.SpeedRampError, "Your original clips were put back"):
            self.panel.apply()
        self.assertEqual(self.layout(), before)

    def test_whole_clips_never_touch_a_transition(self):
        self.lay_long_clips()
        self.panel.in_place = False
        self.app.main.items.append(Item(None, 86390, 20, kind="transition"))
        with self.assertRaisesRegex(sr.SpeedRampError, "Turn off Use whole clips"):
            self.panel.apply()

    def test_whole_clips_in_a_new_timeline(self):
        self.lay_long_clips()
        self.panel.in_place = False
        self.assertIn("new timeline", self.panel.apply()[1])
        self.assertEqual(
            [(item.start, item.length) for item in self.app.current.GetItemListInTrack("video", 1)],
            [(86400, 59), (86459, 73), (86880, 240), (87120, 240)],
        )

    def test_backup_copies_are_left_alone(self):
        self.app.main.name = "Edit (before whips)"
        with self.assertRaisesRegex(sr.SpeedRampError, "backup copy. Open Edit first"):
            self.panel.apply()


if __name__ == "__main__":
    unittest.main()
