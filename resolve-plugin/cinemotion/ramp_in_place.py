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
from .speed_ramp import FRAME_OPTIONS, SpeedRampError, SpeedRamper, patch_drt

WHIP_BIN = "CineMotion Whips"
BACKUP_BIN = "Whip Backups"
BACKUP_SUFFIX = " (before whips)"
LOOK_SAMPLES = 8
RESTORED_ATTRIBUTES = {"allVideoAttributes": True, "allClipAttributes": True}


@dataclass
class PlacedWhip:
    """One whip on the user's timeline, with frames counted from its start."""

    track: int
    start: int
    clips: tuple
    name: str
    infos: tuple
    settings: object
    compound_id: str = ""
    look: str = ""

    @property
    def length(self):
        return sum(length for _, _, length in self.clips)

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
        clips = (cut.outgoing, cut.incoming)
        for item in clips:
            kind = str((_call(item.GetMediaPoolItem(), "GetClipProperty") or {}).get("Type") or "")
            if kind == "Compound":
                raise SpeedRampError(
                    f"{item.GetName()} is a whip or compound clip. Each clip can be in only one whip"
                )
        if _call(timeline, "GetIsTrackLocked", "video", cut.track):
            raise SpeedRampError(f"Video track {cut.track} is locked. Unlock it first")
        first, last = clips[0].GetStart(), clips[1].GetEnd()
        for item in timeline.GetItemListInTrack("video", cut.track) or []:
            if item.GetType() == "transition" and item.GetStart() <= last and item.GetEnd() >= first:
                raise SpeedRampError(
                    "One of these clips has a transition, which would be lost. "
                    "Turn off Keep on This Timeline to add the whip in a new timeline instead"
                )

    # --- Finding things ---------------------------------------------------

    @staticmethod
    def _item_at(timeline, track, name, start, length):
        for item in timeline.GetItemListInTrack("video", track) or []:
            if (item.GetName(), int(item.GetStart()), int(item.GetDuration())) == (name, start, length):
                return item
        return None

    def _clips_of(self, timeline, whip):
        found = [self._item_at(timeline, whip.track, *clip) for clip in whip.clips]
        return found if all(found) else None

    def _placed_items(self, timeline, whip):
        """The whip as one compound clip, or as two clips once decomposed."""
        for item in timeline.GetItemListInTrack("video", whip.track) or []:
            media = _call(item, "GetMediaPoolItem")
            if media and _call(media, "GetUniqueId") == whip.compound_id:
                if (int(item.GetStart()), int(item.GetDuration())) == (whip.start, whip.length):
                    return [item]
        return self._clips_of(timeline, whip)

    def _bin(self, name):
        root = self.media_pool.GetRootFolder()
        for folder in _call(root, "GetSubFolderList") or []:
            if folder.GetName() == name:
                return folder
        folder = self.media_pool.AddSubFolder(root, name)
        if not folder:
            raise SpeedRampError(f"Could not create the {name} bin")
        return folder

    def look(self, timeline, whip):
        """Hash of rendered frames across the whip, to notice user changes."""
        offset = whip.start - int(timeline.GetStartFrame())
        frames = {offset + round(step * (whip.length - 1) / (LOOK_SAMPLES - 1)) for step in range(LOOK_SAMPLES)}
        frames |= {offset + whip.cut - whip.start + step for step in (-3, -2, 1, 2)}
        digest = hashlib.sha256()
        for frame in sorted(frames):
            image = timeline.ExportFrame(frame, dict(FRAME_OPTIONS))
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

    def build(self, source, layout, curves, whips, fps):
        """Make one compound clip per whip; returns [(media item, look)]."""
        folder = tempfile.mkdtemp(prefix="cinemotion-ramp-")
        temporary, extra, built = None, [], []
        try:
            path = os.path.join(folder, "whip.drt")
            patch_drt(source, path, curves, fps)
            temporary, extra = self._import_temporary(path, layout)
            self._verify(layout, temporary, curves, folder)
            self._make_current(temporary)
            for whip in whips:
                look = self.look(temporary, whip)
                clips = self._clips_of(temporary, whip)
                if not clips:
                    raise SpeedRampError("The temporary timeline is missing a clip")
                self._unlink(temporary, clips)
                compound = temporary.CreateCompoundClip(clips, {"name": whip.name})
                media = _call(compound, "GetMediaPoolItem")
                if not media:
                    raise SpeedRampError("Resolve could not combine the whip clips")
                built.append((media, look))
            return built
        except Exception:
            if temporary:
                self.remove(temporary, extra + [media for media, _ in built])
                temporary = None
            raise
        finally:
            if temporary:
                self.remove(temporary, extra)
            shutil.rmtree(folder, ignore_errors=True)

    # --- Changing the user's timeline -------------------------------------

    def _others(self, timeline, whips):
        """Layout of everything except the given whips."""
        spans = {(whip.track, whip.start, whip.start + whip.length) for whip in whips}
        return [
            entry for entry in self._layout(timeline)
            if not (entry[0] == "video" and any(
                entry[1] == track and first <= entry[4] < last for track, first, last in spans
            ))
        ]

    def _swap_in(self, timeline, whip, items, media, look):
        self._unlink(timeline, items)
        if not timeline.DeleteClips(list(items), False):
            raise SpeedRampError("Resolve could not take out the original clips")
        placed = self.media_pool.AppendToTimeline([{
            "mediaPoolItem": media,
            "startFrame": 0,
            "endFrame": whip.length,
            "trackIndex": whip.track,
            "recordFrame": whip.start,
            "mediaType": 1,
        }])
        if not placed or not placed[0]:
            raise SpeedRampError("Resolve could not place the whip")
        whip.compound_id = media.GetUniqueId()
        if not self._placed_items(timeline, whip) or self.look(timeline, whip) != look:
            raise SpeedRampError("The placed whip did not match")
        whip.look = look

    def _clear_span(self, timeline, whip):
        items = [
            item for item in timeline.GetItemListInTrack("video", whip.track) or []
            if whip.start <= int(item.GetStart()) < whip.start + whip.length and item.GetType() != "transition"
        ]
        if items:
            self._unlink(timeline, items)
            timeline.DeleteClips(items, False)

    def restore_originals(self, timeline, run, whips):
        """Put the untouched clips back from the saved timeline."""
        layout = run.layout
        temporary, extra = self._import_temporary(run.source, layout)
        try:
            for whip in whips:
                self._make_current(temporary)
                originals = self._clips_of(temporary, whip)
                look = self.look(temporary, whip)
                self._make_current(timeline)
                self._clear_span(timeline, whip)
                for original, (name, start, length) in zip(originals, whip.clips):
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
                if not self._clips_of(timeline, whip) or self.look(timeline, whip) != look:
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
        curves = self._curves(plans)
        timeline = self.timeline()
        for plan in plans:
            self.check_cut(plan.cut, timeline)
        view = self.view()
        fps = self.timeline_fps(timeline)
        layout = self._layout(timeline)
        whips = [
            PlacedWhip(
                plan.cut.track,
                plan.out_clip.start,
                tuple((clip.name, clip.start, clip.length) for clip in (plan.out_clip, plan.in_clip)),
                f"Whip {plan.out_clip.name}",
                (plan.out_clip, plan.in_clip),
                plan.settings,
            )
            for plan in plans
        ]
        session = tempfile.mkdtemp(prefix="cinemotion-whip-")
        source = os.path.join(session, "source.drt")
        run = InPlaceRun(timeline.GetUniqueId(), timeline.GetName(), source, fps, whips, "")
        run.layout = layout
        run.unlinked = any(
            _call(item, "GetLinkedItems") for plan in plans for item in (plan.cut.outgoing, plan.cut.incoming)
        )
        try:
            self._export(timeline, source)
            built = self.build(source, layout, curves, whips, fps)
            try:
                run.backup = self._backup(timeline)
                self._make_current(timeline)
                self._replace(timeline, run, list(zip(whips, built)))
            except Exception:
                self._drop_unused([media for media, _ in built])
                raise
        except Exception:
            shutil.rmtree(session, ignore_errors=True)
            raise
        finally:
            self.show(timeline, view)
        run.warnings = [warning for plan in plans for warning in plan.warnings]
        return run

    def _replace(self, timeline, run, work):
        """Swap whips in; on any failure put every original back."""
        others = self._others(timeline, run.whips)
        touched = []
        try:
            for whip, (media, look) in work:
                items = self._placed_items(timeline, whip)
                if not items:
                    raise SpeedRampError("The clips moved while the whip was being built")
                touched.append(whip)
                self._swap_in(timeline, whip, items, media, look)
            if self._others(timeline, run.whips) != others:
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

    # --- Redo and undo ----------------------------------------------------

    def present(self, timeline, whip):
        return bool(self._placed_items(timeline, whip))

    def changed(self, timeline, whip):
        """True when the user has altered a whip since it was placed."""
        if not self._placed_items(timeline, whip):
            raise SpeedRampError("This whip has been moved, trimmed or removed, so it can't be changed from here")
        return self.look(timeline, whip) != whip.look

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
        view = self.view()
        old = self._media_of(whip)
        try:
            built = self.build(run.source, run.layout, self._curves([plan]), [whip], run.fps)
            self._make_current(timeline)
            try:
                self._replace(timeline, run, [(whip, built[0])])
            except Exception:
                # The originals are back, so this whip is no longer there.
                run.whips.remove(whip)
                raise
            finally:
                self._drop_unused(old + [built[0][0]])
            whip.settings = settings
        finally:
            self.show(timeline, view)
        return plan

    def undo_in_place(self, run, whip):
        """Put back the original clips of one whip."""
        timeline = self._open_run(run)
        self.changed(timeline, whip)
        view = self.view()
        old = self._media_of(whip)
        try:
            self.restore_originals(timeline, run, [whip])
        except SpeedRampError as error:
            raise SpeedRampError(f"{error}. Your backup is {run.backup}") from error
        finally:
            self._drop_unused(old)
            self.show(timeline, view)
        run.whips.remove(whip)

    def _media_of(self, whip):
        return [
            clip for clip in _call(self._bin(WHIP_BIN), "GetClipList") or []
            if _call(clip, "GetUniqueId") == whip.compound_id
        ]

    @staticmethod
    def forget(run):
        shutil.rmtree(os.path.dirname(run.source), ignore_errors=True)
