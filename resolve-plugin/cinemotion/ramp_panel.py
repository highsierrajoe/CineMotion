"""State and messages for the Speed Ramps tab, kept apart from the window code."""

from __future__ import annotations

from .resolve_bridge import _call, frames_to_timecode
from .speed_ramp import SpeedRampError, SpeedRamper

RAMP_PLACEHOLDER = "Park the playhead near a cut, then click Use Nearest Cut."
RAMP_LIST_PLACEHOLDER = "No cuts listed. Apply Whips uses the cut nearest the playhead."


class RampPanel:
    def __init__(self, open_bridge):
        # A fresh bridge per action follows the user when they switch projects.
        self._open_bridge = open_bridge
        self._timeline_id = None
        self._cuts = []
        self._shown = None

    def _ramper(self):
        return SpeedRamper(self._open_bridge())

    @staticmethod
    def _key(cut):
        return cut.track, cut.frame

    def _label(self, ramper, timeline, cut):
        fps = ramper.timeline_fps(timeline)
        start_timecode = _call(timeline, "GetStartTimecode") or "01:00:00:00"
        timecode = frames_to_timecode(cut.frame - int(timeline.GetStartFrame()), fps, start_timecode)
        return f"{timecode}  {cut.outgoing.GetName()} → {cut.incoming.GetName()}"

    def _describe(self, ramper, timeline, plan):
        lines = [
            self._label(ramper, timeline, plan.cut),
            f"Speeds out to about {plan.out_curve.percent}%, in from about {plan.in_curve.percent}%.",
        ]
        return "\n".join(lines + [f"Warning: {warning}" for warning in plan.warnings])

    def _nearest(self):
        ramper = self._ramper()
        timeline = ramper.timeline()
        self._drop_other_timeline(timeline)
        cut = ramper.nearest_cut(timeline)
        try:
            return ramper, timeline, ramper.plan(cut, timeline)
        except SpeedRampError as error:
            raise SpeedRampError(f"{self._label(ramper, timeline, cut)}\n{error}") from error

    def _drop_other_timeline(self, timeline):
        """The list belongs to one timeline, so start over when it changes."""
        current = timeline.GetUniqueId()
        if current != self._timeline_id:
            self._timeline_id, self._cuts, self._shown = current, [], None

    def check(self):
        ramper, timeline, plan = self._nearest()
        self._shown = self._key(plan.cut)
        return self._describe(ramper, timeline, plan)

    def add(self):
        ramper, timeline, plan = self._nearest()
        key = self._key(plan.cut)
        self._shown = key
        text = self._describe(ramper, timeline, plan)
        if any(saved[0] == key for saved in self._cuts):
            return f"{text}\nAlready in the list."
        used = {name for _, _, clips in self._cuts for name in clips}
        clips = {(clip.name, clip.start) for clip in (plan.out_clip, plan.in_clip)}
        shared = sorted(name for name, _ in used & clips)
        if shared:
            raise SpeedRampError(f"{shared[0]} is already in another whip on the list. Leave a clip between them")
        self._cuts.append((key, self._label(ramper, timeline, plan.cut), clips))
        self._cuts.sort(key=lambda saved: saved[0][1])
        return f"{text}\nAdded to the list."

    def clear(self):
        self._cuts = []

    def list_text(self):
        if not self._cuts:
            return RAMP_LIST_PLACEHOLDER
        return "\n".join(f"{number}. {label}" for number, (_, label, _) in enumerate(self._cuts, 1))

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
            found = {self._key(cut): cut for cut in ramper.cuts(timeline)}
            plans = []
            for key, label, clips in self._cuts:
                plan = ramper.plan(found[key], timeline) if key in found else None
                if plan is None or {(clip.name, clip.start) for clip in (plan.out_clip, plan.in_clip)} != clips:
                    raise SpeedRampError(f"This cut has changed: {label}. Clear the list and add it again")
                plans.append(plan)
        else:
            ramper, timeline, plan = self._nearest()
            key = self._key(plan.cut)
            if plan.warnings and key != self._shown:
                self._shown = key
                text = self._describe(ramper, timeline, plan)
                return False, f"{text}\nClick Apply Whips again to use the softer ramp."
            plans = [plan]
        result = ramper.apply(plans)
        self._timeline_id, self._cuts, self._shown = result.timeline.GetUniqueId(), [], None
        count = "1 whip" if len(plans) == 1 else f"{len(plans)} whips"
        lines = [f"Added {count} in a new timeline: {result.name}", f"Your original is unchanged: {result.original_name}"]
        return True, "\n".join(lines + [f"Note: {warning}" for warning in result.warnings])
