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
TAB_LABELS = ("Camera Motion", "AI Effects & Transitions", "Batch Bin")

WORKFLOW_IMAGE_MOVE_EFFECT = "Image → Camera Move → AI Effect"
WORKFLOW_VIDEO_EFFECT = "Video Clip → AI Effect"
WORKFLOW_STATIC_EFFECT = "Static Image → AI Effect"
EFFECT_WORKFLOW_LABELS = (
    WORKFLOW_IMAGE_MOVE_EFFECT,
    WORKFLOW_VIDEO_EFFECT,
    WORKFLOW_STATIC_EFFECT,
)
DEFAULT_EFFECT_WORKFLOW_LABEL = WORKFLOW_IMAGE_MOVE_EFFECT

BATCH_MODE_CAMERA = "Camera Motion"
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


def preview_html(path, width=270):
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
        return text or MOVING_EFFECT_STAGE_LABELS[1]
    if text in {"Generating AI end frame", "Ready for review", "Done", "Idle", "Grabbing frames", ""}:
        return NANO_BANANA_PROGRESS_LABEL
    if "nano banana" in text.lower():
        return NANO_BANANA_PROGRESS_LABEL
    return NANO_BANANA_PROGRESS_LABEL


def image_stage_for_status(task, moving=False):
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
            return MOVING_EFFECT_STAGE_LABELS[stage_number]
        if "stage 1/4" in label or "camera move" in label or "daytime" in label:
            return MOVING_EFFECT_STAGE_LABELS[1]
        if "stage 2/4" in label or "extract" in label:
            return MOVING_EFFECT_STAGE_LABELS[2]
        if "stage 4/4" in label or "final ai effect" in label or "rendering" in label:
            return MOVING_EFFECT_STAGE_LABELS[4]
        if (
            "stage 3/4" in label
            or "end frame" in label
            or "twilight" in label
            or "nano banana" in label
            or "editing" in status
            or (task or {}).get("endFrameProvider")
        ):
            return MOVING_EFFECT_STAGE_LABELS[3]
        return MOVING_EFFECT_STAGE_LABELS[1]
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
            "preview": bool(preview),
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
