"""State and messages for the Speed Ramps tab, kept apart from the window code."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .resolve_bridge import _call, frames_to_timecode
from .speed_ramp import Adjust, SpeedRampError, SpeedRamper, WhipSettings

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


def settings_from_values(values):
    out_position, out_ease, in_position, in_ease = values
    return WhipSettings(Adjust(out_position, out_ease), Adjust(in_position, in_ease))


def settings_text(settings):
    """Short list label, empty for the default ramp."""
    parts = []
    for side, adjust in (("first", settings.outgoing), ("second", settings.incoming)):
        if adjust != Adjust():
            parts.append(f"{side} {format_frames(adjust.position)} / {format_frames(adjust.ease)}")
    return f"  [{', '.join(parts)}]" if parts else ""


@dataclass
class ListedCut:
    key: tuple
    label: str
    clips: set
    settings: WhipSettings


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
        self.settings = WhipSettings()

    def _ramper(self):
        return SpeedRamper(self._open_bridge())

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
        out, into = plan.out_curve, plan.in_curve
        lines = [
            self._label(ramper, timeline, plan.cut),
            f"First clip: up to about {out.percent}%, {out.ease}-frame ease.  "
            f"Second clip: from about {into.percent}%, {into.ease}-frame ease.",
        ]
        return "\n".join(lines + self._limits(plan) + [f"Warning: {warning}" for warning in plan.warnings])

    def _nearest(self):
        ramper = self._ramper()
        timeline = ramper.timeline()
        self._drop_other_timeline(timeline)
        cut = ramper.nearest_cut(timeline)
        try:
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
            if saved.key == nearest:
                again = ListedCut(saved.key, saved.label, saved.clips, self.settings)
                plan = self._replan(ramper, original, [again])[0]
                return f"{self._describe(ramper, original, plan)}\nClick Redo Last Whip to use these settings."
        return None

    def check(self):
        preview = self._preview_redo()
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
        result = ramper.apply(plans)
        self._remember(ramper, timeline, result, cuts)
        count = "1 whip" if len(plans) == 1 else f"{len(plans)} whips"
        lines = [f"Added {count} in a new timeline: {result.name}", f"Your original is unchanged: {result.original_name}"]
        return True, "\n".join(lines + [f"Note: {warning}" for warning in result.warnings])

    def redo(self):
        """Rebuild the last timeline with new settings for the nearest whip."""
        ramper = self._ramper()
        last = self._last
        previous = ramper.timeline_by_id(last.created_id) if last else None
        original = ramper.timeline_by_id(last.original_id) if last else None
        if not previous or not original:
            raise SpeedRampError("There is no whip to redo yet. Click Apply Whips first")
        if ramper.timeline().GetUniqueId() != last.created_id:
            raise SpeedRampError(f"Open {previous.GetName()} first, then click Redo Last Whip")
        view = ramper.view()
        playhead = ramper.bridge.playhead_frame(previous)
        chosen = min(last.cuts, key=lambda saved: abs(saved.key[1] - playhead))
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
