import os
import struct
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion import speed_ramp as sr
from cinemotion.resolve_bridge import ResolveBridge

PLAIN = "024014000000000000"


def clip_xml(name, start, blob=PLAIN, length=48):
    return (
        f'<Sm2TiVideoClip DbId="x"><Name>{name}</Name><Start>{start}</Start><Duration>{length}</Duration>'
        f"<MediaTimemapBA>{blob}</MediaTimemapBA><pVer><Name>Version 1</Name></pVer></Sm2TiVideoClip>"
    )


def write_drt(path, clips):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("project.xml", "<p/>")
        archive.writestr("SeqContainer/a.xml", "<s>" + "".join(clip_xml(*clip) for clip in clips) + "</s>")


class CurveTests(unittest.TestCase):
    def test_out_is_the_annie_dr_whip_with_one_frame_left(self):
        curve = sr.whip_out_curve(0, 48, 120)
        self.assertEqual(
            curve.points,
            ((0, 0, None), (41, 41, (-34.875, -34.875, 6, 78)), (47, 119, sr.NO_HANDLES), (48, 120, sr.NO_HANDLES)),
        )
        self.assertEqual((curve.percent, curve.soft), (1300, False))

    def test_in_matches_annie_dr_bedroom_whip(self):
        curve = sr.whip_in_curve(0, 48, 120)
        self.assertEqual(curve.points, ((0, 0, None), (3, 68, (-3, -68, 21.5, 21.5)), (48, 113, sr.NO_HANDLES)))
        self.assertEqual((curve.percent, curve.soft), (2267, False))

    def test_trimmed_clips_cover_hidden_frames(self):
        out, into = sr.whip_out_curve(22, 51, 120), sr.whip_in_curve(24, 47, 120)
        self.assertEqual(out.points[1][:2], (66, 66))
        self.assertEqual(out.points[-1][:2], (73, 120))
        self.assertEqual(into.points[1], (24, 24, sr.NO_HANDLES))
        self.assertEqual(into.points[2][:2], (27, 76))
        self.assertEqual(into.points[-1][:2], (71, 120))

    def test_long_clips_keep_the_same_speed(self):
        self.assertEqual(sr.whip_out_curve(0, 48, 240).percent, 1300)
        self.assertEqual(sr.whip_in_curve(0, 48, 240).percent, 2267)

    def test_three_second_clips_are_soft(self):
        out, into = sr.whip_out_curve(0, 48, 72), sr.whip_in_curve(0, 48, 72)
        self.assertEqual((out.percent, out.soft), (500, True))
        self.assertEqual((into.percent, into.soft), (900, True))

    def test_short_or_unspared_clips_are_refused(self):
        for make in (sr.whip_out_curve, sr.whip_in_curve):
            with self.assertRaisesRegex(sr.SpeedRampError, "too short"):
                make(0, 8, 120)
            with self.assertRaisesRegex(sr.SpeedRampError, "no spare footage"):
                make(0, 48, 47)

    def test_zero_adjustment_is_the_default_ramp(self):
        for make, length in ((sr.whip_out_curve, 48), (sr.whip_in_curve, 48), (sr.whip_out_curve, 30)):
            self.assertEqual(make(0, length, 120), make(0, length, 120, 24, sr.Adjust(0, 0)))

    def test_position_moves_the_keyframe_away_from_the_cut(self):
        out = sr.whip_out_curve(0, 48, 240, 24, sr.Adjust(position=2))
        self.assertEqual((out.points[1][0], out.points[2][0], out.points[3][0]), (39, 47, 48))
        self.assertEqual(out.percent, 975)
        self.assertEqual(sr.whip_out_curve(0, 48, 240, 24, sr.Adjust(position=-2)).percent, 1950)
        into = sr.whip_in_curve(0, 48, 240, 24, sr.Adjust(position=2))
        self.assertEqual((into.points[1][0], into.percent), (5, 1360))

    def test_ease_changes_only_the_100_percent_handle(self):
        out = sr.whip_out_curve(0, 48, 240, 24, sr.Adjust(ease=-10))
        self.assertEqual(out.points[1][2], (-24.875, -24.875, 6, 78))
        into = sr.whip_in_curve(0, 48, 240, 24, sr.Adjust(ease=10))
        self.assertEqual(into.points[1][2], (-3, -68, 31.5, 31.5))
        self.assertEqual((out.percent, into.percent), (1300, 2267))

    def test_ease_still_shortens_when_the_default_does_not_fit(self):
        self.assertEqual(sr.whip_out_curve(0, 30, 120).points[1][2][0], -23)
        self.assertEqual(sr.whip_out_curve(0, 30, 120, 24, sr.Adjust(ease=-5)).points[1][2][0], -18)

    def test_adjustments_stop_at_the_clip_limits(self):
        out = sr.whip_out_curve(0, 48, 240, 24, sr.Adjust(-50, 50))
        self.assertEqual((out.used.position, out.position_range), (-4, (-4, 35)))
        self.assertEqual(out.points[1][2][0], -44.875)
        into = sr.whip_in_curve(0, 48, 240, 24, sr.Adjust(-50, -50))
        self.assertEqual((into.used.position, into.position_range), (-2, (-2, 39)))
        self.assertGreaterEqual(into.points[1][2][2], 1)
        for curve in (out, into, sr.whip_out_curve(0, 48, 240, 24, sr.Adjust(99, 99))):
            times = [point[0] for point in curve.points]
            self.assertEqual(times, sorted(set(times)))

    def test_a_longer_burst_is_not_called_short_on_footage(self):
        self.assertFalse(sr.whip_out_curve(0, 48, 240, 24, sr.Adjust(position=8)).soft)

    def test_30_fps_uses_the_same_seconds(self):
        curve = sr.whip_out_curve(0, 60, 150, 30)
        self.assertEqual(curve.percent, round(curve.points[2][1] - curve.points[1][1]) * 100 // 8)
        self.assertEqual(curve.points[-1][0], 60)


class WholeClipTests(unittest.TestCase):
    """The numbers come from a 15 s and a 22 s clip Joe ramped by hand."""

    def test_first_clip_matches_joe_with_a_longer_start(self):
        self.assertEqual(sr.whole_out_curve(3093, 352).length, 59)
        curve = sr.whole_out_curve(3093, 352, 24, sr.Adjust(position=-22))
        self.assertEqual(curve.points, (
            (0, 0, None),
            (3125, 3125, (-30.5, -30.5, 4, 319)),
            (3129, 3444, sr.NO_HANDLES),
            (3130, 3445, sr.NO_HANDLES),
        ))
        self.assertEqual((curve.length, curve.percent, curve.soft), (37, 7975, False))

    def test_second_clip_matches_joe_with_a_longer_end(self):
        self.assertEqual(sr.whole_in_curve(0, 522).length, 73)
        curve = sr.whole_in_curve(0, 522, 24, sr.Adjust(position=-38))
        self.assertEqual(curve.points, ((0, 0, None), (4, 491, (-4, -491, 21.9, 21.9)), (35, 522, sr.NO_HANDLES)))
        self.assertEqual((curve.length, curve.percent), (35, 12275))

    def test_speed_follows_length_and_all_footage_plays(self):
        for make in (sr.whole_out_curve, sr.whole_in_curve):
            curves = [make(100, length) for length in (120, 240, 480)]
            self.assertEqual(len({curve.length for curve in curves}), 1)
            self.assertEqual([curve.points[-1][1] for curve in curves], [220, 340, 580])
            self.assertLess(curves[0].percent, curves[1].percent)
            self.assertLess(curves[1].percent, curves[2].percent)

    def test_position_changes_the_finished_length(self):
        self.assertEqual(sr.whole_out_curve(0, 240, 24, sr.Adjust(position=10)).length, 69)
        self.assertEqual(sr.whole_in_curve(0, 240, 24, sr.Adjust(position=-10)).length, 63)
        limited = sr.whole_in_curve(0, 240, 24, sr.Adjust(-99, -99))
        self.assertEqual((limited.length, limited.points[1][2][2]), (10, 1))

    def test_30_fps_keeps_the_same_seconds(self):
        self.assertEqual(sr.whole_out_curve(0, 300, 30).length, 74)

    def test_short_clips(self):
        self.assertTrue(sr.whole_out_curve(0, 80).soft)
        with self.assertRaisesRegex(sr.SpeedRampError, "Turn off Use whole clips"):
            sr.whole_out_curve(0, 60)
        with self.assertRaisesRegex(sr.SpeedRampError, "Turn off Use whole clips"):
            sr.whole_in_curve(0, 76)


class FormatTests(unittest.TestCase):
    def test_keyframe_bytes_match_resolve(self):
        points = ((0, 0, None), (42, 42, (-33, -33, 6, 78)), (48, 120, None))
        # Read from a timeline saved by Resolve 21.2.
        expected = (
            "0a000a4409000000000000fc3f11000000000000fc3f1a30000000000000f6bf000000000000f6bf000000000000d03f"
            "0000000000000a40000000000000000000000000000000000a12090000000000000040110000000000001440"
        )
        self.assertEqual(sr.encode_keyframes(points, 24).hex(), expected)

    def test_timemap_is_retime_speed_and_uncompressed(self):
        blob = sr.encode_timemap(sr.whip_out_curve(0, 48, 120).points, 24, 5.0)
        self.assertEqual(sr.timemap_mode(blob), 2)
        self.assertEqual(struct.unpack(">II", blob[:8]), (1, 8))
        self.assertIn(b"\x80" + sr.encode_keyframes(sr.whip_out_curve(0, 48, 120).points, 24), blob)
        self.assertIsNone(sr.timemap_mode(bytes.fromhex(PLAIN)))

    def test_curve_that_stops_early_keeps_the_media_end(self):
        # Resolve drops the ease when this is the end of the curve instead.
        curve = sr.whip_out_curve(0, 35, 120)
        self.assertLess(curve.points[-1][1], 120)
        with tempfile.TemporaryDirectory() as folder:
            source, dest = os.path.join(folder, "a.drt"), os.path.join(folder, "b.drt")
            write_drt(source, [("A", 0)])
            sr.patch_drt(source, dest, {("A", 0): curve}, 24)
            blob = sr.read_timemaps(dest)[("A", 0)][0]
        key = "LastValidYOffset".encode("utf-16-be")
        index = blob.index(key) + len(key) + 5
        self.assertEqual(struct.unpack(">d", blob[index:index + 8])[0], 5.0)

    def test_patch_changes_only_the_chosen_clips(self):
        with tempfile.TemporaryDirectory() as folder:
            source, dest = os.path.join(folder, "a.drt"), os.path.join(folder, "b.drt")
            write_drt(source, [("A &amp; B.mp4", 0), ("A &amp; B.mp4", 48), ("C.mp4", 96)])
            sr.patch_drt(source, dest, {("A & B.mp4", 48): sr.whip_out_curve(0, 48, 120)}, 24)
            maps = sr.read_timemaps(dest)
            self.assertEqual(sr.timemap_mode(maps[("A & B.mp4", 48)][0]), 2)
            self.assertEqual(maps[("A & B.mp4", 0)][0].hex(), PLAIN)
            self.assertEqual(maps[("C.mp4", 96)][0].hex(), PLAIN)
            with zipfile.ZipFile(dest) as archive:
                self.assertEqual(archive.namelist(), ["project.xml", "SeqContainer/a.xml"])

    def test_patch_refuses_unknown_ambiguous_or_ramped_clips(self):
        curve = sr.whip_out_curve(0, 48, 120)
        with tempfile.TemporaryDirectory() as folder:
            source, dest = os.path.join(folder, "a.drt"), os.path.join(folder, "b.drt")
            write_drt(source, [("A", 0), ("A", 0), ("R", 48, sr.encode_timemap(curve.points, 24, 5.0).hex())])
            for key, message in ((("X", 0), "identify"), (("A", 0), "identify"), (("R", 48), "already has")):
                with self.assertRaisesRegex(sr.SpeedRampError, message):
                    sr.patch_drt(source, dest, {key: curve}, 24)
                self.assertFalse(os.path.exists(dest))


class FakeMedia:
    def __init__(self, fps=24.0, kind="Video", name="media"):
        self.fps, self.kind, self.name, self.usage = fps, kind, name, "1"

    def GetClipProperty(self):
        return {"FPS": self.fps, "Type": self.kind, "Usage": self.usage}

    def GetUniqueId(self):
        return id(self)

    def GetName(self):
        return self.name


class FakeItem:
    def __init__(self, name, start, length, hidden=0, spare=73, kind="video", speed=100.0, fps=24.0):
        self.name, self.start, self.length = name, start, length
        self.hidden, self.spare, self.kind, self.speed = hidden, spare, kind, speed
        self.media = FakeMedia(fps) if kind == "video" else None

    def GetName(self):
        return self.name

    def GetType(self):
        return self.kind

    def GetStart(self):
        return self.start

    def GetEnd(self):
        return self.start + self.length

    def GetDuration(self):
        return self.length

    def GetLeftOffset(self):
        return self.hidden

    def GetRightOffset(self):
        return self.spare

    def GetSpeed(self):
        return {"Percentage": self.speed}

    def GetMediaPoolItem(self):
        return self.media


class FakeTimeline:
    def __init__(self, name, items, timecode="01:00:02:00"):
        self.name, self.items, self.timecode, self.blobs = name, items, timecode, {}
        self.look = ""

    def GetName(self):
        return self.name

    def SetName(self, name):
        self.name = name
        return True

    def GetUniqueId(self):
        return id(self)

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
        return 1 if kind == "video" else 0

    def GetItemListInTrack(self, kind, index):
        return self.items

    def ExportFrame(self, frame, options):
        return {"success": True, "data": f"{frame}{self.look}"}

    def Export(self, path, kind, subtype):
        FakeTimeline.last_export = self
        write_drt(path, [(i.name, i.start, self.blobs.get(i.start, PLAIN)) for i in self.items if i.kind == "video"])
        return True


class FakeFolder:
    def __init__(self):
        self.clips = []

    def GetClipList(self):
        return list(self.clips)


class FakeApp:
    """Resolve, project and media pool in one object."""

    EXPORT_DRT, EXPORT_NONE = "drt", "none"

    def __init__(self, timeline):
        self.timelines, self.current, self.page = [timeline], timeline, "cut"
        self.folder, self.drop_mode, self.shift = FakeFolder(), False, 0

    def GetProjectManager(self):
        return self

    def GetCurrentProject(self):
        return self

    def GetMediaPool(self):
        return self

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

    def GetCurrentFolder(self):
        return self.folder

    def SetCurrentFolder(self, folder):
        return True

    def DeleteTimelines(self, timelines):
        self.timelines = [timeline for timeline in self.timelines if timeline not in timelines]
        self.page = "edit"
        for timeline in timelines:
            if getattr(timeline, "song", None):
                timeline.song.usage = "0"
        return True

    def DeleteClips(self, clips):
        self.folder.clips = [clip for clip in self.folder.clips if clip not in clips]
        return True

    def ImportTimelineFromFile(self, path):
        base = FakeTimeline.last_export
        items = [FakeItem(i.name, i.start + self.shift, i.length, kind=i.kind) for i in base.items]
        created = FakeTimeline("import", items, "01:00:00:00")
        if not self.drop_mode:
            created.blobs = {start: blobs[0].hex() for (_, start), blobs in sr.read_timemaps(path).items()}
        self.timelines.append(created)
        self.current, self.page = created, "edit"
        created.song = FakeMedia(kind="Audio", name="song.mp3 import")
        self.folder.clips += [FakeMedia(kind="Timeline"), created.song]
        return created


class FingerprintTests(unittest.TestCase):
    def test_export_noise_is_ignored(self):
        stamp = "LastModTime".encode("utf-16-be").hex() + "0000000400"
        texts = [
            f'<A DbId="{uid}"><Body>{body}</Body><DbSavedTime>{saved}</DbSavedTime><F>{stamp}{time}</F><In>5</In></A>'
            for uid, body, saved, time in (
                ("21a790f8-775e-4a18-ace5-26653c73a125", "81aa", "1", "00000001874333d0"),
                ("0b3f2c11-1111-4222-8333-123456789abc", "81bb", "2", "000000018743bff1"),
            )
        ]
        self.assertEqual(sr._stable_text(texts[0]), sr._stable_text(texts[1]))
        self.assertIn("<In>5</In>", sr._stable_text(texts[0]))


class RamperTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            FakeItem("a", 86400, 48),
            FakeItem("b", 86448, 48),
            FakeItem("c", 86496, 48),
            FakeItem("d", 86544, 48),
            FakeItem("dissolve", 86592, 12, kind="transition"),
            FakeItem("e", 86592, 48),
        ]
        self.timeline = FakeTimeline("Edit", self.items)
        self.app = FakeApp(self.timeline)
        self.ramper = sr.SpeedRamper(ResolveBridge(self.app))

    def test_nearest_cut_follows_the_playhead_and_skips_transitions(self):
        self.assertEqual([cut.frame for cut in self.ramper.cuts()], [86448, 86496, 86544])
        self.assertEqual(self.ramper.nearest_cut().frame, 86448)
        self.timeline.timecode = "01:00:08:00"
        self.assertEqual(self.ramper.nearest_cut().frame, 86544)

    def test_apply_creates_a_new_timeline_and_restores_the_cut_page(self):
        result = self.ramper.apply([self.ramper.plan(self.ramper.nearest_cut())])
        self.assertEqual((result.name, result.original_name), ("Edit whip", "Edit"))
        self.assertIs(self.app.current, result.timeline)
        self.assertEqual((self.app.page, result.timeline.timecode), ("cut", "01:00:02:00"))
        self.assertEqual(self.timeline.blobs, {})
        self.assertEqual(result.warnings, ["Resolve added song.mp3 import to the Media Pool. Keep it: the new timeline uses it"])

    def test_several_cuts_share_one_new_timeline(self):
        cuts = self.ramper.cuts()
        self.ramper.apply([self.ramper.plan(cuts[0]), self.ramper.plan(cuts[2])])
        self.assertEqual(len(self.app.timelines), 2)
        self.app.current = self.timeline
        with self.assertRaisesRegex(sr.SpeedRampError, "two whips"):
            self.ramper.apply([self.ramper.plan(cuts[0]), self.ramper.plan(cuts[1])])

    def test_names_do_not_pile_up(self):
        self.timeline.name = "Edit whip"
        self.assertEqual(self.ramper._new_name("Edit whip"), "Edit whip 2")

    def test_failed_check_removes_the_new_timeline(self):
        for setting, value, message in (("drop_mode", True, "eased ramp"), ("shift", 1, "did not match")):
            self.app.drop_mode, self.app.shift = False, 0
            setattr(self.app, setting, value)
            with self.assertRaisesRegex(sr.SpeedRampError, message):
                self.ramper.apply([self.ramper.plan(self.ramper.cuts()[0])])
            self.assertEqual(self.app.timelines, [self.timeline])
            self.assertIs(self.app.current, self.timeline)
            self.assertEqual(self.app.page, "cut")
            self.assertNotIn("song.mp3 import", [clip.name for clip in self.app.folder.clips])

    def test_plan_warns_about_short_clips_and_refuses_unsupported_ones(self):
        self.items[0].spare = 25
        warnings = self.ramper.plan(self.ramper.cuts()[0]).warnings
        self.assertEqual(len(warnings), 1)
        self.assertIn("500%", warnings[0])
        self.items[0].speed = -100.0
        with self.assertRaisesRegex(sr.SpeedRampError, "already has a speed change"):
            self.ramper.plan(self.ramper.cuts()[0])
        self.items[0].speed, self.items[0].media.fps = 100.0, 30.0
        with self.assertRaisesRegex(sr.SpeedRampError, "matching frame rates"):
            self.ramper.plan(self.ramper.cuts()[0])


if __name__ == "__main__":
    unittest.main()
