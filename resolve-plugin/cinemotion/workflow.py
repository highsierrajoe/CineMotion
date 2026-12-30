"""UI-independent generation workflow helpers for the Resolve plugin."""

from __future__ import annotations

from .prompts import (
    DEFAULT_EFFECT_PRESET_LABEL,
    normalize_camera_move,
    normalize_effect_preset,
    season_pair_for_preset,
)

TAB_CAMERA = 0
TAB_EFFECTS = 1
TAB_BATCH = 2
TAB_RAMPS = 3
TAB_LABELS = ("Image to Video", "AI Effects", "Batch Bin", "Speed Ramps")

WORKFLOW_IMAGE_MOVE_EFFECT = "Image → Camera Move → AI Effect"
WORKFLOW_VIDEO_EFFECT = "Video Clip → AI Effect"
WORKFLOW_STATIC_EFFECT = "Static Image → AI Effect"
EFFECT_WORKFLOW_LABELS = (
    WORKFLOW_IMAGE_MOVE_EFFECT,
    WORKFLOW_VIDEO_EFFECT,
    WORKFLOW_STATIC_EFFECT,
)
DEFAULT_EFFECT_WORKFLOW_LABEL = WORKFLOW_IMAGE_MOVE_EFFECT

BATCH_MODE_CAMERA = "Image to Video"
BATCH_MODE_IMAGE_MOVE = WORKFLOW_IMAGE_MOVE_EFFECT
BATCH_MODE_STATIC = WORKFLOW_STATIC_EFFECT
BATCH_MODE_VIDEO = WORKFLOW_VIDEO_EFFECT
BATCH_MODE_LABELS = (
    BATCH_MODE_CAMERA,
    BATCH_MODE_IMAGE_MOVE,
    BATCH_MODE_STATIC,
    BATCH_MODE_VIDEO,
)

IMAGE_STAGES = (
    "Grabbing frames",
    "Base camera move",
    "Generating AI end frame",
    "Ready for review",
    "Done",
)
MOVING_EFFECT_STAGE_LABELS = {
    1: "Stage 1/4 · Camera Move Video (Kling)",
    2: "Stage 2/4 · Extracting First & Last Frames",
    3: "Stage 3/4 · AI End Frame (Nano Banana)",
    4: "Stage 4/4 · Final AI Effect Video (Kling)",
}
NANO_BANANA_PROGRESS_LABEL = "Image Generation (Nano Banana)"
VIDEO_STAGES = (
    "Submitted",
    "Rendering",
    "Downloading",
    "Remuxing & Importing to Resolve",
)


def source_is_still(source):
    if not source:
        return False
    return bool(source.get("still") or source.get("type") == "still")


TIMELINE_SOURCE_KINDS = {"timeline-clip", "timeline-frame", "timeline-marks"}


def source_is_timeline(source):
    if not source:
        return False
    return str(source.get("kind") or "") in TIMELINE_SOURCE_KINDS


def normalize_effect_workflow(value):
    raw = str(value or "").strip()
    if raw in EFFECT_WORKFLOW_LABELS:
        return raw
    lowered = raw.lower()
    aliases = {
        "image-camera-effect": WORKFLOW_IMAGE_MOVE_EFFECT,
        "image → camera move → ai effect": WORKFLOW_IMAGE_MOVE_EFFECT,
        "video-clip-effect": WORKFLOW_VIDEO_EFFECT,
        "video clip → ai effect": WORKFLOW_VIDEO_EFFECT,
        "static-image-effect": WORKFLOW_STATIC_EFFECT,
        "static image → ai effect": WORKFLOW_STATIC_EFFECT,
    }
    return aliases.get(lowered, DEFAULT_EFFECT_WORKFLOW_LABEL)


def preview_available(workflow):
    """The AI end frame can be reviewed only when it comes from a still photo."""
    return normalize_effect_workflow(workflow) in {WORKFLOW_IMAGE_MOVE_EFFECT, WORKFLOW_STATIC_EFFECT}


def camera_motion_enabled(source=None, preset=None, workflow=None):
    """Camera Move is clickable for the Image → Camera Move → AI Effect workflow."""
    if workflow is not None:
        return normalize_effect_workflow(workflow) == WORKFLOW_IMAGE_MOVE_EFFECT
    return source_is_still(source)


def season_enabled(preset=None):
    return False


def custom_prompt_required(preset):
    return normalize_effect_preset(preset) == "custom"


def uses_moving_twilight(source, preset, motion, workflow=None):
    movement = normalize_camera_move(motion)
    if workflow is not None:
        return (
            normalize_effect_workflow(workflow) == WORKFLOW_IMAGE_MOVE_EFFECT
            and movement not in {None, "", "none"}
        )
    return (
        source_is_still(source)
        and movement not in {None, "", "none"}
    )


def uses_moving_effect(workflow, motion):
    movement = normalize_camera_move(motion)
    return (
        normalize_effect_workflow(workflow) == WORKFLOW_IMAGE_MOVE_EFFECT
        and movement not in {None, "", "none"}
    )


def preview_html(path, width=240):
    if not path:
        return ""
    uri = path if str(path).startswith("file:") else f"file://{path}"
    return f'<img src="{uri}" width="{int(width)}">'


def thumbnail_html(path, width=160):
    return preview_html(path, width=width)


def _stage_number(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number in MOVING_EFFECT_STAGE_LABELS else None


def moving_effect_stage_label(stage):
    number = _stage_number(stage)
    return MOVING_EFFECT_STAGE_LABELS.get(number)


POST_PIPELINE_STATUSES = {"completed", "succeed", "succeeded", "downloading", "done"}
TERMINAL_IMAGE_STAGES = {"Ready for review", "Done"}


def moving_effect_stage_number(value):
    """Return 1-4 from a stage number or a Stage N/4 label."""
    number = _stage_number(value)
    if number:
        return number
    text = str(value or "").strip().lower()
    if not text:
        return None
    for stage, label in MOVING_EFFECT_STAGE_LABELS.items():
        if text == label.lower() or f"stage {stage}/4" in text:
            return stage
    return None


def is_post_pipeline_task(task):
    status = str((task or {}).get("status") or "").strip().lower()
    label = str((task or {}).get("stageLabel") or status).lower()
    if status in POST_PIPELINE_STATUSES:
        return True
    return any(token in label for token in ("download", "remux", "importing"))


def new_run_progress_tracker():
    return {
        "job_id": None,
        "logged_end_frame_provider": None,
        "highest_stage": 0,
        "last_logged_stage": None,
    }


def bind_progress_tracker_job(tracker, task):
    """Reset per-job log state when a new job id appears (batch runs)."""
    if tracker is None:
        tracker = new_run_progress_tracker()
    job_id = (task or {}).get("jobId")
    if job_id and tracker.get("job_id") and job_id != tracker.get("job_id"):
        tracker["logged_end_frame_provider"] = None
        tracker["highest_stage"] = 0
        tracker["last_logged_stage"] = None
    if job_id:
        tracker["job_id"] = job_id
    return tracker


def consume_end_frame_provider_log(provider, tracker):
    """Return the end-frame log line once per provider for the current job."""
    if tracker is None:
        tracker = new_run_progress_tracker()
    provider = str(provider or "").strip()
    if not provider:
        return None
    if tracker.get("logged_end_frame_provider") == provider:
        return None
    tracker["logged_end_frame_provider"] = provider
    return f"End frame generated with {provider}"


def stabilize_moving_effect_stage(candidate, previous_stage=None, highest_stage=0, task=None, moving=False):
    """Never rewind a 4-stage moving run to an earlier stage label."""
    if not moving:
        return candidate
    previous_number = moving_effect_stage_number(previous_stage) or 0
    highest = max(int(highest_stage or 0), previous_number)
    candidate_number = moving_effect_stage_number(candidate)
    if candidate in TERMINAL_IMAGE_STAGES:
        if candidate == "Done" or highest >= 3 or previous_stage in TERMINAL_IMAGE_STAGES:
            return candidate
        if highest:
            return MOVING_EFFECT_STAGE_LABELS.get(highest) or candidate
        return candidate
    if is_post_pipeline_task(task) and (candidate_number is None or candidate_number < 4):
        return MOVING_EFFECT_STAGE_LABELS[max(highest, 4)]
    if candidate_number is None:
        if highest:
            return MOVING_EFFECT_STAGE_LABELS[highest]
        if previous_stage in TERMINAL_IMAGE_STAGES:
            return previous_stage
        return candidate
    if highest and candidate_number < highest:
        return MOVING_EFFECT_STAGE_LABELS[highest]
    return candidate


def consume_stage_log(stage_label, tracker, moving=False):
    """Log each moving stage once, in forward order. Other stages log on change."""
    if tracker is None:
        tracker = new_run_progress_tracker()
    label = str(stage_label or "").strip()
    if not label:
        return None
    if moving:
        number = moving_effect_stage_number(label)
        if number:
            highest = int(tracker.get("highest_stage") or 0)
            if number <= highest:
                return None
            tracker["highest_stage"] = number
            tracker["last_logged_stage"] = label
            return label
        highest = int(tracker.get("highest_stage") or 0)
        if highest and label not in TERMINAL_IMAGE_STAGES and moving_effect_stage_number(label) is None:
            # Keep the last numbered stage; do not log a fallback such as Stage 1/4.
            if label == MOVING_EFFECT_STAGE_LABELS.get(1) and highest > 1:
                return None
    if tracker.get("last_logged_stage") == label:
        return None
    tracker["last_logged_stage"] = label
    return label


def apply_progress_task(task, tracker=None, moving=False, previous_stage=None, include_stage_log=True):
    """Turn one poll/progress payload into deduplicated log lines and a stable stage."""
    tracker = bind_progress_tracker_job(tracker, task)
    logs = []
    provider_line = consume_end_frame_provider_log((task or {}).get("endFrameProvider"), tracker)
    if provider_line:
        logs.append(provider_line)
    stage = None
    if include_stage_log or moving:
        stage = image_stage_for_status(task, moving=moving, previous_stage=previous_stage)
        if moving:
            stage = stabilize_moving_effect_stage(
                stage,
                previous_stage=previous_stage,
                highest_stage=tracker.get("highest_stage") or 0,
                task=task,
                moving=True,
            )
        if include_stage_log:
            stage_line = consume_stage_log(stage, tracker, moving=moving)
            if stage_line:
                logs.append(stage_line)
    return {"tracker": tracker, "stage": stage, "logs": logs}


def image_progress_heading(stage, moving=False):
    """Progress-bar title. Nano Banana is named only while that step is running."""
    text = str(stage or "").strip()
    if moving:
        if text in MOVING_EFFECT_STAGE_LABELS.values():
            return text
        mapped = moving_effect_stage_label(stage)
        if mapped:
            return mapped
        if text in {"Ready for review", "Done"}:
            return MOVING_EFFECT_STAGE_LABELS[3] if text == "Ready for review" else MOVING_EFFECT_STAGE_LABELS[4]
        if text in {"Idle", ""}:
            return MOVING_EFFECT_STAGE_LABELS[1]
        if "nano banana" in text.lower() or text == "Generating AI end frame":
            return MOVING_EFFECT_STAGE_LABELS[3]
        if text.lower() in {"downloading", "completed", "complete", "done"} or "remux" in text.lower() or "import" in text.lower():
            return MOVING_EFFECT_STAGE_LABELS[4]
        return text or MOVING_EFFECT_STAGE_LABELS[1]
    if text in {"Generating AI end frame", "Ready for review", "Done", "Idle", "Grabbing frames", ""}:
        return NANO_BANANA_PROGRESS_LABEL
    if "nano banana" in text.lower():
        return NANO_BANANA_PROGRESS_LABEL
    return NANO_BANANA_PROGRESS_LABEL


def image_stage_for_status(task, moving=False, previous_stage=None):
    status = str((task or {}).get("status") or "").strip().lower()
    stage = (task or {}).get("stage")
    label = str((task or {}).get("stageLabel") or "").lower()
    stage_number = _stage_number(stage)
    if status == "awaiting_preview" or "ready for review" in label:
        return "Ready for review"
    if status in {"completed", "succeed", "succeeded"} and not (task or {}).get("videoUrl"):
        return "Done"
    if "grab" in label:
        return "Grabbing frames"
    if moving:
        if stage_number:
            mapped = MOVING_EFFECT_STAGE_LABELS[stage_number]
        elif "stage 1/4" in label or "camera move" in label or "daytime" in label:
            mapped = MOVING_EFFECT_STAGE_LABELS[1]
        elif "stage 2/4" in label or "extract" in label:
            mapped = MOVING_EFFECT_STAGE_LABELS[2]
        elif "stage 4/4" in label or "final ai effect" in label or "rendering" in label:
            mapped = MOVING_EFFECT_STAGE_LABELS[4]
        elif (
            "stage 3/4" in label
            or "end frame" in label
            or "twilight" in label
            or "nano banana" in label
            or "editing" in status
        ):
            mapped = MOVING_EFFECT_STAGE_LABELS[3]
        elif is_post_pipeline_task(task) or ((task or {}).get("videoUrl") and status in POST_PIPELINE_STATUSES):
            mapped = MOVING_EFFECT_STAGE_LABELS[4]
        elif (task or {}).get("endFrameProvider"):
            previous_number = moving_effect_stage_number(previous_stage) or 0
            mapped = MOVING_EFFECT_STAGE_LABELS[max(previous_number, 3)]
        else:
            previous_number = moving_effect_stage_number(previous_stage)
            if previous_number:
                mapped = MOVING_EFFECT_STAGE_LABELS[previous_number]
            elif previous_stage in TERMINAL_IMAGE_STAGES:
                mapped = previous_stage
            else:
                mapped = MOVING_EFFECT_STAGE_LABELS[1]
        return stabilize_moving_effect_stage(
            mapped,
            previous_stage=previous_stage,
            highest_stage=moving_effect_stage_number(previous_stage) or 0,
            task=task,
            moving=True,
        )
    if stage in {2, 3} or "end frame" in label or "twilight" in label or "editing" in status:
        return "Generating AI end frame"
    if (task or {}).get("endFrameProvider"):
        return "Generating AI end frame"
    return "Generating AI end frame"


def video_stage_for_status(task):
    status = str((task or {}).get("status") or "").strip().lower()
    label = str((task or {}).get("stageLabel") or status).lower()
    if "download" in label:
        return "Downloading"
    if "remux" in label or "import" in label:
        return "Remuxing & Importing to Resolve"
    if status in {"submitted", "queued"} or "submit" in label:
        return "Submitted"
    return "Rendering"


def image_progress_for_stage(stage):
    mapping = {
        "Grabbing frames": 12,
        "Base camera move": 38,
        "Generating AI end frame": 72,
        "Ready for review": 100,
        "Done": 100,
        "Idle": 0,
        MOVING_EFFECT_STAGE_LABELS[1]: 20,
        MOVING_EFFECT_STAGE_LABELS[2]: 42,
        MOVING_EFFECT_STAGE_LABELS[3]: 54,
        MOVING_EFFECT_STAGE_LABELS[4]: 70,
    }
    return mapping.get(stage, 8)


def video_progress_for_stage(stage, reported=None):
    mapping = {
        "Submitted": 8,
        "Rendering": 55,
        "Downloading": 90,
        "Remuxing & Importing to Resolve": 96,
        "Complete": 100,
        "Idle": 0,
    }
    if reported is not None:
        try:
            value = int(reported)
            if value not in {0, 50} and 0 < value < 100:
                return max(mapping.get(stage, 10), min(99, value))
        except (TypeError, ValueError):
            pass
    return mapping.get(stage, 10)


def validate_effect_request(preset, custom_prompt):
    preset_id = normalize_effect_preset(preset or DEFAULT_EFFECT_PRESET_LABEL)
    custom = str(custom_prompt or "").strip()
    if preset_id == "custom" and not custom:
        raise ValueError("Custom prompt is required for the Custom preset")
    return preset_id, custom


def plan_generation(
    tab,
    source,
    preset,
    motion,
    custom_prompt="",
    preview=False,
    workflow_mode=None,
):
    """Return a generation plan for the active tab and detected source."""
    still = source_is_still(source)
    if tab == TAB_CAMERA:
        return {
            "feature": "camera",
            "workflow": "single-frame",
            "needs_end_frame": False,
            "moving_twilight": False,
            "moving_effect": False,
            "preview": False,
            "use_clip_motion": not still,
            "custom_prompt": "",
            "season_pair": "summer-autumn",
        }
    preset_id, custom = validate_effect_request(preset, custom_prompt)
    season_pair = season_pair_for_preset(preset)
    mode = normalize_effect_workflow(workflow_mode) if workflow_mode else None
    if mode == WORKFLOW_IMAGE_MOVE_EFFECT:
        moving = uses_moving_effect(mode, motion)
        return {
            "feature": "transition",
            "transition": preset_id,
            "workflow": "generated-end-frame",
            "needs_end_frame": True,
            "moving_twilight": moving and preset_id == "day-to-night",
            "moving_effect": moving,
            "preview": bool(preview),
            "use_clip_motion": False,
            "custom_prompt": custom,
            "timelapse_motion": normalize_camera_move(motion) or "dolly-forward",
            "season_pair": season_pair,
            "effect_workflow": mode,
        }
    if mode == WORKFLOW_VIDEO_EFFECT:
        return {
            "feature": "transition",
            "transition": preset_id,
            "workflow": "generated-end-frame",
            "needs_end_frame": True,
            "moving_twilight": False,
            "moving_effect": False,
            "preview": False,
            "use_clip_motion": True,
            "custom_prompt": custom,
            "timelapse_motion": "none",
            "season_pair": season_pair,
            "effect_workflow": mode,
        }
    if mode == WORKFLOW_STATIC_EFFECT:
        return {
            "feature": "transition",
            "transition": preset_id,
            "workflow": "generated-end-frame",
            "needs_end_frame": True,
            "moving_twilight": False,
            "moving_effect": False,
            "preview": bool(preview),
            "use_clip_motion": False,
            "custom_prompt": custom,
            "timelapse_motion": "none",
            "season_pair": season_pair,
            "effect_workflow": mode,
        }
    moving = uses_moving_twilight(source, preset_id, motion)
    if not still:
        moving = False
    return {
        "feature": "transition",
        "transition": preset_id,
        "workflow": "generated-end-frame",
        "needs_end_frame": True,
        "moving_twilight": moving and preset_id == "day-to-night",
        "moving_effect": moving,
        "preview": bool(preview),
        "use_clip_motion": (not still) and not moving,
        "custom_prompt": custom,
        "timelapse_motion": normalize_camera_move(motion) if moving else "none",
        "season_pair": season_pair,
        "effect_workflow": mode,
    }
