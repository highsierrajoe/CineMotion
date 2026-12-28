"""Local prompt templates used when the CineMotion backend is unavailable."""

STABILITY = (
    "Preserve architectural geometry: walls stay planar, verticals stay vertical, "
    "windows and door frames stay rectangular. Furniture and millwork remain rigid. "
    "Keep original lighting, color temperature, and materials. Slow stabilized cinematic motion."
)

CAMERA_MOVES = {
    "dolly-forward": "Slow cinematic dolly push-in toward the main subject on a straight track.",
    "dolly-backward": "Slow cinematic pull-back that reveals the full room and spatial context.",
    "dolly-left": "Slow lateral slider to the left with natural parallax and a level horizon.",
    "dolly-right": "Slow lateral slider to the right with natural parallax and a level horizon.",
    "crane-up": "Slow crane or jib rise revealing ceiling volume without warping architecture.",
    "crane-down": "Slow crane or jib descend toward eye level and furniture faces.",
    "ascending-dolly-push-in": "Slow cinematic ascending dolly push-in. Camera glides forward while simultaneously craning or booming upward, revealing more ceiling and room volume without a tilt-only fake rise.",
    "orbit-clockwise": "Gentle clockwise hero arc of 20 to 35 degrees, not a full 360.",
    "orbit-counter": "Gentle counter-clockwise hero arc of 20 to 35 degrees, not a full 360.",
    "hero-arc-left": "Short cinematic hero arc drifting left around the main subject.",
    "hero-arc-right": "Short cinematic hero arc drifting right around the main subject.",
    "pan-left": "Slow locked-off pan to the left. Camera stays in place. Verticals stay vertical.",
    "pan-right": "Slow locked-off pan to the right. Camera stays in place. Verticals stay vertical.",
    "tilt-up-ceiling": "Slow interior tilt-up from furnishings toward ceiling details. Camera stays in place.",
    "pedestal-up": "Slow pedestal up, rising vertically while keeping the same tilt angle.",
    "foreground-parallax-left": "Slow foreground parallax reveal sliding left past a nearby plant, lamp, or door casing. Camera trucks left so the foreground object drifts rightward across frame.",
    "foreground-parallax-right": "Slow foreground parallax reveal sliding right past a nearby plant, lamp, or door casing. Camera trucks right so the foreground object drifts leftward across frame.",
    "foreground-parallax": "Slow foreground parallax reveal sliding left past a nearby plant, lamp, or door casing. Camera trucks left so the foreground object drifts rightward across frame.",
    "window-reveal": "Slow push toward the windows and outdoor view. Frames and muntins stay true.",
    "aerial-drone-ascend": "Slow aerial drone ascend revealing roof geometry and the lot.",
    "aerial-drone-pullback": "Slow aerial drone pull-back revealing the full home and site.",
    "slider-reveal-kitchen": "Slow slider along the kitchen island revealing cabinetry and depth.",
}

TRANSITIONS = {
    "day-to-night": (
        "Photorealistic day-to-night transition. Sky deepens through sunset into blue hour. "
        "Warm interior and exterior lights turn on. Architecture stays identical."
    ),
    "virtual-staging": (
        "Photorealistic virtual staging transition. The room fills with tasteful luxury furniture "
        "in correct perspective. Architecture stays unchanged."
    ),
    "pond-fill": (
        "Photorealistic dry pond filling with clear water, then gentle ripples and reflections. "
        "Hardscape stays stable."
    ),
    "seasons": (
        "Photorealistic seasonal transition. Foliage, lawn, and sky lighting shift while the house stays identical."
    ),
    "interior-shadow": (
        "Photorealistic interior sunbeam timelapse. Warm afternoon sunlight and architectural shadows "
        "slowly travel across the room. Geometry and furniture stay locked."
    ),
    "weather-sky": (
        "Photorealistic weather and sky transition. Sky and atmosphere shift while the property structure stays identical."
    ),
    "custom": "Seamless photorealistic transition from the start frame to the end frame with locked framing.",
}

EFFECT_PRESETS = (
    ("day-to-night", "Sunset / Twilight Timelapse"),
    ("interior-shadow", "Interior Shadow / Sunbeam Timelapse"),
    ("virtual-staging", "Virtual Staging"),
    ("seasons", "Season Change (Summer → Autumn)"),
    ("seasons", "Season Change (Autumn → Winter)"),
    ("seasons", "Season Change (Winter → Spring)"),
    ("seasons", "Season Change (Spring → Summer)"),
    ("weather-sky", "Weather / Sky Shift"),
    ("pond-fill", "Pond Fill"),
    ("custom", "Custom Prompt"),
)
EFFECT_PRESET_LABELS = tuple(label for _id, label in EFFECT_PRESETS)
EFFECT_PRESET_BY_LABEL = {label: preset_id for preset_id, label in EFFECT_PRESETS}
EFFECT_PRESET_BY_LABEL.update({preset_id: preset_id for preset_id, _label in EFFECT_PRESETS})
EFFECT_PRESET_BY_LABEL.update({
    "Season Change": "seasons",
    "Custom": "custom",
    "season change": "seasons",
    "custom": "custom",
})
DEFAULT_EFFECT_PRESET_LABEL = "Sunset / Twilight Timelapse"

SEASON_PAIRS = {
    "summer-autumn": "Shift from summer to autumn.",
    "autumn-winter": "Shift from autumn to winter.",
    "winter-spring": "Shift from winter to spring.",
    "spring-summer": "Shift from spring to summer.",
    "summer-winter": "Shift from summer to winter.",
    "winter-summer": "Shift from winter to summer.",
    "summer-to-autumn": "Shift from summer to autumn.",
    "autumn-to-winter": "Shift from autumn to winter.",
    "winter-to-spring": "Shift from winter to spring.",
    "spring-to-summer": "Shift from spring to summer.",
}

SEASON_PRESET_PAIRS = {
    "Season Change (Summer → Autumn)": "summer-to-autumn",
    "Season Change (Autumn → Winter)": "autumn-to-winter",
    "Season Change (Winter → Spring)": "winter-to-spring",
    "Season Change (Spring → Summer)": "spring-to-summer",
    "season-summer-autumn": "summer-to-autumn",
    "season-autumn-winter": "autumn-to-winter",
    "season-winter-spring": "winter-to-spring",
    "season-spring-summer": "spring-to-summer",
}

SEASON_PAIR_ALIASES = {
    "summer-to-autumn": "summer-autumn",
    "autumn-to-winter": "autumn-winter",
    "winter-to-spring": "winter-spring",
    "spring-to-summer": "spring-summer",
    "summer-autumn": "summer-autumn",
    "autumn-winter": "autumn-winter",
    "winter-spring": "winter-spring",
    "spring-summer": "spring-summer",
}

TIMELAPSE = (
    "Photorealistic interior sunlit timelapse. Natural window light slowly travels across the room. "
    "Soft-edged shadows glide smoothly over floors, walls, and furniture. "
    "Room geometry and decor remain completely stable. No camera move, no warping, no morphing."
)

END_FRAME_PROMPTS = {
    "day-to-night": "Same camera angle, transformed to twilight with warm window and landscape lights on.",
    "virtual-staging": "Same empty room and camera angle, now tastefully staged as a luxury interior.",
    "pond-fill": "Same pond and camera angle, now filled with clear rippling water.",
    "seasons": "Same property and camera angle in the target season. Change foliage and seasonal light only.",
    "interior-shadow": (
        "Same camera angle, room, furniture, and geometry. Shift the lighting to later afternoon: "
        "realistic warm sunlight and architectural shadows have moved across the floors, walls, and furniture. "
        "Keep every object locked in place."
    ),
    "weather-sky": (
        "Same camera angle and property structure. Shift the sky and weather to dramatic golden hour, "
        "a clear blue sky, or crisp weather. Keep the house, landscaping, and composition identical."
    ),
}

TIMELAPSE_MOTION_OPTIONS = (
    ("dolly-forward", "Dolly Forward"),
    ("orbit-counter", "Orbit Left"),
    ("none", "Static (No Motion)"),
)
TIMELAPSE_MOTION_LABELS = tuple(label for _id, label in TIMELAPSE_MOTION_OPTIONS)
TIMELAPSE_MOTION_BY_LABEL = {label: motion_id for motion_id, label in TIMELAPSE_MOTION_OPTIONS}
TIMELAPSE_MOTION_BY_LABEL.update({motion_id: motion_id for motion_id, _label in TIMELAPSE_MOTION_OPTIONS})
DEFAULT_TIMELAPSE_MOTION_LABEL = "Dolly Forward"
MOVING_TWILIGHT_BACKEND_REQUIRED = (
    "Moving twilight timelapse requires the CineMotion backend. "
    "Set CINEMOTION_API_URL, or choose Static (No Motion) to use direct Kling mode."
)


NEGATIVE_PROMPT = (
    "warped walls, bent vertical lines, melting architecture, morphing furniture, "
    "fisheye distortion, handheld shake, jump cuts, invented rooms, flickering geometry"
)

MOVE_CONTROLS = {
    "dolly-forward": {"type": "simple", "config": {"zoom": 4}},
    "dolly-backward": {"type": "simple", "config": {"zoom": -4}},
    "dolly-left": {"type": "simple", "config": {"horizontal": -4}},
    "dolly-right": {"type": "simple", "config": {"horizontal": 4}},
    "crane-up": {"type": "simple", "config": {"vertical": 4}},
    "crane-down": {"type": "simple", "config": {"vertical": -4}},
    "ascending-dolly-push-in": {"type": "forward_up"},
    "pedestal-up": {"type": "simple", "config": {"vertical": 3}},
    "tilt-up-ceiling": {"type": "simple", "config": {"tilt": 3}},
    "pan-left": {"type": "simple", "config": {"pan": -4}},
    "pan-right": {"type": "simple", "config": {"pan": 4}},
    "aerial-drone-ascend": {"type": "simple", "config": {"vertical": 5}},
    "aerial-drone-pullback": {"type": "down_back"},
    "window-reveal": {"type": "simple", "config": {"zoom": 3}},
    "foreground-parallax-left": {"type": "simple", "config": {"horizontal": -3}},
    "foreground-parallax-right": {"type": "simple", "config": {"horizontal": 3}},
    "foreground-parallax": {"type": "simple", "config": {"horizontal": -3}},
    "slider-reveal-kitchen": {"type": "simple", "config": {"horizontal": 3}},
    "hero-arc-left": {"type": "left_turn_forward"},
    "hero-arc-right": {"type": "right_turn_forward"},
}


LISTED_CAMERA_MOVES = tuple(
    move_id for move_id in CAMERA_MOVES if move_id != "foreground-parallax"
)


def camera_prompt(movement, duration=3):
    move = CAMERA_MOVES.get(movement, CAMERA_MOVES["dolly-forward"])
    return (
        f"{move} {STABILITY} Duration {duration} seconds, 24fps cinematic real-estate look. "
        f"Avoid: {NEGATIVE_PROMPT}."
    )


def normalize_effect_preset(value):
    raw = str(value or "").strip()
    if not raw:
        return "day-to-night"
    mapped = EFFECT_PRESET_BY_LABEL.get(raw) or EFFECT_PRESET_BY_LABEL.get(raw.lower())
    if mapped:
        return mapped
    lowered = raw.lower().replace("_", "-")
    if lowered.startswith("season change"):
        return "seasons"
    if lowered in {"custom prompt", "custom"}:
        return "custom"
    return lowered if lowered in TRANSITIONS else "day-to-night"


def season_pair_for_preset(value, fallback="summer-autumn"):
    raw = str(value or "").strip()
    if raw in SEASON_PRESET_PAIRS:
        return SEASON_PRESET_PAIRS[raw]
    lowered = raw.lower()
    if lowered in SEASON_PRESET_PAIRS:
        return SEASON_PRESET_PAIRS[lowered]
    if raw in SEASON_PAIRS:
        return raw
    if lowered in SEASON_PAIRS:
        return lowered
    return fallback


def normalize_season_pair(value, fallback="summer-autumn"):
    raw = str(value or "").strip().lower()
    if not raw:
        return fallback
    return SEASON_PAIR_ALIASES.get(raw) or (raw if raw in SEASON_PAIRS else fallback)


def transition_prompt(transition, duration=3, season_pair="summer-autumn", custom="", has_end_frame=False):
    prompt = TRANSITIONS.get(transition, TRANSITIONS["custom"])
    if transition == "seasons":
        prompt = f"{prompt} {SEASON_PAIRS.get(season_pair, SEASON_PAIRS['summer-autumn'])}"
    custom = str(custom or "").strip()
    if transition == "custom" and custom:
        prompt = custom
    elif custom:
        prompt = f"{prompt} {custom}".strip()
    if has_end_frame:
        prompt = f"{prompt} Begin exactly on the start frame and finish exactly on the end frame."
    return f"{prompt} Duration {duration} seconds."


def timelapse_prompt(duration=3):
    return f"{TIMELAPSE} Duration {duration} seconds."


def normalize_timelapse_motion(value):
    raw = str(value or "").strip()
    if not raw:
        return "none"
    mapped = TIMELAPSE_MOTION_BY_LABEL.get(raw) or TIMELAPSE_MOTION_BY_LABEL.get(raw.lower())
    if mapped:
        return mapped
    lowered = raw.lower().replace("_", "-")
    if lowered in {"none", "static", "static (no motion)", "static-no-motion"}:
        return "none"
    if lowered in {"dolly-forward", "dolly forward"}:
        return "dolly-forward"
    if lowered in {"orbit-counter", "orbit-left", "orbit left"}:
        return "orbit-counter"
    return normalize_camera_move(raw)


def normalize_camera_move(value):
    raw = str(value or "").strip()
    if not raw:
        return "none"
    lowered = raw.lower().replace("_", "-").replace(" ", "-")
    if lowered in {"none", "static", "static-(no-motion)", "static-no-motion"}:
        return "none"
    if lowered in {"orbit-left"}:
        return "orbit-counter"
    if lowered == "foreground-parallax":
        return "foreground-parallax-left"
    if lowered in CAMERA_MOVES:
        return lowered
    return None


def is_moving_effect(feature, transition, timelapse_motion, has_end_frame=False):
    motion = normalize_camera_move(timelapse_motion)
    return (
        feature == "transition"
        and motion not in {None, "", "none"}
        and not has_end_frame
    )


def is_moving_twilight(feature, transition, timelapse_motion, has_end_frame=False):
    return (
        is_moving_effect(feature, transition, timelapse_motion, has_end_frame)
        and transition == "day-to-night"
    )


def end_frame_prompt(transition, season_pair="summer-autumn", custom=""):
    custom = str(custom or "").strip()
    if transition == "custom":
        return custom
    prompt = END_FRAME_PROMPTS.get(transition, "")
    if transition == "seasons":
        prompt = f"{prompt} {SEASON_PAIRS.get(season_pair, '')}".strip()
    if custom:
        prompt = f"{prompt} {custom}".strip()
    return prompt


def build_prompt(feature, duration=3, movement="dolly-forward", transition="day-to-night",
                 season_pair="summer-autumn", custom="", has_end_frame=False):
    if feature == "transition":
        return transition_prompt(transition, duration, season_pair, custom, has_end_frame)
    if feature == "timelapse":
        return timelapse_prompt(duration)
    return camera_prompt(movement, duration)
