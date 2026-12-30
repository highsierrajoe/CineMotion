"""DaVinci Resolve scripting helpers with a mock-friendly interface."""

from __future__ import annotations

import os
import uuid
from datetime import datetime

STILL_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic", ".webp"}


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


def unique_frame_path(folder, stem, role):
    os.makedirs(folder, exist_ok=True)
    safe_stem = "".join(char if char.isalnum() or char in "-_" else "-" for char in str(stem or "frame"))
    safe_stem = safe_stem.strip("-_") or "frame"
    token = uuid.uuid4().hex[:8]
    stamp = datetime.now().strftime("%H%M%S")
    return os.path.join(folder, f"{safe_stem}-{role}-{stamp}-{token}.png")


def clip_file_path(clip):
    if clip is None or not hasattr(clip, "GetClipProperty"):
        return ""
    props = clip.GetClipProperty() or {}
    return str(props.get("File Path") or props.get("File Path ") or "").strip()


def clip_type(clip):
    if clip is None or not hasattr(clip, "GetClipProperty"):
        return ""
    props = clip.GetClipProperty() or {}
    return str(props.get("Type") or props.get("Clip Type") or "").strip()


def is_still_path(path):
    ext = os.path.splitext(str(path or ""))[1].lower()
    return ext in STILL_EXTENSIONS


def is_still_clip(clip):
    path = clip_file_path(clip)
    if is_still_path(path):
        return True
    kind = clip_type(clip).lower()
    return kind == "still" or kind == "still image"


def is_video_clip(clip):
    if clip is None or is_still_clip(clip):
        return False
    path = clip_file_path(clip)
    ext = os.path.splitext(path)[1].lower()
    if ext in {".mov", ".mp4", ".mxf", ".avi", ".mkv", ".m4v", ".webm"}:
        return True
    kind = clip_type(clip).lower()
    return "video" in kind or kind in {"movie", "clip"}


def video_mark_range(marks):
    """Return (in_frame, out_frame) when both Source/Timeline video marks are set."""
    if not isinstance(marks, dict):
        return None
    video = marks.get("video")
    if not isinstance(video, dict):
        video = marks if ("in" in marks or "out" in marks) else {}
    if video.get("in") in (None, "") or video.get("out") in (None, ""):
        return None
    try:
        return int(video["in"]), int(video["out"])
    except (TypeError, ValueError):
        return None


def video_in_mark(marks):
    """Return the Source Viewer I mark frame when it is set."""
    if not isinstance(marks, dict):
        return None
    video = marks.get("video")
    if not isinstance(video, dict):
        video = marks if "in" in marks else {}
    if video.get("in") in (None, ""):
        return None
    try:
        return int(video["in"])
    except (TypeError, ValueError):
        return None


def duration_seconds_from_frames(in_frame, out_frame, fps):
    fps = float(fps or 24) or 24.0
    frames = max(1, int(out_frame) - int(in_frame) + 1)
    return max(1, int(round(frames / fps)))


def clip_frame_count(clip):
    props = _call(clip, "GetClipProperty") or {}
    for key in ("Frames", "End", "Duration"):
        try:
            value = int(props.get(key) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    return 0


def _call(obj, name, *args):
    method = getattr(obj, name, None) if obj is not None else None
    if not callable(method):
        return None
    try:
        return method(*args)
    except Exception:
        return None


class ResolveBridge:
    def __init__(self, resolve):
        if resolve is None:
            raise ResolveBridgeError("DaVinci Resolve is not running")
        self.resolve = resolve
        self._bind(self._open_project())

    def _open_project(self):
        project = self.resolve.GetProjectManager().GetCurrentProject()
        if not project:
            raise ResolveBridgeError("No Resolve project is open")
        return project

    @staticmethod
    def _project_key(project):
        return _call(project, "GetUniqueId") or _call(project, "GetName")

    def _bind(self, project):
        self.project = project
        self.media_pool = project.GetMediaPool()
        self._key, self._name = self._project_key(project), _call(project, "GetName")

    def follow_project(self):
        """Use the project that is open now. Returns True when it is another one."""
        project = self._open_project()
        changed = self._project_key(project) != self._key
        self._bind(project)
        return changed

    def require_project(self, saved_path=None):
        """Stop before touching Resolve if the user has opened another project."""
        if self._project_key(self._open_project()) == self._key:
            return
        saved = f"The clip was saved to {saved_path}. " if saved_path else ""
        raise ResolveBridgeError(f"{saved}This belongs to {self.project_name()}, which is no longer the open project")

    def project_name(self):
        return _call(self.project, "GetName") or self._name or "Untitled"

    def fps(self):
        timeline = self.project.GetCurrentTimeline()
        if timeline and hasattr(timeline, "GetSetting"):
            value = timeline.GetSetting("timelineFrameRate")
            if value:
                return float(value)
        value = self.project.GetSetting("timelineFrameRate") if hasattr(self.project, "GetSetting") else None
        return float(value or 24)

    def export_playhead_frame(self, dest_path):
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        ok = self.project.ExportCurrentFrameAsStill(dest_path)
        if not ok or not os.path.exists(dest_path):
            raise ResolveBridgeError("Could not export the current playhead frame")
        return dest_path

    def export_native_frame(self, target, offset, dest_path):
        """Export a frame with Resolve 21.2 ExportFrame, without moving the playhead."""
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        exporter = getattr(target, "ExportFrame", None) if target is not None else None
        if callable(exporter):
            try:
                ok = exporter(int(offset), {"outputType": "file", "filePath": dest_path})
            except Exception:
                ok = False
            if ok and os.path.exists(dest_path):
                return dest_path
        return None

    def export_frame_or_fallback(self, target, offset, dest_path, fallback_timecode=None):
        exported = self.export_native_frame(target, offset, dest_path)
        if exported:
            return exported
        if fallback_timecode:
            return self.export_frame_at_timecode(fallback_timecode, dest_path)
        return self.export_playhead_frame(dest_path)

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

    def selected_media_clips(self):
        return list(_call(self.media_pool, "GetSelectedClips") or [])

    def selected_media_paths(self):
        paths = []
        for clip in self.selected_media_clips():
            path = clip_file_path(clip)
            if path:
                paths.append(path)
        return paths

    def first_selected_still(self):
        for clip in self.selected_media_clips():
            if is_still_clip(clip):
                return clip
        return None

    def first_selected_video(self, require_marks=False):
        for clip in self.selected_media_clips():
            if is_still_clip(clip):
                continue
            if require_marks and not video_mark_range(_call(clip, "GetMarkInOut") or {}):
                continue
            return clip
        return None

    def _marked_video_clips_in_folder(self, folder):
        marked = []
        for clip in _call(folder, "GetClipList") or []:
            if clip is None or is_still_clip(clip):
                continue
            if not is_video_clip(clip):
                continue
            if video_mark_range(_call(clip, "GetMarkInOut") or {}):
                marked.append(clip)
        return marked

    def _prefer_named_clip(self, clips, preferred_name=None):
        if not clips:
            return None
        wanted = str(preferred_name or "").strip()
        if wanted:
            for clip in clips:
                name = str(_call(clip, "GetName") or "").strip()
                if name == wanted:
                    return clip
        return clips[0]

    def find_marked_video_clip(self, preferred_name=None):
        """Return a Media Pool video clip that already has Source Viewer I/O marks."""
        current = self.current_folder()
        found = self._marked_video_clips_in_folder(current)
        if not found:
            root = _call(self.media_pool, "GetRootFolder")
            seen = {id(current)} if current is not None else set()

            def walk(folder):
                if folder is None or id(folder) in seen:
                    return
                seen.add(id(folder))
                found.extend(self._marked_video_clips_in_folder(folder))
                for child in (_call(folder, "GetSubFolderList") or []):
                    walk(child)

            walk(root)
        return self._prefer_named_clip(found, preferred_name)

    def current_folder(self):
        return _call(self.media_pool, "GetCurrentFolder")

    def restore_folder(self, folder):
        if folder is None:
            return False
        return bool(_call(self.media_pool, "SetCurrentFolder", folder))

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

    def import_clip(self, path, append=False, bin_name="CineMotion"):
        previous = self.current_folder()
        try:
            self.ensure_bin(bin_name or "CineMotion")
            items = self.media_pool.ImportMedia([path])
            if not items:
                raise ResolveBridgeError(f"Could not import {path}")
            if append:
                timeline = self.project.GetCurrentTimeline()
                if not timeline:
                    raise ResolveBridgeError("No active timeline to append to")
                self.media_pool.AppendToTimeline(items)
            return items
        finally:
            self.restore_folder(previous)

    def list_bins(self):
        bins = []

        def walk(folder, prefix):
            name = folder.GetName() if hasattr(folder, "GetName") else "Bin"
            path = f"{prefix} / {name}" if prefix else name
            bins.append({"path": path, "name": name, "folder": folder})
            for child in (_call(folder, "GetSubFolderList") or []):
                walk(child, path)

        root = self.media_pool.GetRootFolder()
        walk(root, "")
        return bins

    def folder_by_path(self, path):
        wanted = str(path or "").strip()
        for item in self.list_bins():
            if item["path"] == wanted:
                return item["folder"]
        return None

    def stills_in_folder(self, folder):
        clips = _call(folder, "GetClipList") or []
        return [clip for clip in clips if is_still_clip(clip)]

    def videos_in_folder(self, folder):
        clips = _call(folder, "GetClipList") or []
        return [clip for clip in clips if is_video_clip(clip)]

    def timeline_start_frame(self, timeline=None):
        timeline = timeline or self.project.GetCurrentTimeline()
        start = _call(timeline, "GetStartFrame")
        if start is not None:
            return int(start)
        return 0

    def playhead_frame(self, timeline=None):
        timeline = timeline or self.project.GetCurrentTimeline()
        current = _call(timeline, "GetCurrentFrame")
        if current is not None:
            return int(current)
        timecode = _call(timeline, "GetCurrentTimecode") or "01:00:00:00"
        start_tc = _call(timeline, "GetStartTimecode") or "01:00:00:00"
        fps = int(round(self.fps()))
        def to_frames(value):
            parts = [int(part) for part in str(value).replace(";", ":").split(":")]
            while len(parts) < 4:
                parts.append(0)
            return ((parts[0] * 3600) + (parts[1] * 60) + parts[2]) * fps + parts[3]
        return self.timeline_start_frame(timeline) + (to_frames(timecode) - to_frames(start_tc))

    def topmost_clip_at_playhead(self, timeline=None):
        timeline = timeline or self.project.GetCurrentTimeline()
        if not timeline:
            return None
        playhead = self.playhead_frame(timeline)
        track_count = int(_call(timeline, "GetTrackCount", "video") or 0)
        found = None
        for index in range(1, track_count + 1):
            items = _call(timeline, "GetItemListInTrack", "video", index) or []
            for item in items:
                start = int(_call(item, "GetStart") or 0)
                end = int(_call(item, "GetEnd") or start)
                if start <= playhead < end:
                    found = item
        return found

    def media_pool_source(self, clip, require_marks=False):
        if clip is None:
            return None
        path = clip_file_path(clip)
        still = is_still_clip(clip)
        marks = video_mark_range(_call(clip, "GetMarkInOut") or {})
        frames = clip_frame_count(clip)
        if still:
            return {
                "kind": "media-pool",
                "name": _call(clip, "GetName") or os.path.basename(path) or "Media Pool clip",
                "type": "still",
                "in_frame": 0,
                "out_frame": 0,
                "duration": 1,
                "timeline": None,
                "item": None,
                "media": clip,
                "path": path or None,
                "still": True,
                "marked": False,
            }
        if require_marks and not marks:
            return None
        in_frame = marks[0] if marks else 0
        out_frame = marks[1] if marks else max(0, (frames or 1) - 1)
        return {
            "kind": "media-pool-marks" if marks else "media-pool",
            "name": _call(clip, "GetName") or os.path.basename(path) or "Media Pool clip",
            "type": "video",
            "in_frame": in_frame,
            "out_frame": out_frame,
            "duration": max(1, (frames or (out_frame - in_frame + 1))),
            "timeline": None,
            "item": None,
            "media": clip,
            "path": path or None,
            "still": False,
            "marked": bool(marks),
        }

    def timeline_clip_source(self, timeline, item):
        if timeline is None or item is None:
            return None
        media = _call(item, "GetMediaPoolItem")
        path = clip_file_path(media) if media is not None else ""
        still = is_still_clip(media) if media is not None else False
        start = int(_call(item, "GetStart") or 0)
        end = int(_call(item, "GetEnd") or (start + 1))
        duration = max(1, int(_call(item, "GetDuration") or (end - start)))
        return {
            "kind": "timeline-clip",
            "name": _call(item, "GetName") or "Timeline clip",
            "type": "still" if still else "video",
            "in_frame": start,
            "out_frame": max(start, end - 1),
            "clip_start": start,
            "clip_end": end,
            "duration": duration,
            "timeline": timeline,
            "item": item,
            "media": media,
            "path": path or None,
            "still": still,
            "marked": False,
        }

    def timeline_item_for_source(self, timeline=None):
        timeline = timeline or self.project.GetCurrentTimeline()
        if not timeline:
            return None
        item = _call(timeline, "GetCurrentVideoItem")
        if item is None:
            selected_items = _call(timeline, "GetSelectedClips") or []
            item = selected_items[0] if selected_items else None
        if item is None:
            item = self.topmost_clip_at_playhead(timeline)
        return item

    def timeline_marks_source(self, timeline=None):
        timeline = timeline or self.project.GetCurrentTimeline()
        if not timeline:
            return None
        marks = video_mark_range(_call(timeline, "GetMarkInOut") or {})
        if not marks:
            return None
        return {
            "kind": "timeline-marks",
            "name": "Timeline In/Out",
            "type": "marks",
            "in_frame": marks[0],
            "out_frame": marks[1],
            "duration": max(1, marks[1] - marks[0] + 1),
            "timeline": timeline,
            "item": None,
            "media": None,
            "path": None,
            "still": False,
            "marked": True,
        }

    def timeline_frame_source(self, timeline=None):
        timeline = timeline or self.project.GetCurrentTimeline()
        if not timeline:
            return None
        frame = self.playhead_frame(timeline)
        return {
            "kind": "timeline-frame",
            "name": "Timeline frame",
            "type": "still",
            "in_frame": frame,
            "out_frame": frame,
            "duration": 1,
            "timeline": timeline,
            "item": None,
            "media": None,
            "path": None,
            "still": True,
            "marked": False,
        }

    def file_still_source(self, path):
        resolved = os.path.abspath(os.path.expanduser(str(path or "").strip()))
        if not resolved or not os.path.isfile(resolved):
            raise ResolveBridgeError("Could not open the selected photo")
        if not is_still_path(resolved):
            raise ResolveBridgeError(
                "Choose a photo (.jpg, .jpeg, .png, .tif, .tiff, .webp, or .heic)"
            )
        return {
            "kind": "file",
            "name": os.path.basename(resolved),
            "type": "still",
            "in_frame": 0,
            "out_frame": 0,
            "duration": 1,
            "timeline": None,
            "item": None,
            "media": None,
            "path": resolved,
            "still": True,
            "marked": False,
        }

    def detect_still_source(self):
        still = self.first_selected_still()
        if still is not None:
            source = self.media_pool_source(still)
            if source:
                return source
        timeline = self.project.GetCurrentTimeline()
        if timeline:
            item = self.timeline_item_for_source(timeline)
            source = self.timeline_clip_source(timeline, item)
            if source and source.get("still"):
                return source
            frame_source = self.timeline_frame_source(timeline)
            if frame_source:
                return frame_source
        raise ResolveBridgeError(
            "Select a photo in Media Pool and click Refresh, or click Browse..."
        )

    def camera_media_pool_source(self, clip):
        """Return a Media Pool source whose start frame is the Source Viewer I mark or frame 0."""
        source = self.media_pool_source(clip)
        if not source:
            return None
        if source.get("still"):
            return source
        in_mark = video_in_mark(_call(clip, "GetMarkInOut") or {})
        frame = in_mark if in_mark is not None else 0
        source = dict(source)
        source["kind"] = "media-pool-marks" if in_mark is not None else "media-pool"
        source["in_frame"] = frame
        source["out_frame"] = frame
        source["duration"] = 1
        source["marked"] = in_mark is not None
        source["still"] = False
        source["timeline"] = None
        source["item"] = None
        return source

    def detect_camera_source(self):
        """Detect the Image to Video source from the Media Pool only; never from the timeline."""
        selected = self.selected_media_clips()
        still = None
        video = None
        for clip in selected:
            if clip is None:
                continue
            if is_still_clip(clip):
                if still is None:
                    still = clip
                continue
            if video is None:
                video = clip
        if still is not None:
            source = self.media_pool_source(still)
            if source:
                return source
        if video is not None:
            source = self.camera_media_pool_source(video)
            if source:
                return source
        raise ResolveBridgeError(
            "Select a photo or source clip in the Media Pool and click Refresh, or click Browse..."
        )

    def detect_video_source(self):
        video = self.first_selected_video(require_marks=True)
        if video is not None:
            marked = self.media_pool_source(video, require_marks=True)
            if marked:
                return marked
        timeline = self.project.GetCurrentTimeline()
        marks_source = self.timeline_marks_source(timeline)
        if marks_source:
            return marks_source
        marked_clip = self.find_marked_video_clip()
        if marked_clip is not None:
            marked = self.media_pool_source(marked_clip, require_marks=True)
            if marked:
                return marked
        selected_video = self.first_selected_video()
        if selected_video is not None:
            source = self.media_pool_source(selected_video)
            if source and not source.get("still"):
                return source
        if timeline:
            source = self.timeline_clip_source(timeline, self.timeline_item_for_source(timeline))
            if source and not source.get("still"):
                return source
        raise ResolveBridgeError(
            "Mark I / O on a video clip in the Source Viewer (or Timeline) and click Refresh."
        )

    def detect_source(self, prefer_video=False, prefer_still=False):
        if prefer_still:
            return self.detect_still_source()
        if prefer_video:
            return self.detect_video_source()
        selected = self.selected_media_clips()
        selected_clip = selected[0] if selected else None
        if selected_clip is not None and is_still_clip(selected_clip):
            source = self.media_pool_source(selected_clip)
            if source:
                return source
        if selected_clip is not None and not is_still_clip(selected_clip):
            marked = self.media_pool_source(selected_clip, require_marks=True)
            if marked:
                return marked

        timeline = self.project.GetCurrentTimeline()
        if timeline:
            marks_source = self.timeline_marks_source(timeline)
            if marks_source:
                return marks_source
            source = self.timeline_clip_source(timeline, self.timeline_item_for_source(timeline))
            if source:
                return source
        if selected_clip is not None:
            source = self.media_pool_source(selected_clip)
            if source:
                return source
        raise ResolveBridgeError("No timeline clip, In/Out marks, or Media Pool selection found")

    def source_summary(self, source):
        if not source:
            return "No source detected"
        name = source.get("name") or "Source"
        kind = source.get("type") or source.get("kind")
        if source.get("still") or kind == "still":
            return f"{name}  ·  Still photo"
        fps = self.fps()
        start_tc = "01:00:00:00"
        timeline = source.get("timeline")
        if timeline is not None:
            start_tc = _call(timeline, "GetStartTimecode") or start_tc
        in_tc = frames_to_timecode(source.get("in_frame") or 0, fps, start_tc)
        out_tc = frames_to_timecode(source.get("out_frame") or 0, fps, start_tc)
        if source.get("kind") == "timeline-marks":
            label = "Timeline In/Out"
        elif source.get("kind") == "media-pool-marks":
            label = "Source Viewer In/Out"
        elif source.get("kind") == "media-pool" and not source.get("marked"):
            label = "Using full clip (mark I/O in Source Viewer and click Refresh to trim)"
        else:
            label = kind
        seconds = duration_seconds_from_frames(source.get("in_frame") or 0, source.get("out_frame") or 0, fps)
        return f"{name}  ·  {label}  ·  In {in_tc}  ·  Out {out_tc}  ·  {seconds}s"

    def grab_source_frames(self, folder, source=None, in_override=None, out_override=None):
        source = source or self.detect_source()
        stem = source.get("name") or "source"
        before = unique_frame_path(folder, stem, "in")
        after = unique_frame_path(folder, stem, "out")
        timeline = source.get("timeline")
        fps = self.fps()
        start_tc = _call(timeline, "GetStartTimecode") if timeline is not None else "01:00:00:00"

        if source.get("still") and source.get("path") and in_override is None:
            return {
                "before": source["path"],
                "after": out_override,
                "source": source,
            }

        if source.get("kind") == "timeline-frame":
            self.export_playhead_frame(before)
            return {"before": before, "after": None, "source": source}

        if source.get("kind") == "timeline-marks":
            start_frame = self.timeline_start_frame(timeline)
            in_frame = int(in_override if in_override is not None else source["in_frame"])
            out_frame = int(out_override if out_override is not None else source["out_frame"])
            self.export_frame_or_fallback(
                timeline,
                in_frame,
                before,
                frames_to_timecode(in_frame, fps, start_tc),
            )
            self.export_frame_or_fallback(
                timeline,
                out_frame,
                after,
                frames_to_timecode(out_frame, fps, start_tc),
            )
            return {"before": before, "after": after, "source": source}

        if source.get("kind") == "timeline-clip":
            item = source["item"]
            clip_start = int(source.get("clip_start") if source.get("clip_start") is not None else source["in_frame"])
            clip_end = int(source.get("clip_end") or (clip_start + int(source.get("duration") or 1)))
            duration = max(1, clip_end - clip_start)
            in_frame = int(in_override if in_override is not None else source["in_frame"])
            out_frame = int(out_override if out_override is not None else source["out_frame"])
            in_offset = max(0, in_frame - clip_start)
            out_offset = max(0, min(duration - 1, out_frame - clip_start))
            self.export_frame_or_fallback(
                item,
                in_offset,
                before,
                frames_to_timecode(in_frame, fps, start_tc),
            )
            if source.get("still"):
                return {"before": before, "after": out_override, "source": source}
            self.export_frame_or_fallback(
                item,
                out_offset,
                after,
                frames_to_timecode(out_frame, fps, start_tc),
            )
            return {"before": before, "after": after, "source": source}

        media = source.get("media")
        if source.get("still") and source.get("path"):
            return {"before": source["path"], "after": out_override, "source": source}
        in_offset = int(in_override if in_override is not None else source.get("in_frame") or 0)
        out_offset = int(out_override if out_override is not None else source.get("out_frame") or 0)
        exported_in = self.export_native_frame(media, in_offset, before)
        exported_out = self.export_native_frame(media, out_offset, after)
        if not exported_in or not exported_out:
            if source.get("path") and os.path.exists(source["path"]):
                return {"before": source["path"], "after": source["path"], "source": source}
            raise ResolveBridgeError("Could not export Media Pool clip frames")
        return {"before": before, "after": after, "source": source}

    def source_duration_seconds(self, source, model=None):
        if not source or source.get("still"):
            return None
        return duration_seconds_from_frames(
            source.get("in_frame") or 0,
            source.get("out_frame") or 0,
            self.fps(),
        )

    def output_dir(self, root=None):
        root = root or os.path.expanduser("~/Movies/CineMotion")
        stamp = datetime.now().strftime("%Y%m%d")
        path = os.path.join(root, self.project_name(), stamp)
        os.makedirs(path, exist_ok=True)
        return path
