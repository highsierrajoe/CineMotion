"""Sequential Batch Bin orchestration for the Resolve plugin."""

from __future__ import annotations

from .kling import GenerationCancelled, raise_if_stopped
from .resolve_bridge import clip_file_path, is_still_clip, is_video_clip, video_mark_range


def collect_batch_stills(bridge, folder):
    stills = []
    for clip in bridge.stills_in_folder(folder) if folder is not None else []:
        if not is_still_clip(clip):
            continue
        path = clip_file_path(clip)
        if not path:
            continue
        stills.append({
            "name": getattr(clip, "GetName", lambda: path)(),
            "path": path,
            "clip": clip,
            "kind": "still",
        })
    return stills


def collect_batch_videos(bridge, folder):
    videos = []
    clips = []
    if folder is not None:
        getter = getattr(bridge, "videos_in_folder", None)
        clips = getter(folder) if callable(getter) else (folder.GetClipList() if hasattr(folder, "GetClipList") else [])
    for clip in clips:
        if not is_video_clip(clip):
            continue
        path = clip_file_path(clip)
        marks = None
        getter = getattr(clip, "GetMarkInOut", None)
        if callable(getter):
            try:
                marks = video_mark_range(getter() or {})
            except Exception:
                marks = None
        videos.append({
            "name": getattr(clip, "GetName", lambda: path or "clip")(),
            "path": path,
            "clip": clip,
            "kind": "video",
            "in_frame": marks[0] if marks else None,
            "out_frame": marks[1] if marks else None,
        })
    return videos


def batch_progress_label(index, total):
    total = max(0, int(total or 0))
    current = max(0, min(int(index or 0), total))
    return f"{current} / {total}"


def run_batch(items, process_one, should_stop=None, on_progress=None):
    """Process stills one at a time. Failures are recorded and do not abort the batch."""
    results = []
    total = len(items or [])
    for index, item in enumerate(items or [], start=1):
        raise_if_stopped(should_stop)
        if on_progress:
            on_progress({
                "index": index,
                "total": total,
                "label": batch_progress_label(index, total),
                "item": item,
                "status": "running",
            })
        try:
            output = process_one(item, index, total)
            results.append({
                "item": item,
                "ok": True,
                "output": output,
                "error": None,
            })
        except GenerationCancelled:
            results.append({
                "item": item,
                "ok": False,
                "output": None,
                "error": "Cancelled",
            })
            break
        except Exception as error:
            results.append({
                "item": item,
                "ok": False,
                "output": None,
                "error": str(error),
            })
        if on_progress:
            on_progress({
                "index": index,
                "total": total,
                "label": batch_progress_label(index, total),
                "item": item,
                "status": "done",
                "result": results[-1],
            })
    return results


def failed_items(results):
    return [entry["item"] for entry in (results or []) if not entry.get("ok")]


def summarize_results(results):
    lines = []
    for entry in results or []:
        name = (entry.get("item") or {}).get("name") or (entry.get("item") or {}).get("path") or "clip"
        if entry.get("ok"):
            lines.append(f"OK  {name}")
        else:
            lines.append(f"FAIL  {name}  ·  {entry.get('error') or 'failed'}")
    ok = sum(1 for entry in (results or []) if entry.get("ok"))
    failed = sum(1 for entry in (results or []) if not entry.get("ok"))
    header = f"{ok} succeeded, {failed} failed"
    return header + (("\n" + "\n".join(lines)) if lines else "")
