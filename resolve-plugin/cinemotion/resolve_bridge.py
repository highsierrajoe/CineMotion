"""DaVinci Resolve scripting helpers with a mock-friendly interface."""

from __future__ import annotations

import os
from datetime import datetime


class ResolveBridgeError(RuntimeError):
    pass


def frames_to_timecode(frame, fps, start_timecode="01:00:00:00"):
    fps = int(round(float(fps or 24)))
    parts = [int(part) for part in str(start_timecode).replace(";", ":").split(":")]
    while len(parts) < 4:
        parts.append(0)
    start_frames = ((parts[0] * 3600) + (parts[1] * 60) + parts[2]) * fps + parts[3]
    total = start_frames + int(frame)
    frames = total % fps
    total //= fps
    seconds = total % 60
    total //= 60
    minutes = total % 60
    hours = total // 60
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frames:02d}"


class ResolveBridge:
    def __init__(self, resolve):
        if resolve is None:
            raise ResolveBridgeError("DaVinci Resolve is not running")
        self.resolve = resolve
        self.project = resolve.GetProjectManager().GetCurrentProject()
        if not self.project:
            raise ResolveBridgeError("No Resolve project is open")
        self.media_pool = self.project.GetMediaPool()

    def project_name(self):
        return self.project.GetName() or "Untitled"

    def fps(self):
        timeline = self.project.GetCurrentTimeline()
        if timeline and hasattr(timeline, "GetSetting"):
            value = timeline.GetSetting("timelineFrameRate")
            if value:
                return float(value)
        value = self.project.GetSetting("timelineFrameRate") if hasattr(self.project, "GetSetting") else None
        return float(value or 24)

    def export_playhead_frame(self, dest_path):
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        ok = self.project.ExportCurrentFrameAsStill(dest_path)
        if not ok or not os.path.exists(dest_path):
            raise ResolveBridgeError("Could not export the current playhead frame")
        return dest_path

    def export_frame_at_timecode(self, timecode, dest_path):
        timeline = self.project.GetCurrentTimeline()
        if not timeline:
            raise ResolveBridgeError("No active timeline")
        if not timeline.SetCurrentTimecode(timecode):
            raise ResolveBridgeError(f"Could not move playhead to {timecode}")
        return self.export_playhead_frame(dest_path)

    def grab_before_after(self, folder, mode="in-out"):
        os.makedirs(folder, exist_ok=True)
        before = os.path.join(folder, "before.png")
        after = os.path.join(folder, "after.png")
        timeline = self.project.GetCurrentTimeline()
        if mode == "playhead":
            self.export_playhead_frame(before)
            return {"before": before, "after": None}
        if not timeline:
            raise ResolveBridgeError("No active timeline")
        if mode == "selected-clips":
            clips = timeline.GetSelectedClips() if hasattr(timeline, "GetSelectedClips") else None
            if not clips or len(clips) < 2:
                raise ResolveBridgeError("Select two timeline clips for before/after frames")
            first, second = clips[0], clips[1]
            start_tc = timeline.GetStartTimecode() if hasattr(timeline, "GetStartTimecode") else "01:00:00:00"
            fps = self.fps()
            self.export_frame_at_timecode(frames_to_timecode(first.GetStart(), fps, start_tc), before)
            end_frame = second.GetEnd() - 1 if hasattr(second, "GetEnd") else second.GetStart()
            self.export_frame_at_timecode(frames_to_timecode(end_frame, fps, start_tc), after)
            return {"before": before, "after": after}
        marks = timeline.GetMarkInOut() if hasattr(timeline, "GetMarkInOut") else {}
        video = (marks or {}).get("video") or {}
        if "in" not in video or "out" not in video:
            raise ResolveBridgeError("Set timeline In and Out marks, or choose playhead / selected clips")
        start_tc = timeline.GetStartTimecode() if hasattr(timeline, "GetStartTimecode") else "01:00:00:00"
        fps = self.fps()
        self.export_frame_at_timecode(frames_to_timecode(video["in"], fps, start_tc), before)
        self.export_frame_at_timecode(frames_to_timecode(video["out"], fps, start_tc), after)
        return {"before": before, "after": after}

    def selected_media_paths(self):
        clips = self.media_pool.GetSelectedClips() or []
        paths = []
        for clip in clips:
            path = None
            if hasattr(clip, "GetClipProperty"):
                props = clip.GetClipProperty() or {}
                path = props.get("File Path") or props.get("File Path ")
            if path:
                paths.append(path)
        return paths

    def ensure_bin(self, name="CineMotion"):
        root = self.media_pool.GetRootFolder()
        for folder in root.GetSubFolderList() or []:
            if folder.GetName() == name:
                self.media_pool.SetCurrentFolder(folder)
                return folder
        folder = self.media_pool.AddSubFolder(root, name)
        if not folder:
            raise ResolveBridgeError("Could not create the CineMotion media pool bin")
        self.media_pool.SetCurrentFolder(folder)
        return folder

    def import_clip(self, path, append=False):
        self.ensure_bin("CineMotion")
        items = self.media_pool.ImportMedia([path])
        if not items:
            raise ResolveBridgeError(f"Could not import {path}")
        if append:
            timeline = self.project.GetCurrentTimeline()
            if not timeline:
                raise ResolveBridgeError("No active timeline to append to")
            self.media_pool.AppendToTimeline(items)
        return items

    def output_dir(self, root=None):
        root = root or os.path.expanduser("~/Movies/CineMotion")
        stamp = datetime.now().strftime("%Y%m%d")
        path = os.path.join(root, self.project_name(), stamp)
        os.makedirs(path, exist_ok=True)
        return path
