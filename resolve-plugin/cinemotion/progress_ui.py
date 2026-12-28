"""Styled two-label progress bars for Resolve 21.2 UIManager."""

from __future__ import annotations

PROGRESS_TRACK_WIDTH = 520
PROGRESS_BAR_HEIGHT = 11
FILL_STYLE = (
    "background-color: #e07a2f; min-height: 11px; max-height: 11px; "
    "border: none; border-radius: 2px;"
)
TRACK_STYLE = (
    "background-color: #2b2b2b; min-height: 11px; max-height: 11px; "
    "border: 1px solid #3a3a3a; border-radius: 2px;"
)
REST_STYLE = "background-color: #2b2b2b; min-height: 11px; max-height: 11px; border: none;"


def clamp_progress(value):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        number = 0
    return max(0, min(100, number))


def progress_fill_width(percent, track_width=PROGRESS_TRACK_WIDTH):
    percent = clamp_progress(percent)
    track_width = max(8, int(track_width or PROGRESS_TRACK_WIDTH))
    if percent <= 0:
        return 0
    if percent >= 100:
        return track_width
    return max(1, int(round(track_width * percent / 100.0)))


def progress_status_label(stage, elapsed_seconds=0, percent=0):
    stage_text = str(stage or "Idle").strip() or "Idle"
    elapsed = max(0, int(elapsed_seconds or 0))
    return f"{stage_text}  ·  {elapsed}s  ·  {clamp_progress(percent)}%"


def styled_progress_elements(ui, prefix, track_width=PROGRESS_TRACK_WIDTH):
    return ui.HGroup(
        {
            "ID": f"{prefix}Track",
            "Spacing": 0,
            "Weight": 0,
            "MinimumSize": [track_width, PROGRESS_BAR_HEIGHT],
            "MaximumSize": [track_width, PROGRESS_BAR_HEIGHT],
            "StyleSheet": TRACK_STYLE,
        },
        [
            ui.Label({
                "ID": f"{prefix}Fill",
                "Text": "",
                "Weight": 0,
                "MinimumSize": [0, PROGRESS_BAR_HEIGHT],
                "MaximumSize": [0, PROGRESS_BAR_HEIGHT],
                "StyleSheet": FILL_STYLE,
            }),
            ui.Label({
                "ID": f"{prefix}Rest",
                "Text": "",
                "Weight": 1,
                "MinimumSize": [track_width, PROGRESS_BAR_HEIGHT],
                "StyleSheet": REST_STYLE,
            }),
        ],
    )


def _set_size(widget, width, height=PROGRESS_BAR_HEIGHT):
    if widget is None:
        return
    width = max(0, int(width))
    for attr, value in (
        ("MinimumSize", [width, height]),
        ("MaximumSize", [width, height]),
        ("Width", width),
    ):
        try:
            setattr(widget, attr, value)
        except Exception:
            try:
                widget[attr] = value
            except Exception:
                pass


def apply_styled_progress(items, prefix, percent, status_text=None, track_width=PROGRESS_TRACK_WIDTH):
    percent = clamp_progress(percent)
    fill_width = progress_fill_width(percent, track_width)
    rest_width = max(0, int(track_width) - fill_width)
    getter = items.get if hasattr(items, "get") else lambda key, default=None: items[key] if key in items else default
    fill = getter(f"{prefix}Fill")
    rest = getter(f"{prefix}Rest")
    status = getter(f"{prefix}Status")
    _set_size(fill, fill_width)
    _set_size(rest, rest_width)
    if status is not None and status_text is not None:
        try:
            status.Text = str(status_text)
        except Exception:
            try:
                status["Text"] = str(status_text)
            except Exception:
                pass
    return percent
