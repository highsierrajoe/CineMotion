"""Put eased whips on the timeline the user is editing.

A script cannot set speed keyframes on an existing clip, but it can place a
compound clip. So each whip is built on a temporary timeline (see
``speed_ramp``), wrapped in a compound clip, and placed where its two clips
were. **Clip > Decompose in Place** then turns it back into two normal clips
with the ease intact; scripts cannot run that command.

Everything is built and compared before the user's timeline is touched, and a
failed placement puts the original clips back.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass, field

from .resolve_bridge import _call
from .speed_ramp import FRAME_OPTIONS, SpeedRampError, SpeedRamper, moved_layout, patch_drt

WHIP_BIN = "CineMotion Whips"
BACKUP_BIN = "Whip Backups"
BACKUP_SUFFIX = " (before whips)"
LOOK_SAMPLES = 8
RESTORED_ATTRIBUTES = {"allVideoAttributes": True, "allClipAttributes": True}


def _span(clips):
    """First frame and end of neighboring (name, start, length) clips."""
    return clips[0][1], clips[-1][1] + clips[-1][2]


@dataclass
class PlacedWhip:
    """One whip on the user's timeline. Clips are (name, start, length)."""

    track: int
    originals: tuple
    clips: tuple  # As they are in the version placed last.
    name: str
    infos: tuple
    settings: object
    placed: dict = field(default_factory=dict)  # compound id -> (look, clips), for each version placed

    @property
    def start(self):
        return self.clips[0][1]

    @property
    def length(self):
        first, last = _span(self.clips)
        return last - first

    @property
    def cut(self):
        return self.clips[1][1]


@dataclass
class InPlaceRun:
    timeline_id: str
    name: str
    source: str
    fps: float
    whips: list
    backup: str
    layout: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    unlinked: bool = False


class InPlaceRamper(SpeedRamper):
    # --- Checks -----------------------------------------------------------

    def check_cut(self, cut, timeline):
        """Refuse clips this method could damage."""
        if timeline.GetName().endswith(BACKUP_SUFFIX):
            raise SpeedRampError(
                f"This is a backup copy. Open {timeline.GetName()[:-len(BACKUP_SUFFIX)]} first, or rename this timeline"
            )
        for item in (cut.outgoing, cut.incoming):
            kind = str((_call(item.GetMediaPoolItem(), "GetClipProperty") or {}).get("Type") or "")
            if kind == "Compound":
                raise SpeedRampError(
                    f"{item.GetName()} is a whip or compound clip. Each clip can be in only one whip"
                )
        if _call(timeline, "GetIsTrackLocked", "video", cut.track):
            raise SpeedRampError(f"Video track {cut.track} is locked. Unlock it first")
        if self.touches_transition(cut, timeline):
            raise SpeedRampError(
                "One of these clips has a transition, which would be lost. "
                "Turn off Keep on this timeline to add the whip in a new timeline instead"
            )

    # --- Finding things ---------------------------------------------------

    @staticmethod
    def _item_at(timeline, track, name, start, length):
        for item in timeline.GetItemListInTrack("video", track) or []:
            if (item.GetName(), int(item.GetStart()), int(item.GetDuration())) == (name, start, length):
                return item
        return None

    def _clips_of(self, timeline, track, clips):
        found = [self._item_at(timeline, track, *clip) for clip in clips]
        return found if all(found) else None

    def _placed_version(self, timeline, whip):
        """The whip's (items, clips) as they are now, or None.

        It is one compound clip, or two clips once decomposed.
        """
        for item in timeline.GetItemListInTrack("video", whip.track) or []:
            media = _call(item, "GetMediaPoolItem")
            placed = whip.placed.get(_call(media, "GetUniqueId")) if media else None
            if placed and (int(item.GetStart()), int(item.GetEnd())) == _span(placed[1]):
                return [item], placed[1]
        for _, clips in reversed(list(whip.placed.values())):
            items = self._clips_of(timeline, whip.track, clips)
            # Without their ramps these are the original clips, after Command-Z.
            if items and any(self._has_ramp(item) for item in items):
                return items, clips
        return None

    @staticmethod
    def _has_ramp(item):
        return abs(float((_call(item, "GetSpeed") or {}).get("Percentage", 100.0)) - 100.0) > 0.01

    def _bin(self, name):
        root = self.media_pool.GetRootFolder()
        for folder in _call(root, "GetSubFolderList") or []:
            if folder.GetName() == name:
                return folder
        folder = self.media_pool.AddSubFolder(root, name)
        if not folder:
            raise SpeedRampError(f"Could not create the {name} bin")
        return folder

    def look(self, timeline, clips):
        """Hash of rendered frames across the clips, to notice user changes."""
        first, last = _span(clips)
        zero, length, cut = int(timeline.GetStartFrame()), last - first, clips[1][1]
        frames = {first + round(step * (length - 1) / (LOOK_SAMPLES - 1)) for step in range(LOOK_SAMPLES)}
        frames |= {cut + step for step in (-3, -2, 1, 2)}
        digest = hashlib.sha256()
        for frame in sorted(frames):
            image = timeline.ExportFrame(frame - zero, dict(FRAME_OPTIONS))
            if not image.get("success"):
                raise SpeedRampError("Resolve could not render the whip for checking")
            digest.update(image["data"].encode("ascii"))
        return digest.hexdigest()

    # --- Building ---------------------------------------------------------

    def _make_current(self, timeline):
        if not self.project.SetCurrentTimeline(timeline):
            raise SpeedRampError(f"Resolve could not open {timeline.GetName()}")

    @staticmethod
    def _unlink(timeline, items):
        linked = [other for item in items for other in _call(item, "GetLinkedItems") or []]
        if linked:
            timeline.SetClipsLinked(list(items) + linked, False)
        return linked

    def _import_temporary(self, path, layout):
        folder = self._bin(WHIP_BIN)
        self.media_pool.SetCurrentFolder(folder)
        before = self._media_ids(folder)
        known = {timeline.GetUniqueId() for timeline in self._timelines()}
        timeline = self.media_pool.ImportTimelineFromFile(path)
        if not timeline or timeline.GetUniqueId() in known:
            raise SpeedRampError("Resolve could not build the whip")
        extra = self._extra_media(folder, before)
        if self._layout(timeline) != layout:
            self.remove(timeline, extra)
            raise SpeedRampError("The temporary timeline did not match yours")
        return timeline, extra

    def build(self, source, layout, plans, names, fps):
        """Make one compound clip per plan; returns [(media item, look, clips)]."""
        curves, moves = self._curves(plans), self._moves(plans)
        layout = moved_layout(layout, moves)
        folder = tempfile.mkdtemp(prefix="cinemotion-ramp-")
        temporary, extra, built = None, [], []
        try:
            path = os.path.join(folder, "whip.drt")
            patch_drt(source, path, curves, fps, moves)
            temporary, extra = self._import_temporary(path, layout)
            self._verify(layout, temporary, curves, folder, moves)
            self._make_current(temporary)
            for (track, name), plan in zip(names, plans):
                look = self.look(temporary, plan.result)
                items = self._clips_of(temporary, track, plan.result)
                if not items:
                    raise SpeedRampError("The temporary timeline is missing a clip")
                self._unlink(temporary, items)
                compound = temporary.CreateCompoundClip(items, {"name": name})
                media = _call(compound, "GetMediaPoolItem")
                if not media:
                    raise SpeedRampError("Resolve could not combine the whip clips")
                built.append((media, look, plan.result))
            return built
        except Exception:
            if temporary:
                self.remove(temporary, extra + [version[0] for version in built])
                temporary = None
            raise
        finally:
            if temporary:
                self.remove(temporary, extra)
            shutil.rmtree(folder, ignore_errors=True)

    # --- Changing the user's timeline -------------------------------------

    def _others(self, timeline, spans):
        """Layout of everything outside the given (track, first, end) spans."""
        return [
            entry for entry in self._layout(timeline)
            if not (entry[0] == "video" and any(
                entry[1] == track and first <= entry[4] < end for track, first, end in spans
            ))
        ]

    def _place(self, timeline, whip, media, clips):
        first, end = _span(clips)
        placed = self.media_pool.AppendToTimeline([{
            "mediaPoolItem": media,
            "startFrame": 0,
            "endFrame": end - first,
            "trackIndex": whip.track,
            "recordFrame": first,
            "mediaType": 1,
        }])
        if not placed or not placed[0]:
            raise SpeedRampError("Resolve could not place the whip")
        if (int(placed[0].GetStart()), int(placed[0].GetEnd())) != (first, end):
            raise SpeedRampError("The whip was placed on the wrong frame")

    def _swap_in(self, timeline, whip, items, version):
        media, look, clips = version
        self._unlink(timeline, items)
        if not timeline.DeleteClips(list(items), False):
            raise SpeedRampError("Resolve could not take out the original clips")
        self._place(timeline, whip, media, clips)
        if self.look(timeline, clips) != look:
            raise SpeedRampError("The placed whip did not match")
        whip.placed[media.GetUniqueId()] = (look, clips)
        whip.clips = clips

    def _clear_span(self, timeline, track, span):
        items = [
            item for item in timeline.GetItemListInTrack("video", track) or []
            if span[0] <= int(item.GetStart()) < span[1] and item.GetType() != "transition"
        ]
        if items:
            self._unlink(timeline, items)
            timeline.DeleteClips(items, False)

    def restore_originals(self, timeline, run, whips):
        """Put the untouched clips back from the saved timeline."""
        temporary, extra = self._import_temporary(run.source, run.layout)
        try:
            for whip in whips:
                self._make_current(temporary)
                originals = self._clips_of(temporary, whip.track, whip.originals)
                look = self.look(temporary, whip.originals)
                self._make_current(timeline)
                self._clear_span(timeline, whip.track, _span(whip.originals))
                for original, (name, start, length) in zip(originals, whip.originals):
                    first = int(original.GetSourceStartFrame())
                    placed = self.media_pool.AppendToTimeline([{
                        "mediaPoolItem": original.GetMediaPoolItem(),
                        "startFrame": first,
                        "endFrame": first + length,
                        "trackIndex": whip.track,
                        "recordFrame": start,
                        "mediaType": 1,
                    }])
                    if not placed or not placed[0]:
                        raise SpeedRampError(f"Resolve could not put {name} back")
                    original.CopyAttributes([placed[0]], dict(RESTORED_ATTRIBUTES))
                    if placed[0].GetName() != name:
                        _call(placed[0], "SetName", name)
                    self._relink(timeline, placed[0], original)
                restored = self._clips_of(timeline, whip.track, whip.originals)
                if not restored or self.look(timeline, whip.originals) != look:
                    raise SpeedRampError("The restored clips do not look the same as before")
        finally:
            self._make_current(timeline)
            self.remove(temporary, extra)

    @staticmethod
    def _relink(timeline, item, original):
        wanted = {
            (other.GetName(), int(other.GetStart()), int(other.GetDuration()))
            for other in _call(original, "GetLinkedItems") or []
        }
        if not wanted:
            return
        found = [
            other
            for track in range(1, int(timeline.GetTrackCount("audio") or 0) + 1)
            for other in timeline.GetItemListInTrack("audio", track) or []
            if (other.GetName(), int(other.GetStart()), int(other.GetDuration())) in wanted
        ]
        if found:
            timeline.SetClipsLinked([item] + found, True)

    def _backup(self, timeline):
        """Copy the timeline once, before its first whip."""
        name = timeline.GetName() + BACKUP_SUFFIX
        if any(other.GetName() == name for other in self._timelines()):
            return name
        folder = self._bin(BACKUP_BIN)
        copy = timeline.DuplicateTimeline(name)
        if not copy:
            raise SpeedRampError("Could not make a backup, so nothing was changed")
        item = _call(copy, "GetMediaPoolItem")
        if item:
            _call(self.media_pool, "MoveClips", [item], folder)
        return name

    def apply_in_place(self, plans):
        """Replace each planned pair with its whip on the open timeline."""
        timeline = self.timeline()
        for plan in plans:
            self.check_cut(plan.cut, timeline)
        view = self.view()
        fps = self.timeline_fps(timeline)
        layout = self._layout(timeline)
        whips = []
        for plan in plans:
            originals = tuple((clip.name, clip.start, clip.length) for clip in (plan.out_clip, plan.in_clip))
            whips.append(PlacedWhip(
                plan.cut.track,
                originals,
                originals,
                f"Whip {plan.out_clip.name}",
                (plan.out_clip, plan.in_clip),
                plan.settings,
            ))
        session = tempfile.mkdtemp(prefix="cinemotion-whip-")
        source = os.path.join(session, "source.drt")
        run = InPlaceRun(timeline.GetUniqueId(), timeline.GetName(), source, fps, whips, "")
        run.layout = layout
        run.unlinked = any(
            _call(item, "GetLinkedItems") for plan in plans for item in (plan.cut.outgoing, plan.cut.incoming)
        )
        try:
            self._export(timeline, source)
            built = self.build(source, layout, plans, [(whip.track, whip.name) for whip in whips], fps)
            try:
                run.backup = self._backup(timeline)
                self._make_current(timeline)
                self._replace_originals(timeline, run, built)
            except Exception:
                self._drop_unused([version[0] for version in built])
                raise
        except Exception:
            shutil.rmtree(session, ignore_errors=True)
            raise
        finally:
            self.show(timeline, view)
        run.warnings = [warning for plan in plans for warning in plan.warnings]
        return run

    def _replace_originals(self, timeline, run, built):
        """Swap whips in; on any failure put every original back."""
        spans = [(whip.track, *_span(whip.originals)) for whip in run.whips]
        others = self._others(timeline, spans)
        touched = []
        try:
            for whip, version in zip(run.whips, built):
                items = self._clips_of(timeline, whip.track, whip.originals)
                if not items:
                    raise SpeedRampError("The clips moved while the whip was being built")
                touched.append(whip)
                self._swap_in(timeline, whip, items, version)
            if self._others(timeline, spans) != others:
                raise SpeedRampError("Another clip moved while placing the whip")
        except Exception as error:
            if touched:
                try:
                    self.restore_originals(timeline, run, touched)
                except Exception as failure:
                    raise SpeedRampError(
                        f"{error}. Your clips could not be put back automatically ({failure}). "
                        f"Use the backup timeline: {run.backup}"
                    ) from error
                raise SpeedRampError(f"{error}. Your original clips were put back") from error
            raise

    def _drop_unused(self, media):
        unused = [clip for clip in media if str((_call(clip, "GetClipProperty") or {}).get("Usage")) == "0"]
        if unused:
            _call(self.media_pool, "DeleteClips", unused)

    # --- Redo ----------------------------------------------------

    def present(self, timeline, whip):
        """False once the user has undone, moved or removed the whip."""
        return self._placed_version(timeline, whip) is not None

    def changed(self, timeline, whip):
        """True when the user has altered a whip since it was placed."""
        _, clips = self._placed_version(timeline, whip)
        return self.look(timeline, clips) not in [look for look, _ in whip.placed.values()]

    def _open_run(self, run):
        timeline = self.timeline()
        if timeline.GetUniqueId() != run.timeline_id:
            raise SpeedRampError(f"Open {run.name} first")
        return timeline

    def replan(self, run, whip, settings):
        """Work out new ramps for a placed whip from its original clips."""
        return self.plan_clips(None, *whip.infos, run.fps, settings)

    def redo_in_place(self, run, whip, settings):
        """Rebuild one whip with new settings."""
        timeline = self._open_run(run)
        plan = self.replan(run, whip, settings)
        items, clips = self._placed_version(timeline, whip)
        first, end = _span(plan.result)
        for item in timeline.GetItemListInTrack("video", whip.track) or []:
            if item.GetStart() < end and item.GetEnd() > first and int(item.GetStart()) not in range(*_span(clips)):
                raise SpeedRampError(
                    f"The new whip is {end - first} frames long and would run into {item.GetName()}. Move that clip first"
                )
        view = self.view()
        try:
            version = self.build(run.source, run.layout, [plan], [(whip.track, whip.name)], run.fps)[0]
            self._make_current(timeline)
            try:
                self._replace_whip(timeline, whip, version)
            except Exception:
                # Only the new one: Command-Z may still need the version it replaced.
                self._drop_unused([version[0]])
                raise
            whip.settings = settings
        finally:
            self.show(timeline, view)
        return plan

    def _replace_whip(self, timeline, whip, version):
        """Swap a new version in; on failure put the previous one back."""
        items, clips = self._placed_version(timeline, whip)
        span = (whip.track, clips[0][1], max(_span(clips)[1], _span(version[2])[1]))
        others = self._others(timeline, [span])
        try:
            self._swap_in(timeline, whip, items, version)
            if self._others(timeline, [span]) != others:
                raise SpeedRampError("Another clip moved while placing the whip")
        except Exception as error:
            whip.placed.pop(version[0].GetUniqueId(), None)
            self._clear_span(timeline, whip.track, span[1:])
            whip.clips = clips
            previous = [
                media for media in _call(self._bin(WHIP_BIN), "GetClipList") or []
                if whip.placed.get(_call(media, "GetUniqueId"), (None, None))[1] == clips
            ]
            if not previous:
                raise SpeedRampError(f"{error}. Use Command-Z to get the whip back") from error
            self._place(timeline, whip, previous[-1], clips)
            raise SpeedRampError(f"{error}. The previous whip was put back") from error

    @staticmethod
    def forget(run):
        shutil.rmtree(os.path.dirname(run.source), ignore_errors=True)
