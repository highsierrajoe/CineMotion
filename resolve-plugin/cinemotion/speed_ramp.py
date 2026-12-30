"""Eased speed-ramp "whips" across a cut, as native Resolve retime curves.

Resolve's scripting API cannot set speed keyframes, and pasting a curve with
``CopyAttributes`` loses its ease. Instead the timeline is exported as a DRT,
the curves of the chosen clips are replaced, and the DRT is imported as a new
timeline. The original timeline is never changed.

The DRT curve format is undocumented (checked with Resolve 21.2), so the new
timeline is verified and removed again if anything looks wrong.
"""

from __future__ import annotations

import hashlib
import html
import math
import os
import re
import shutil
import struct
import tempfile
import time
import uuid
import zipfile
from dataclasses import dataclass, field

from .resolve_bridge import ResolveBridgeError, _call

# Based on Joe's bedroom whip from the 16444 Annie Dr edit, in frames at 24 fps.
BASE_FPS = 24.0
OUT_BURST = 6
OUT_TAIL = 1  # Joe keeps one frame at 100% before the cut: it plays smoother.
OUT_EASE = 34.875
OUT_BURST_SOURCE = 78
IN_BURST = 3
IN_EASE = 21.5
IN_BURST_SOURCE = 68
MIN_NORMAL = 6

# "Use whole clip": everything on the timeline plays, squeezed into a few frames.
# Based on a pair Joe built by hand from 15 s and 22 s clips. The first clip's
# ease only becomes visible about 18 frames before its keyframe, so 54 frames
# give the 1.5 seconds of normal speed he wants before the whip. The second
# clip settles about 21 frames after its keyframe, so 69 frames end it with
# 2 seconds at normal speed, enough to trim.
WHOLE_BURST = 4
WHOLE_OUT_NORMAL = 54
WHOLE_OUT_EASE = 30.5
WHOLE_IN_NORMAL = 69
WHOLE_IN_EASE = 21.9

FRAME_OPTIONS = {"outputType": "encodedString", "encodedImageFormat": "png", "maxDimension": 320}
PLAYHEAD_ATTEMPTS = 10
PLAYHEAD_WAIT = 0.1

# With less footage than this for the burst the whip works but looks soft, so
# the user is asked first.
OUT_SOFT_SOURCE = 48
IN_SOFT_SOURCE = 30

# Shortest bursts the position setting can reach, in frames.
OUT_MIN_BURST = 2
IN_MIN_BURST = 1

# 1 puts the handles on the Retime Frame curve, 2 on the Retime Speed curve.
MODE_RETIME_SPEED = 2
PLAIN_TIMEMAP_BYTES = 9
NO_HANDLES = (0.0, 0.0, 0.0, 0.0)

_CLIP_RE = re.compile(r"<Sm2TiVideoClip\b.*?</Sm2TiVideoClip>", re.S)
_NAME_RE = re.compile(r"<Name>([^<]*)</Name>")
_START_RE = re.compile(r"<Start>(-?\d+)</Start>")
_DURATION_RE = re.compile(r"<Duration>\d+</Duration>")
_ID_RE = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
# Parts of a DRT that change on every export: IDs, save times, and grades, which
# Resolve compresses differently each time.
_VOLATILE_RES = (
    _ID_RE,
    re.compile(r"<Body>.*?</Body>", re.S),
    re.compile(r"<(DbSavedTime|LastChangedTime|LastRenderedTime)>[^<]*</\1>"),
    re.compile("LastModTime".encode("utf-16-be").hex() + r"0000000400[0-9a-f]{16}"),
)
_TIMEMAP_RE = re.compile(r"<MediaTimemapBA>([0-9a-fA-F]*)</MediaTimemapBA>")


class SpeedRampError(ResolveBridgeError):
    pass


@dataclass(frozen=True)
class Adjust:
    """Frames added to the default ramp of one clip.

    A positive position moves the speed keyframe away from the cut, on either
    side of it. A positive ease makes the speed change take longer.
    """

    position: int = 0
    ease: int = 0


@dataclass(frozen=True)
class WhipSettings:
    outgoing: Adjust = Adjust()
    incoming: Adjust = Adjust()
    whole_clip: bool = False


@dataclass(frozen=True)
class Curve:
    """Keyframes as (time, source, handles) in frames, with the peak speed."""

    points: tuple
    percent: int
    soft: bool
    ease: int = 0
    used: Adjust = Adjust()
    position_range: tuple = (0, 0)
    ease_range: tuple = (0, 0)
    length: int = 0  # New length on the timeline; 0 leaves it alone.


@dataclass(frozen=True)
class ClipInfo:
    name: str
    start: int
    length: int
    hidden: int
    spare: int

    @property
    def last_source_frame(self):
        return self.hidden + self.length + self.spare - 1


@dataclass(frozen=True)
class Cut:
    track: int
    frame: int
    outgoing: object
    incoming: object


@dataclass
class WhipPlan:
    cut: Cut
    out_clip: ClipInfo
    in_clip: ClipInfo
    out_curve: Curve
    in_curve: Curve
    settings: WhipSettings = WhipSettings()

    @property
    def result(self):
        """Both clips as (name, start, length) once ramped. The first stays put."""
        first = self.out_curve.length or self.out_clip.length
        return (
            (self.out_clip.name, self.out_clip.start, first),
            (self.in_clip.name, self.out_clip.start + first, self.in_curve.length or self.in_clip.length),
        )

    @property
    def warnings(self):
        found = []
        for clip, curve in ((self.out_clip, self.out_curve), (self.in_clip, self.in_curve)):
            if curve.soft:
                problem = "is short" if self.settings.whole_clip else "has little spare footage"
                found.append(
                    f"{clip.name} {problem}, so its ramp only reaches about {curve.percent}%. "
                    "Use a clip of 5 seconds or more for a full whip."
                )
        return found


@dataclass
class WhipResult:
    timeline: object
    name: str
    original_name: str
    plans: list
    warnings: list = field(default_factory=list)
    media: list = field(default_factory=list)


# --- Curve math ---------------------------------------------------------------

def _scale(fps):
    return float(fps) / BASE_FPS


def _clamp(value, low, high):
    return max(low, min(high, value))


def _adjusted(default_burst, min_burst, default_ease, room, minimum, adjust):
    """Apply the user's frames within what the clip allows.

    ``room`` is the clip length shared by the burst and the 100% part.
    """
    position_range = (min(0, min_burst - default_burst), max(0, math.floor(room - minimum - default_burst)))
    position = _clamp(adjust.position, *position_range)
    burst = default_burst + position
    normal = room - burst
    base = min(default_ease, normal)
    ease_range = (min(0, math.ceil(1 - base)), max(0, math.floor(normal - base)))
    ease = _clamp(adjust.ease, *ease_range)
    return burst, normal, base + ease, Adjust(position, ease), position_range, ease_range


def whip_out_curve(hidden, length, last_source, fps=BASE_FPS, adjust=Adjust()):
    """100%, ease into a burst near the end, then one frame at 100%."""
    scale = _scale(fps)
    tail = max(1, round(OUT_TAIL * scale))
    default_burst, minimum = max(1, round(OUT_BURST * scale)), MIN_NORMAL * scale
    if length - tail - default_burst < minimum:
        raise SpeedRampError("The outgoing clip is too short on the timeline for a whip")
    burst, normal, ease, used, position_range, ease_range = _adjusted(
        default_burst, OUT_MIN_BURST, OUT_EASE * scale, length - tail, minimum, adjust
    )
    key = hidden + normal
    burst_source = min(last_source - tail - key, round(OUT_BURST_SOURCE * scale))
    if burst_source <= burst:
        raise SpeedRampError("The outgoing clip has no spare footage after its out point")
    percent = round(burst_source / burst * 100)
    points = (
        (0, 0, None),
        (key, key, (-ease, -ease, burst, burst_source)),
        (key + burst, key + burst_source, NO_HANDLES),
        (key + burst + tail, key + burst_source + tail, NO_HANDLES),
    )
    soft = burst_source < OUT_SOFT_SOURCE * scale
    return Curve(points, percent, soft, round(ease), used, position_range, ease_range)


def whip_in_curve(hidden, length, last_source, fps=BASE_FPS, adjust=Adjust()):
    """Start in a burst, then ease down to 100%."""
    scale = _scale(fps)
    default_burst, minimum = max(1, round(IN_BURST * scale)), MIN_NORMAL * scale
    if length - default_burst < minimum:
        raise SpeedRampError("The incoming clip is too short on the timeline for a whip")
    burst, normal, ease, used, position_range, ease_range = _adjusted(
        default_burst, IN_MIN_BURST, IN_EASE * scale, length, minimum, adjust
    )
    burst_source = min(last_source - hidden - normal, round(IN_BURST_SOURCE * scale))
    if burst_source <= burst:
        raise SpeedRampError("The incoming clip has no spare footage after its out point")
    percent = round(burst_source / burst * 100)
    points = [(0, 0, None)]
    if hidden:
        # The curve also covers the frames trimmed off the start of the clip.
        points.append((hidden, hidden, NO_HANDLES))
    points.append((hidden + burst, hidden + burst_source, (-burst, -burst_source, ease, ease)))
    points.append((hidden + length, hidden + burst_source + normal, NO_HANDLES))
    soft = burst_source < IN_SOFT_SOURCE * scale
    return Curve(tuple(points), percent, soft, round(ease), used, position_range, ease_range)


def _whole_parts(length, normal, tail, default_ease, soft_source, side, scale, adjust):
    """Frames for a clip squeezed into a burst plus ``normal`` frames at 100%.

    Here the position setting changes the frames at 100%, and with them how
    long the finished clip is.
    """
    burst = max(1, round(WHOLE_BURST * scale))
    default, minimum = round(normal * scale), round(MIN_NORMAL * scale)
    room = length - tail - 2 * burst  # The burst has to be faster than 100%.
    if default > room:
        raise SpeedRampError(f"The {side} clip is too short for this. Turn off Use whole clips")
    position_range = (minimum - default, room - default)
    position = _clamp(adjust.position, *position_range)
    normal = default + position
    base = min(default_ease * scale, normal)
    ease_range = (min(0, math.ceil(1 - base)), max(0, math.floor(normal - base)))
    ease = _clamp(adjust.ease, *ease_range)
    source = length - normal - tail
    return burst, normal, source, base + ease, dict(
        percent=round(source / burst * 100),
        soft=source < soft_source * scale,
        ease=round(base + ease),
        used=Adjust(position, ease),
        position_range=position_range,
        ease_range=ease_range,
        length=burst + normal + tail,
    )


def whole_out_curve(hidden, length, fps=BASE_FPS, adjust=Adjust()):
    """100%, then the rest of the clip in one burst, then a frame at 100%."""
    scale = _scale(fps)
    tail = max(1, round(OUT_TAIL * scale))
    burst, normal, source, ease, details = _whole_parts(
        length, WHOLE_OUT_NORMAL, tail, WHOLE_OUT_EASE, OUT_SOFT_SOURCE, "outgoing", scale, adjust
    )
    key = hidden + normal
    return Curve(points=(
        (0, 0, None),
        (key, key, (-ease, -ease, burst, source)),
        (key + burst, key + source, NO_HANDLES),
        (key + burst + tail, key + source + tail, NO_HANDLES),
    ), **details)


def whole_in_curve(hidden, length, fps=BASE_FPS, adjust=Adjust()):
    """Most of the clip in one burst, then ease down to 100%."""
    burst, normal, source, ease, details = _whole_parts(
        length, WHOLE_IN_NORMAL, 0, WHOLE_IN_EASE, IN_SOFT_SOURCE, "incoming", _scale(fps), adjust
    )
    start = ((0, 0, None),) + (((hidden, hidden, NO_HANDLES),) if hidden else ())
    return Curve(points=start + (
        (hidden + burst, hidden + source, (-burst, -source, ease, ease)),
        (hidden + burst + normal, hidden + length, NO_HANDLES),
    ), **details)


# --- DRT curve format ---------------------------------------------------------

def _varint(value):
    out = b""
    while True:
        byte = value & 0x7F
        value >>= 7
        if not value:
            return out + bytes([byte])
        out += bytes([byte | 0x80])


def encode_keyframes(points, fps):
    out = b""
    for moment, source, handles in points:
        body = b""
        if moment:
            body += b"\x09" + struct.pack("<d", moment / fps)
        if source:
            body += b"\x11" + struct.pack("<d", source / fps)
        if handles is not None:
            values = [value / fps for value in handles] + [0.0, 0.0]
            body += b"\x1a\x30" + struct.pack("<6d", *values)
        out += b"\x0a" + _varint(len(body)) + body
    return out


def _entry(key, kind, data):
    name = key.encode("utf-16-be")
    return struct.pack(">I", len(name)) + name + struct.pack(">I", kind) + b"\x00" + data


def _sized(data):
    return struct.pack(">I", len(data)) + data


def plain_source_end(blob):
    """Seconds of source stored on a clip without a speed change."""
    if len(blob) != PLAIN_TIMEMAP_BYTES or blob[0] != 2:
        return None
    return struct.unpack(">d", blob[1:])[0]


def encode_timemap(points, fps, source_end):
    """Serialize a curve the way Resolve stores it in ``MediaTimemapBA``.

    ``source_end`` is the end of the media in seconds. With any other value
    Resolve quietly drops the ease.
    """
    entries = [
        _entry("YMin", 6, struct.pack(">d", -1.0)),
        _entry("YMax", 6, struct.pack(">d", -1.0)),
        _entry("XMax", 6, struct.pack(">d", points[-1][0] / fps)),
        _entry("UniqueId", 10, _sized(str(uuid.uuid4()).encode("utf-16-be"))),
        _entry("Mode", 2, struct.pack(">I", MODE_RETIME_SPEED)),
        _entry("LastValidYOffset", 6, struct.pack(">d", source_end)),
        # 0x80 marks uncompressed data; Resolve writes 0x81 plus zstd.
        _entry("KeyframesBA", 12, _sized(b"\x80" + encode_keyframes(points, fps))),
        _entry("DbType", 10, _sized("Sm2TimeMap".encode("utf-16-be"))),
    ]
    return struct.pack(">II", 1, len(entries)) + b"".join(entries)


def timemap_mode(data):
    """Return the curve mode, or None for a plain clip or a curve without one."""
    marker = _sized("Mode".encode("utf-16-be")) + struct.pack(">I", 2) + b"\x00"
    index = data.find(marker)
    if index < 0:
        return None
    index += len(marker)
    return struct.unpack(">I", data[index:index + 4])[0]


def _stable_text(xml):
    for pattern in _VOLATILE_RES:
        xml = pattern.sub("", xml)
    return xml


def _clip_key(xml):
    name, start = _NAME_RE.search(xml), _START_RE.search(xml)
    if not name or not start:
        return None
    return html.unescape(name.group(1)), int(start.group(1))


def _sequence_names(archive):
    return [name for name in archive.namelist() if name.startswith("SeqContainer") and name.endswith(".xml")]


def read_timemaps(path):
    """Return {(clip name, start frame): [curve bytes, ...]} for a DRT file."""
    found = {}
    with zipfile.ZipFile(path) as archive:
        for name in _sequence_names(archive):
            for match in _CLIP_RE.finditer(archive.read(name).decode("utf-8")):
                key, blob = _clip_key(match.group(0)), _TIMEMAP_RE.search(match.group(0))
                if key and blob:
                    found.setdefault(key, []).append(bytes.fromhex(blob.group(1)))
    return found


def moved_layout(layout, moves):
    """What ``SpeedRamper._layout`` should return after the moves."""
    changed = []
    for kind, track, item_type, name, start, length in layout:
        if kind == "video" and item_type != "transition":
            start, length = moves.get((name, start), (start, length))
        changed.append((kind, track, item_type, name, start, length))
    return changed


def patch_drt(source, dest, curves, fps, moves=None):
    """Copy a DRT, replacing the curves of ``{(clip name, start frame): Curve}``.

    ``moves`` gives clips a new ``(start, length)``, by the same key.
    """
    moves = moves or {}
    existing = read_timemaps(source)
    for key in curves:
        blobs = existing.get(key, [])
        if len(blobs) != 1:
            raise SpeedRampError(f"Could not identify {key[0]} in the exported timeline")
        if plain_source_end(blobs[0]) is None:
            raise SpeedRampError(f"{key[0]} already has a speed change. Reset its speed first")

    def replace(match):
        xml = match.group(0)
        curve = curves.get(_clip_key(xml))
        if curve is None:
            return xml
        plain = bytes.fromhex(_TIMEMAP_RE.search(xml).group(1))
        blob = encode_timemap(curve.points, fps, plain_source_end(plain)).hex()
        xml = _TIMEMAP_RE.sub(f"<MediaTimemapBA>{blob}</MediaTimemapBA>", xml, count=1)
        if _clip_key(match.group(0)) in moves:
            start, length = moves[_clip_key(match.group(0))]
            xml = _START_RE.sub(f"<Start>{start}</Start>", xml, count=1)
            xml = _DURATION_RE.sub(f"<Duration>{length}</Duration>", xml, count=1)
        return xml

    with zipfile.ZipFile(source) as archive, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
        sequences = set(_sequence_names(archive))
        for info in archive.infolist():
            data = archive.read(info.filename)
            if info.filename in sequences:
                data = _CLIP_RE.sub(replace, data.decode("utf-8")).encode("utf-8")
            out.writestr(info.filename, data)


# --- Resolve ------------------------------------------------------------------

def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class SpeedRamper:
    def __init__(self, bridge):
        self.bridge = bridge
        self.resolve = bridge.resolve
        self.project = bridge.project
        self.media_pool = bridge.media_pool

    def timeline(self):
        timeline = self.project.GetCurrentTimeline()
        if not timeline:
            raise SpeedRampError("Open a timeline first")
        return timeline

    def timeline_fps(self, timeline):
        settings = _call(timeline, "GetSettings") or {}
        return _number(settings.get("timelineFrameRate")) or self.bridge.fps()

    def cuts(self, timeline=None):
        """Straight cuts between two neighboring video clips."""
        timeline = timeline or self.timeline()
        found = []
        for track in range(1, int(timeline.GetTrackCount("video") or 0) + 1):
            items = list(timeline.GetItemListInTrack("video", track) or [])
            transitions = [item for item in items if item.GetType() == "transition"]
            clips = sorted(
                (item for item in items if item.GetType() == "video" and _call(item, "GetMediaPoolItem")),
                key=lambda item: item.GetStart(),
            )
            for left, right in zip(clips, clips[1:]):
                frame = int(right.GetStart())
                if int(left.GetEnd()) != frame:
                    continue
                if any(item.GetStart() <= frame <= item.GetEnd() for item in transitions):
                    continue
                found.append(Cut(track, frame, left, right))
        return found

    def nearest_cut(self, timeline=None):
        """The cut closest to the playhead. Works on the Cut and Edit pages."""
        timeline = timeline or self.timeline()
        cuts = self.cuts(timeline)
        if not cuts:
            raise SpeedRampError("There is no straight cut between two clips on this timeline")
        playhead = self.bridge.playhead_frame(timeline)
        return min(cuts, key=lambda cut: (abs(cut.frame - playhead), cut.track))

    def clip_info(self, item, fps):
        name = item.GetName()
        speed = (_call(item, "GetSpeed") or {}).get("Percentage", 100.0)
        if abs(float(speed) - 100.0) > 0.01:
            raise SpeedRampError(f"{name} already has a speed change. Reset its speed first")
        properties = _call(item.GetMediaPoolItem(), "GetClipProperty") or {}
        clip_fps = _number(properties.get("FPS"))
        if clip_fps and abs(clip_fps - fps) > 0.01:
            raise SpeedRampError(
                f"{name} is {clip_fps:g} fps but the timeline is {fps:g} fps. Whips need matching frame rates"
            )
        return ClipInfo(
            name, int(item.GetStart()), int(item.GetDuration()), int(item.GetLeftOffset()), int(item.GetRightOffset())
        )

    def plan(self, cut, timeline=None, settings=WhipSettings()):
        """Check both clips and work out their ramps without changing anything."""
        timeline = timeline or self.timeline()
        fps = self.timeline_fps(timeline)
        if settings.whole_clip and self.touches_transition(cut, timeline):
            raise SpeedRampError("One of these clips has a transition, which would be lost. Turn off Use whole clips")
        out_clip, in_clip = self.clip_info(cut.outgoing, fps), self.clip_info(cut.incoming, fps)
        return self.plan_clips(cut, out_clip, in_clip, fps, settings)

    @staticmethod
    def touches_transition(cut, timeline):
        first, last = cut.outgoing.GetStart(), cut.incoming.GetEnd()
        return any(
            item.GetType() == "transition" and item.GetStart() <= last and item.GetEnd() >= first
            for item in timeline.GetItemListInTrack("video", cut.track) or []
        )

    @staticmethod
    def plan_clips(cut, out_clip, in_clip, fps, settings=WhipSettings()):
        if settings.whole_clip:
            return WhipPlan(
                cut,
                out_clip,
                in_clip,
                whole_out_curve(out_clip.hidden, out_clip.length, fps, settings.outgoing),
                whole_in_curve(in_clip.hidden, in_clip.length, fps, settings.incoming),
                settings,
            )
        return WhipPlan(
            cut,
            out_clip,
            in_clip,
            whip_out_curve(out_clip.hidden, out_clip.length, out_clip.last_source_frame, fps, settings.outgoing),
            whip_in_curve(in_clip.hidden, in_clip.length, in_clip.last_source_frame, fps, settings.incoming),
            settings,
        )

    def _timelines(self):
        count = int(self.project.GetTimelineCount() or 0)
        return [self.project.GetTimelineByIndex(index) for index in range(1, count + 1)]

    def _new_name(self, original):
        base = re.sub(r" whip(?: \d+)?$", "", original)
        taken = {timeline.GetName() for timeline in self._timelines()}
        name, number = f"{base} whip", 2
        while name in taken:
            name, number = f"{base} whip {number}", number + 1
        return name

    @staticmethod
    def _layout(timeline):
        layout = []
        for kind in ("video", "audio", "subtitle"):
            for track in range(1, int(timeline.GetTrackCount(kind) or 0) + 1):
                for item in timeline.GetItemListInTrack(kind, track) or []:
                    layout.append((kind, track, item.GetType(), item.GetName(), item.GetStart(), item.GetDuration()))
        return layout

    def _export(self, timeline, path):
        if not timeline.Export(path, self.resolve.EXPORT_DRT, self.resolve.EXPORT_NONE) or not os.path.isfile(path):
            raise SpeedRampError("Resolve could not export the timeline")

    @staticmethod
    def _moves(plans):
        """Clips that a plan moves or shortens, as {key: (new start, new length)}."""
        moves = {}
        for plan in plans:
            for clip, (_, start, length) in zip((plan.out_clip, plan.in_clip), plan.result):
                if (start, length) != (clip.start, clip.length):
                    moves[(clip.name, clip.start)] = (start, length)
        return moves

    def _verify(self, expected_layout, created, curves, folder, moves):
        if self._layout(created) != expected_layout:
            raise SpeedRampError("The new timeline did not match the original")
        path = os.path.join(folder, "check.drt")
        self._export(created, path)
        saved = read_timemaps(path)
        for key in curves:
            key = (key[0], moves.get(key, key[1:])[0])
            if [timemap_mode(blob) for blob in saved.get(key, [])] != [MODE_RETIME_SPEED]:
                raise SpeedRampError(f"Resolve did not keep the eased ramp on {key[0]}")

    def fingerprint(self, timeline):
        """Identify a timeline's content, to tell whether the user has edited it.

        Combines the saved structure with one rendered frame per clip, which
        shows grade changes. Returns None when the timeline cannot be read;
        treat that as edited.
        """
        folder = tempfile.mkdtemp(prefix="cinemotion-ramp-")
        try:
            path = os.path.join(folder, "state.drt")
            self._export(timeline, path)
            digest = hashlib.sha256()
            with zipfile.ZipFile(path) as archive:
                texts = [_stable_text(archive.read(name).decode("utf-8")) for name in _sequence_names(archive)]
            for text in sorted(texts):
                digest.update(text.encode("utf-8"))
            for frame in self._sample_frames(timeline):
                image = timeline.ExportFrame(frame, dict(FRAME_OPTIONS))
                if not image.get("success"):
                    return None
                digest.update(image["data"].encode("ascii"))
            return digest.hexdigest()
        except Exception:
            return None
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    @staticmethod
    def _sample_frames(timeline):
        """The middle of every video clip, as offsets from the timeline start."""
        start = int(timeline.GetStartFrame())
        return sorted({
            int(item.GetStart()) - start + int(item.GetDuration()) // 2
            for track in range(1, int(timeline.GetTrackCount("video") or 0) + 1)
            for item in timeline.GetItemListInTrack("video", track) or []
            if item.GetType() != "transition"
        })

    def timeline_by_id(self, unique_id):
        for timeline in self._timelines():
            if timeline.GetUniqueId() == unique_id:
                return timeline
        return None

    @staticmethod
    def _curves(plans):
        """{(clip name, start): curve}, refusing a clip used by two whips."""
        if not plans:
            raise SpeedRampError("Choose at least one cut")
        curves = {}
        for plan in plans:
            for clip, curve in ((plan.out_clip, plan.out_curve), (plan.in_clip, plan.in_curve)):
                key = (clip.name, clip.start)
                if key in curves:
                    raise SpeedRampError(f"{clip.name} is part of two whips. Leave a clip between them")
                curves[key] = curve
        return curves

    def view(self):
        """Where the user is, to return to with ``show``."""
        page = _call(self.resolve, "GetCurrentPage")
        return page, _call(self.timeline(), "GetCurrentTimecode"), self.bridge.current_folder()

    def show(self, timeline, view):
        self._restore(timeline, *view)

    def remove(self, timeline, media):
        """Delete a whip timeline and the media Resolve imported just for it."""
        if not _call(self.media_pool, "DeleteTimelines", [timeline]):
            return False
        unused = [clip for clip in media if str((_call(clip, "GetClipProperty") or {}).get("Usage")) == "0"]
        if unused:
            _call(self.media_pool, "DeleteClips", unused)
        return True

    def apply(self, plans, source_timeline=None):
        """Add every planned whip in one new timeline; the original is kept.

        ``source_timeline`` builds from another timeline than the open one.
        """
        plans = list(plans)
        curves, moves = self._curves(plans), self._moves(plans)

        viewed = self.timeline()
        original = source_timeline or viewed
        original_name = original.GetName()
        layout = self._layout(original)
        fps = self.timeline_fps(original)
        page = _call(self.resolve, "GetCurrentPage")
        timecode = _call(viewed, "GetCurrentTimecode")
        previous_folder = self.bridge.current_folder()
        known = {timeline.GetUniqueId() for timeline in self._timelines()}
        media_before = self._media_ids(previous_folder)
        folder = tempfile.mkdtemp(prefix="cinemotion-ramp-")
        created = None
        try:
            source, patched = os.path.join(folder, "source.drt"), os.path.join(folder, "whip.drt")
            self._export(original, source)
            patch_drt(source, patched, curves, fps, moves)
            created = self.media_pool.ImportTimelineFromFile(patched)
            if not created:
                raise SpeedRampError("Resolve could not import the new timeline")
            if created.GetUniqueId() in known:
                created = None
                raise SpeedRampError("Resolve did not create a new timeline")
            self._verify(moved_layout(layout, moves), created, curves, folder, moves)
            name = self._new_name(original_name)
            if not created.SetName(name):
                name = created.GetName()
        except Exception:
            if created:
                _call(self.project, "SetCurrentTimeline", viewed)
                _call(self.media_pool, "DeleteTimelines", [created])
                extra = self._extra_media(previous_folder, media_before)
                if extra:
                    _call(self.media_pool, "DeleteClips", extra)
            self._restore(viewed, page, timecode, previous_folder)
            raise
        finally:
            shutil.rmtree(folder, ignore_errors=True)

        self._restore(created, page, timecode, previous_folder)
        warnings = [warning for plan in plans for warning in plan.warnings]
        extra = self._extra_media(previous_folder, media_before)
        if extra:
            names = ", ".join(clip.GetName() for clip in extra)
            warnings.append(f"Resolve added {names} to the Media Pool. Keep it: the new timeline uses it")
        return WhipResult(created, name, original_name, plans, warnings, extra)

    def _restore(self, timeline, page, timecode, folder):
        _call(self.project, "SetCurrentTimeline", timeline)
        self.bridge.restore_folder(folder)
        # Importing a timeline can move Resolve to the Edit page.
        if page:
            _call(self.resolve, "OpenPage", page)
        # Right after a timeline switch Resolve can ignore the playhead position.
        for _attempt in range(PLAYHEAD_ATTEMPTS):
            if not timecode or _call(timeline, "GetCurrentTimecode") == timecode:
                break
            _call(timeline, "SetCurrentTimecode", timecode)
            time.sleep(PLAYHEAD_WAIT)

    @staticmethod
    def _media_ids(folder):
        return {_call(clip, "GetUniqueId") for clip in _call(folder, "GetClipList") or []}

    @staticmethod
    def _extra_media(folder, before):
        return [
            clip
            for clip in _call(folder, "GetClipList") or []
            if _call(clip, "GetUniqueId") not in before
            and str((_call(clip, "GetClipProperty") or {}).get("Type") or "") != "Timeline"
        ]
