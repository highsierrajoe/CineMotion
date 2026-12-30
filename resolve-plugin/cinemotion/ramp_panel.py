"""State and messages for the Speed Ramps tab, kept apart from the window code."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .resolve_bridge import _call, frames_to_timecode
from .ramp_in_place import BACKUP_BIN, InPlaceRamper
from .speed_ramp import Adjust, SpeedRampError, WhipSettings

RAMP_PLACEHOLDER = "Park the playhead near a cut, then click Use Nearest Cut."
RAMP_LIST_PLACEHOLDER = "No cuts listed. Apply Whips uses the cut nearest the playhead."
MAX_FRAMES = 99


def parse_frames(text):
    """Read a typed frame amount such as ``+2``, ``-3`` or ``2 f``."""
    match = re.search(r"([+\-−]?)\s*(\d+)", str(text or ""))
    if not match:
        return 0
    value = min(MAX_FRAMES, int(match.group(2)))
    return -value if match.group(1) in ("-", "−") else value


def format_frames(value):
    return f"{value:+d}" if value else "0"


def settings_from_values(values, whole_clip=False):
    out_position, out_ease, in_position, in_ease = values
    return WhipSettings(Adjust(out_position, out_ease), Adjust(in_position, in_ease), whole_clip)


def settings_text(settings):
    """Short list label, empty for the default ramp."""
    parts = []
    for side, adjust in (("first", settings.outgoing), ("second", settings.incoming)):
        if adjust != Adjust():
            parts.append(f"{side} {format_frames(adjust.position)} / {format_frames(adjust.ease)}")
    if settings.whole_clip:
        parts.insert(0, "whole clips")
    return f"  [{', '.join(parts)}]" if parts else ""


@dataclass
class ListedCut:
    key: tuple
    label: str
    clips: set
    settings: WhipSettings
    now: tuple = None  # Where the cut is in the whip timeline.


@dataclass
class LastRun:
    original_id: str
    created_id: str
    fingerprint: str
    cuts: list
    media: list


class RampPanel:
    def __init__(self, open_bridge):
        # A fresh bridge per action follows the user when they switch projects.
        self._open_bridge = open_bridge
        self._timeline_id = None
        self._cuts = []
        self._shown = None
        self._last = None
        self._runs = []
        self._confirmed = None
        self.in_place = True
        self.settings = WhipSettings()

    def _ramper(self):
        return InPlaceRamper(self._open_bridge())

    @staticmethod
    def _key(cut):
        return cut.track, cut.frame

    @staticmethod
    def _clips(plan):
        return {(clip.name, clip.start) for clip in (plan.out_clip, plan.in_clip)}

    def _label(self, ramper, timeline, cut):
        fps = ramper.timeline_fps(timeline)
        start_timecode = _call(timeline, "GetStartTimecode") or "01:00:00:00"
        timecode = frames_to_timecode(cut.frame - int(timeline.GetStartFrame()), fps, start_timecode)
        return f"{timecode}  {cut.outgoing.GetName()} → {cut.incoming.GetName()}"

    @staticmethod
    def _limits(plan):
        notes = []
        for side, curve, wanted in (
            ("First", plan.out_curve, plan.settings.outgoing),
            ("Second", plan.in_curve, plan.settings.incoming),
        ):
            for name, asked, used, allowed in (
                ("position", wanted.position, curve.used.position, curve.position_range),
                ("ease", wanted.ease, curve.used.ease, curve.ease_range),
            ):
                if asked != used:
                    low, high = map(format_frames, allowed)
                    notes.append(f"{side} clip {name} can only go from {low} to {high} here, so {format_frames(used)} is used.")
        return notes

    def _describe(self, ramper, timeline, plan):
        return "\n".join([self._label(ramper, timeline, plan.cut), *self._details(plan)])

    def _details(self, plan):
        out, into = plan.out_curve, plan.in_curve
        lines = [
            f"First clip: up to about {out.percent}%, {out.ease}-frame ease.  "
            f"Second clip: from about {into.percent}%, {into.ease}-frame ease.",
        ]
        if plan.settings.whole_clip:
            lines.append(
                f"Whole clips: {plan.out_clip.length} and {plan.in_clip.length} frames "
                f"become {out.length} and {into.length}. Keyframe changes these lengths."
            )
        return lines + self._limits(plan) + [f"Warning: {warning}" for warning in plan.warnings]

    def _nearest(self):
        ramper = self._ramper()
        timeline = ramper.timeline()
        self._drop_other_timeline(timeline)
        cut = ramper.nearest_cut(timeline)
        try:
            if self.in_place:
                ramper.check_cut(cut, timeline)
            return ramper, timeline, ramper.plan(cut, timeline, self.settings)
        except SpeedRampError as error:
            raise SpeedRampError(f"{self._label(ramper, timeline, cut)}\n{error}") from error

    def _drop_other_timeline(self, timeline):
        """The list belongs to one timeline, so start over when it changes."""
        current = timeline.GetUniqueId()
        if current != self._timeline_id:
            self._timeline_id, self._cuts, self._shown = current, [], None

    def _preview_redo(self):
        """Describe the nearest whip of the last run with the current settings."""
        ramper = self._ramper()
        timeline = ramper.timeline()
        if not self._last or timeline.GetUniqueId() != self._last.created_id:
            return None
        original = ramper.timeline_by_id(self._last.original_id)
        if not original:
            return None
        nearest = self._key(ramper.nearest_cut(timeline))
        for saved in self._last.cuts:
            if saved.now == nearest:
                again = ListedCut(saved.key, saved.label, saved.clips, self.settings)
                plan = self._replan(ramper, original, [again])[0]
                return f"{self._describe(ramper, original, plan)}\nClick Redo Whip to use these settings."
        return None

    def _nearest_placed(self, ramper, timeline):
        """The whip on this timeline nearest the playhead: (run, whip) or None.

        Whips the user has undone are skipped, and the newest wins at the same cut.
        """
        placed = [
            (run, whip)
            for run in reversed(self._runs) if run.timeline_id == timeline.GetUniqueId()
            for whip in run.whips if ramper.present(timeline, whip)
        ]
        if not placed:
            return None
        playhead = ramper.bridge.playhead_frame(timeline)
        return min(placed, key=lambda pair: abs(pair[1].cut - playhead))

    def _placed_label(self, timeline, run, whip):
        start_timecode = _call(timeline, "GetStartTimecode") or "01:00:00:00"
        timecode = frames_to_timecode(whip.cut - int(timeline.GetStartFrame()), run.fps, start_timecode)
        return f"{timecode}  {whip.clips[0][0]} → {whip.clips[1][0]}"

    def _preview_placed(self):
        """Describe the whip under the playhead with the current settings."""
        ramper = self._ramper()
        timeline = ramper.timeline()
        nearest = self._nearest_placed(ramper, timeline)
        if not nearest:
            return None
        run, whip = nearest
        playhead = ramper.bridge.playhead_frame(timeline)
        if not whip.start <= playhead <= whip.start + whip.length:
            return None
        plan = ramper.replan(run, whip, self.settings)
        text = "\n".join([self._placed_label(timeline, run, whip), *self._details(plan)])
        return f"{text}\nClick Redo Whip to use these settings."

    def check(self):
        preview = self._preview_placed() or self._preview_redo()
        if preview:
            return preview
        ramper, timeline, plan = self._nearest()
        self._shown = self._key(plan.cut)
        return self._describe(ramper, timeline, plan)

    def add(self):
        ramper, timeline, plan = self._nearest()
        key, clips = self._key(plan.cut), self._clips(plan)
        self._shown = key
        text = self._describe(ramper, timeline, plan)
        for saved in self._cuts:
            if saved.key == key:
                saved.clips, saved.settings = clips, self.settings
                return f"{text}\nUpdated in the list."
        shared = sorted(name for saved in self._cuts for name, _ in saved.clips & clips)
        if shared:
            raise SpeedRampError(f"{shared[0]} is already in another whip on the list. Leave a clip between them")
        self._cuts.append(ListedCut(key, self._label(ramper, timeline, plan.cut), clips, self.settings))
        self._cuts.sort(key=lambda saved: saved.key[1])
        return f"{text}\nAdded to the list."

    def clear(self):
        self._cuts = []

    def list_text(self):
        if not self._cuts:
            return RAMP_LIST_PLACEHOLDER
        return "\n".join(
            f"{number}. {saved.label}{settings_text(saved.settings)}" for number, saved in enumerate(self._cuts, 1)
        )

    def _replan(self, ramper, timeline, cuts):
        found = {self._key(cut): cut for cut in ramper.cuts(timeline)}
        plans = []
        for saved in cuts:
            plan = ramper.plan(found[saved.key], timeline, saved.settings) if saved.key in found else None
            if plan is None or self._clips(plan) != saved.clips:
                raise SpeedRampError(f"This cut has changed: {saved.label}. Clear the list and add it again")
            plans.append(plan)
        return plans

    def _remember(self, ramper, original, result, cuts):
        created_id = result.timeline.GetUniqueId()
        fingerprint = ramper.fingerprint(result.timeline)
        for saved, plan in zip(cuts, result.plans):
            saved.now = (plan.cut.track, plan.result[1][1])
        self._last = LastRun(original.GetUniqueId(), created_id, fingerprint, cuts, result.media)
        self._timeline_id, self._cuts, self._shown = created_id, [], None

    def apply(self):
        """Apply the list, or the nearest cut when it is empty.

        Returns (done, message). An unseen short-clip warning is shown first,
        so nothing soft is applied before the user has had the choice.
        """
        ramper = self._ramper()
        timeline = ramper.timeline()
        had_list = bool(self._cuts)
        self._drop_other_timeline(timeline)
        if had_list and not self._cuts:
            raise SpeedRampError("The timeline changed, so the list was cleared. Add the cuts again")
        if self._cuts:
            cuts = self._cuts
            plans = self._replan(ramper, timeline, cuts)
        else:
            ramper, timeline, plan = self._nearest()
            key = self._key(plan.cut)
            if plan.warnings and key != self._shown:
                self._shown = key
                text = self._describe(ramper, timeline, plan)
                return False, f"{text}\nClick Apply Whips again to use the softer ramp."
            plans = [plan]
            cuts = [ListedCut(key, self._label(ramper, timeline, plan.cut), self._clips(plan), self.settings)]
        if self.in_place:
            return True, self._apply_in_place(ramper, plans)
        result = ramper.apply(plans)
        self._remember(ramper, timeline, result, cuts)
        count = "1 whip" if len(plans) == 1 else f"{len(plans)} whips"
        lines = [f"Added {count} in a new timeline: {result.name}", f"Your original is unchanged: {result.original_name}"]
        return True, "\n".join(lines + [f"Note: {warning}" for warning in result.warnings])

    def _apply_in_place(self, ramper, plans):
        run = ramper.apply_in_place(plans)
        self._runs.append(run)
        self._cuts, self._shown = [], None
        count = "1 whip" if len(plans) == 1 else f"{len(plans)} whips"
        lines = [
            f"Added {count} to {run.name}.",
            "To adjust handles: Edit page, select the whip, then Clip > Decompose in Place.",
            f"Backup: {run.backup}, in the {BACKUP_BIN} bin.",
        ]
        if any(plan.settings.whole_clip for plan in plans):
            lines.append("Later clips did not move, so there is a gap after the whip.")
            # The clips shrank, so the playhead may now be in that gap.
            timeline = ramper.timeline()
            playhead = ramper.bridge.playhead_frame(timeline)
            whip = min(run.whips, key=lambda whip: abs(whip.cut - playhead))
            start_timecode = _call(timeline, "GetStartTimecode") or "01:00:00:00"
            offset = whip.cut - int(timeline.GetStartFrame())
            _call(timeline, "SetCurrentTimecode", frames_to_timecode(offset, run.fps, start_timecode))
        if run.unlinked:
            lines.append("The clips' audio stayed in place but is no longer linked to them.")
        return "\n".join(lines)

    def _confirm(self, ramper, timeline, whip):
        """Ask for a second click before replacing something the user changed."""
        key = (whip.start, len(whip.placed))
        if ramper.changed(timeline, whip) and self._confirmed != key:
            self._confirmed = key
            return False
        self._confirmed = None
        return True

    def close(self):
        """Drop the saved timelines used by Redo."""
        for run in self._runs:
            InPlaceRamper.forget(run)
        self._runs = []

    def redo(self):
        """Rebuild the nearest whip with the current settings."""
        ramper = self._ramper()
        timeline = ramper.timeline()
        nearest = self._nearest_placed(ramper, timeline)
        if nearest:
            run, whip = nearest
            label = self._placed_label(timeline, run, whip)
            if not self._confirm(ramper, timeline, whip):
                return f"{label}\nYou changed this whip. Click Redo Whip again to replace it, including your changes."
            plan = ramper.redo_in_place(run, whip, self.settings)
            label = self._placed_label(timeline, run, whip)
            return "\n".join([f"Redid {label}", *self._details(plan)])
        return self._redo_timeline(ramper)

    def _redo_timeline(self, ramper):
        """Rebuild the last whip timeline with new settings for its nearest whip."""
        last = self._last
        previous = ramper.timeline_by_id(last.created_id) if last else None
        original = ramper.timeline_by_id(last.original_id) if last else None
        if not previous or not original:
            raise SpeedRampError("There is no whip to redo yet. Click Apply Whips first")
        if ramper.timeline().GetUniqueId() != last.created_id:
            raise SpeedRampError(f"Open {previous.GetName()} first, then click Redo Whip")
        view = ramper.view()
        playhead = ramper.bridge.playhead_frame(previous)
        chosen = min(last.cuts, key=lambda saved: abs(saved.now[1] - playhead))
        cuts = [
            ListedCut(saved.key, saved.label, saved.clips, self.settings if saved is chosen else saved.settings)
            for saved in last.cuts
        ]
        edited = not last.fingerprint or ramper.fingerprint(previous) != last.fingerprint
        result = ramper.apply(self._replan(ramper, original, cuts), original)
        previous_name = previous.GetName()
        self._remember(ramper, original, result, cuts)
        lines = [f"Redid {chosen.label}"]
        name = result.name
        if edited:
            lines.append(f"Kept {previous_name} because you changed it after the whip was added.")
        elif ramper.remove(previous, last.media):
            if _call(result.timeline, "SetName", previous_name):
                name = previous_name
        ramper.show(result.timeline, view)
        lines.insert(1, f"Now in: {name}")
        return "\n".join(lines + [f"Note: {warning}" for warning in result.warnings])
