"""UIManager window for the CineMotion Resolve plugin."""

from __future__ import annotations

import builtins
import getpass
import importlib.machinery
import importlib.util
import os
import queue
import sys
import threading
import time
import traceback

from .batch import (
    batch_progress_label,
    collect_batch_stills,
    collect_batch_videos,
    failed_items,
    run_batch,
    summarize_results,
)
from .client import BackendOfflineError, CineMotionClient
from .kling import (
    GenerationCancelled,
    clamp_duration,
    duration_bounds,
    duration_label,
    raise_if_stopped,
)
from .media import allocate_clip_path, allocate_unique_path
from .prefs import load_prefs, save_prefs
from .progress_ui import (
    PROGRESS_TRACK_WIDTH,
    apply_styled_progress,
    progress_fill_width,
    progress_status_label as styled_progress_status_label,
    styled_progress_elements,
)
from .prompts import (
    DEFAULT_EFFECT_PRESET_LABEL,
    EFFECT_PRESET_LABELS,
    LISTED_CAMERA_MOVES,
    normalize_camera_move,
    normalize_effect_preset,
    season_pair_for_preset,
)
from .ramp_panel import (
    RAMP_LIST_PLACEHOLDER,
    RAMP_PLACEHOLDER,
    RampPanel,
    format_frames,
    parse_frames,
    settings_from_values,
)
from .resolve_bridge import (
    ResolveBridge,
    ResolveBridgeError,
    duration_seconds_from_frames,
    unique_frame_path,
)
from .workflow import (
    BATCH_MODE_CAMERA,
    BATCH_MODE_IMAGE_MOVE,
    BATCH_MODE_LABELS,
    BATCH_MODE_STATIC,
    BATCH_MODE_VIDEO,
    DEFAULT_EFFECT_WORKFLOW_LABEL,
    EFFECT_WORKFLOW_LABELS,
    TAB_BATCH,
    TAB_CAMERA,
    TAB_EFFECTS,
    TAB_LABELS,
    TAB_RAMPS,
    WORKFLOW_IMAGE_MOVE_EFFECT,
    WORKFLOW_STATIC_EFFECT,
    WORKFLOW_VIDEO_EFFECT,
    apply_progress_task,
    camera_motion_enabled,
    image_progress_for_stage,
    image_progress_heading,
    image_stage_for_status,
    moving_effect_stage_label,
    new_run_progress_tracker,
    normalize_effect_workflow,
    plan_generation,
    preview_available,
    preview_html,
    source_is_still,
    source_is_timeline,
    thumbnail_html,
    video_progress_for_stage,
    video_stage_for_status,
)

APPEND_TO_TIMELINE_DEFAULT = True
PROGRESS_BAR_WIDTH = 28
PROGRESS_KIND_NATIVE = "native"
PROGRESS_KIND_LABEL = "label"
DURATION_KIND_LINE = "line"
DURATION_KIND_COMBO = "combo"
DEFAULT_DURATION_MODEL = "kling-4.0"
PLACEHOLDER_PROGRESS_VALUES = {0, 50}
GENERATION_CONTROL_IDS = (
    "Grab",
    "Generate",
    "Feature",
    "Move",
    "Transition",
    "TimelapseMotion",
    "Season",
    "Source",
    "Workflow",
    "Duration",
    "Resolution",
    "Mode",
    "Model",
    "Append",
)

MACOS_SCRIPTING_MODULES = (
    "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules"
)
MACOS_FUSIONSCRIPT = (
    "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"
)


def _scripting_module_dirs():
    dirs = [
        MACOS_SCRIPTING_MODULES,
        os.path.join(
            os.path.expanduser("~"),
            "Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules",
        ),
        os.path.join(
            os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
            "Blackmagic Design",
            "DaVinci Resolve",
            "Support",
            "Developer",
            "Scripting",
            "Modules",
        ),
        "/opt/resolve/Developer/Scripting/Modules",
        "/home/resolve/Developer/Scripting/Modules",
    ]
    resolve_api = os.environ.get("RESOLVE_SCRIPT_API")
    if resolve_api:
        dirs.append(os.path.join(resolve_api, "Modules"))
    return dirs


def _ensure_scripting_modules_on_path():
    for directory in _scripting_module_dirs():
        if directory and os.path.isdir(directory) and directory not in sys.path:
            sys.path.insert(0, directory)


def _fusionscript_lib_paths():
    return [
        MACOS_FUSIONSCRIPT,
        r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll",
        "/opt/resolve/libs/Fusion/fusionscript.so",
    ]


def _module_has_scripting(module):
    return module is not None and (
        callable(getattr(module, "scriptapp", None)) or callable(getattr(module, "UIDispatcher", None))
    )


def _load_fusionscript_extension():
    for path in _fusionscript_lib_paths():
        if not path or not os.path.isfile(path):
            continue
        try:
            loader = importlib.machinery.ExtensionFileLoader("fusionscript", path)
            spec = importlib.util.spec_from_loader("fusionscript", loader)
            if spec is None:
                continue
            module = importlib.util.module_from_spec(spec)
            loader.exec_module(module)
            sys.modules["fusionscript"] = module
            return module
        except Exception:
            continue
    return None


def _load_script_module(bmd=None):
    """Return a Resolve/Fusion scripting module from injected or local sources."""
    if bmd is not None and callable(getattr(bmd, "scriptapp", None)):
        return bmd
    try:
        import fusionscript
        if _module_has_scripting(fusionscript):
            return fusionscript
    except Exception:
        pass
    try:
        _ensure_scripting_modules_on_path()
        import DaVinciResolveScript as dvr
        if _module_has_scripting(dvr):
            return dvr
    except Exception:
        pass
    loaded = _load_fusionscript_extension()
    if _module_has_scripting(loaded):
        return loaded
    if _module_has_scripting(bmd):
        return bmd
    return None


def _looks_like_resolve(obj):
    return obj is not None and callable(getattr(obj, "GetProjectManager", None))


def _looks_like_fusion(obj):
    return obj is not None and getattr(obj, "UIManager", None) is not None


def _scriptapp(module, name, host=None):
    getter = getattr(module, "scriptapp", None) if module is not None else None
    if not callable(getter):
        return None
    try:
        if host is None:
            return getter(name)
        return getter(name, host)
    except Exception:
        return None


def _current_username():
    try:
        username = getpass.getuser()
    except Exception:
        username = None
    if username:
        return str(username)
    return str(os.environ.get("USER") or os.environ.get("USERNAME") or "")


def _pinghosts_entries(module):
    ping = getattr(module, "pinghosts", None) if module is not None else None
    if not callable(ping):
        return []
    try:
        discovered = ping()
    except Exception:
        return []
    if not discovered:
        return []
    if isinstance(discovered, dict):
        values = discovered.values()
    elif isinstance(discovered, (list, tuple)):
        values = discovered
    else:
        try:
            values = list(discovered)
        except Exception:
            return []
    return [entry for entry in values if isinstance(entry, dict)]


def _hosts_contains(entry, name):
    hosts = entry.get("Hosts") if isinstance(entry, dict) else None
    if hosts is None:
        return False
    if isinstance(hosts, dict):
        candidates = list(hosts.values()) + list(hosts.keys())
    elif isinstance(hosts, (list, tuple, set)):
        candidates = list(hosts)
    else:
        candidates = [hosts]
    return any(str(candidate) == str(name) for candidate in candidates)


def _pinghosts_candidates(module, name):
    entries = _pinghosts_entries(module)
    username = _current_username()

    def sort_key(item):
        index, entry = item
        hosts_rank = 0 if _hosts_contains(entry, name) else 1
        user_rank = 0 if username and str(entry.get("UserName") or "") == username else 1
        return (hosts_rank, user_rank, index)

    candidates = []
    seen = set()
    for _, entry in sorted(enumerate(entries), key=sort_key):
        host = entry.get("IP") or entry.get("HostName")
        if not host:
            continue
        host = str(host)
        if host in seen:
            continue
        seen.add(host)
        candidates.append(host)
    return candidates


def _scriptapp_with_pinghosts(module, name):
    """Connect to a Resolve/Fusion app, falling back to pinghosts() host discovery."""
    found = _scriptapp(module, name)
    if found:
        return found
    if module is None or not callable(getattr(module, "pinghosts", None)):
        return None
    for host in _pinghosts_candidates(module, name):
        found = _scriptapp(module, name, host)
        if found:
            return found
    return None


def _builtin_injected(name):
    return getattr(builtins, name, None)


def _get_resolve(resolve=None, app=None, bmd=None):
    if resolve is not None:
        return resolve
    if _looks_like_resolve(app):
        return app
    builtin_resolve = _builtin_injected("resolve")
    if builtin_resolve is not None:
        return builtin_resolve
    builtin_app = _builtin_injected("app")
    if _looks_like_resolve(builtin_app):
        return builtin_app
    found = _scriptapp_with_pinghosts(bmd, "Resolve")
    if found:
        return found
    builtin_bmd = bmd if bmd is not None else _builtin_injected("bmd")
    found = _scriptapp_with_pinghosts(builtin_bmd, "Resolve")
    if found:
        return found
    found = _scriptapp_with_pinghosts(_load_script_module(builtin_bmd), "Resolve")
    if found:
        return found
    return globals().get("resolve") or _builtin_injected("resolve")


def _fusion_from_resolve(resolve):
    getter = getattr(resolve, "Fusion", None) if resolve is not None else None
    if not callable(getter):
        return None
    try:
        found = getter()
    except Exception:
        return None
    return found or None


def _get_fusion(fusion=None, fu=None, app=None, bmd=None, resolve=None):
    if fusion is not None:
        return fusion
    if fu is not None:
        return fu
    if _looks_like_fusion(app) and not _looks_like_resolve(app):
        return app
    found = _fusion_from_resolve(resolve)
    if found:
        return found
    builtin_fusion = _builtin_injected("fusion")
    if builtin_fusion is not None:
        return builtin_fusion
    builtin_fu = _builtin_injected("fu")
    if builtin_fu is not None:
        return builtin_fu
    builtin_app = _builtin_injected("app")
    if _looks_like_fusion(builtin_app) and not _looks_like_resolve(builtin_app):
        return builtin_app
    found = _scriptapp_with_pinghosts(bmd, "Fusion")
    if found:
        return found
    builtin_bmd = bmd if bmd is not None else _builtin_injected("bmd")
    found = _scriptapp_with_pinghosts(builtin_bmd, "Fusion")
    if found:
        return found
    found = _scriptapp_with_pinghosts(_load_script_module(builtin_bmd), "Fusion")
    if found:
        return found
    return globals().get("fusion") or globals().get("fu") or _builtin_injected("fusion") or _builtin_injected("fu")


def _get_bmd(bmd=None):
    if bmd is not None:
        return bmd
    found = globals().get("bmd")
    if found is not None:
        return found
    return _builtin_injected("bmd")


def _dispatcher(ui, bmd=None):
    bmd_mod = _get_bmd(bmd)
    factory = getattr(bmd_mod, "UIDispatcher", None) if bmd_mod is not None else None
    if callable(factory):
        return factory(ui)
    module = _load_script_module(bmd_mod)
    factory = getattr(module, "UIDispatcher", None) if module is not None else None
    if not callable(factory):
        raise ResolveBridgeError("Could not create a Fusion UI dispatcher")
    return factory(ui)



APPEND_TO_TIMELINE_DEFAULT = True
PROGRESS_BAR_WIDTH = 28
PROGRESS_KIND_NATIVE = "native"
PROGRESS_KIND_LABEL = "label"
PROGRESS_KIND_STYLED = "styled"
DURATION_KIND_LINE = "line"
DURATION_KIND_COMBO = "combo"
DEFAULT_DURATION_MODEL = "kling-4.0"
PLACEHOLDER_PROGRESS_VALUES = {0, 50}
PREVIEW_DEFAULT = False
# Window heights that fit the review section, without and with its two images.
PREVIEW_WINDOW_HEIGHT = 890
REVIEW_WINDOW_HEIGHT = 940
WINDOW_GEOMETRY = [120, 60, 820, 780]
WINDOW_MIN_SIZE = [780, 700]
DURATION_SUFFIX = ""
DURATION_LINE_MIN_SIZE = [52, 28]
DURATION_LINE_MAX_SIZE = [58, 32]
DURATION_SPIN_MIN_SIZE = DURATION_LINE_MIN_SIZE
DURATION_SPIN_MAX_SIZE = DURATION_LINE_MAX_SIZE
CAMERA_MOVE_COMBO_MIN_SIZE = [220, 28]
CAMERA_MOVE_COMBO_MAX_SIZE = [248, 32]
# Room for three lines: a long file name wraps when the window is narrow.
SOURCE_SUMMARY_MIN_SIZE = [0, 54]
PLAIN_LABEL_STYLESHEET = "background: transparent; border: none; padding: 0; color: #ececec;"
DIM_LABEL_STYLESHEET = "background: transparent; border: none; padding: 0; color: #666666;"
SECTION_LABEL_STYLESHEET = (
    "background: transparent; border: none; padding: 0; "
    "color: #e07a2f; font-weight: 600; letter-spacing: 0.4px;"
)
DURATION_LINE_STYLESHEET = """
QLineEdit {
  background-color: #2a2a2a; color: #f2f2f2; border: 1px solid #3d3d3d;
  border-radius: 3px; padding: 2px 6px; min-width: 52px; max-width: 58px;
}
"""
WINDOW_STYLESHEET = """
QWidget { background-color: #1b1b1b; color: #ececec; font-size: 12px; }
QLabel { background: transparent; border: none; padding: 0; color: #ececec; }
QComboBox, QLineEdit, QTextEdit {
  background-color: #2a2a2a; color: #f2f2f2; border: 1px solid #3d3d3d;
  border-radius: 3px; padding: 3px 6px;
}
QComboBox:disabled, QLineEdit:disabled, QTextEdit:disabled {
  background-color: #1e1e1e; color: #666666; border-color: #2b2b2b;
}
QPushButton {
  background-color: #333333; color: #f2f2f2; border: 1px solid #4a4a4a;
  border-radius: 3px; padding: 5px 10px;
}
QPushButton:hover { border-color: #e07a2f; }
QPushButton:disabled { background-color: #222222; color: #666666; border-color: #2e2e2e; }
QLabel:disabled { color: #666666; }
QCheckBox { color: #ececec; background: transparent; border: none; }
QCheckBox:disabled { color: #666666; }
QTabBar::tab {
  background: #252525; color: #cfcfcf; padding: 6px 12px; border: 1px solid #3a3a3a;
}
QTabBar::tab:selected { background: #2f2f2f; color: #ffffff; border-bottom: 2px solid #e07a2f; }
"""
CARD_STYLESHEET = """
QWidget {
  background-color: #242424; border: 1px solid #3a3a3a; border-radius: 6px; padding: 8px;
}
QLabel {
  background: transparent; border: none; padding: 0; color: #ececec;
}
QPushButton {
  background-color: #333333; color: #f2f2f2; border: 1px solid #4a4a4a;
  border-radius: 3px; padding: 5px 10px;
}
QPushButton:disabled { background-color: #222222; color: #666666; border-color: #2e2e2e; }
QLabel:disabled { color: #666666; }
"""
ACCENT_BUTTON = """
QPushButton { background-color: #e07a2f; color: #1b1b1b; font-weight: 600; border: 1px solid #e07a2f; }
QPushButton:disabled { background-color: #222222; color: #666666; border-color: #2e2e2e; }
"""
IMAGE_SOURCE_PLACEHOLDER = "Select a photo in Media Pool and click Refresh, or click Browse..."
CAMERA_SOURCE_PLACEHOLDER = "Select a photo or source clip in the Media Pool and click Refresh, or click Browse..."
VIDEO_SOURCE_PLACEHOLDER = "Mark I / O on a video clip in the Source Viewer (or Timeline) and click Refresh."
CAMERA_THUMB_WIDTH = 180
CAMERA_THUMB_HEIGHT = 101
IMAGE_FILE_FILTER = "Images (*.jpg *.jpeg *.png *.tif *.tiff *.webp *.heic)"
STILL_FILE_TYPES = (
    ("JPEG", "*.jpg *.jpeg"),
    ("PNG", "*.png"),
    ("TIFF", "*.tif *.tiff"),
    ("WebP", "*.webp"),
    ("HEIC", "*.heic"),
    ("All photos", "*.jpg *.jpeg *.png *.tif *.tiff *.webp *.heic"),
)
GENERATION_CONTROL_IDS = (
    "RefreshSource",
    "EffectsRefreshSource",
    "BrowseSource",
    "EffectsBrowseSource",
    "Generate",
    "EffectsGenerate",
    "Move",
    "EffectsMove",
    "EffectsWorkflow",
    "EffectPreset",
    "CustomPrompt",
    "PreviewCheck",
    "Duration",
    "EffectsDuration",
    "BatchDuration",
    "Resolution",
    "Mode",
    "Model",
    "Append",
    "BatchBin",
    "BatchRefresh",
    "BatchMode",
    "BatchMove",
    "BatchEffect",
    "BatchPrompt",
    "BatchResolution",
    "BatchOutputBin",
    "BatchGenerate",
    "RetryFailed",
    "ApprovePreview",
    "RegeneratePreview",
    "CancelPreview",
)

def append_checkbox_attrs():
    return {
        "ID": "Append",
        "Text": "Append generated clip to the active timeline",
        "Checked": APPEND_TO_TIMELINE_DEFAULT,
        "Weight": 0,
    }


def _item(items, widget_id):
    if items is None:
        return None
    getter = getattr(items, "get", None)
    if callable(getter):
        try:
            found = getter(widget_id)
            if found is not None:
                return found
        except Exception:
            pass
    try:
        return items[widget_id]
    except Exception:
        return None


def set_widget_enabled(widget, enabled):
    if widget is None:
        return
    try:
        widget.Enabled = bool(enabled)
        return
    except Exception:
        pass
    try:
        widget["Enabled"] = bool(enabled)
    except Exception:
        pass


def set_widget_stylesheet(widget, stylesheet):
    if widget is None:
        return False
    try:
        widget.StyleSheet = stylesheet
        return True
    except Exception:
        try:
            widget["StyleSheet"] = stylesheet
            return True
        except Exception:
            return False


def camera_move_label_stylesheet(enabled):
    return PLAIN_LABEL_STYLESHEET if enabled else DIM_LABEL_STYLESHEET


def apply_camera_move_enabled(items, combo_id, label_id, enabled):
    enabled = bool(enabled)
    set_widget_enabled(_item(items, combo_id), enabled)
    set_widget_enabled(_item(items, label_id), enabled)
    set_widget_stylesheet(_item(items, label_id), camera_move_label_stylesheet(enabled))
    return enabled


def set_widget_hidden(widget, hidden):
    if widget is None:
        return
    hidden = bool(hidden)
    applied = False
    for attr, value in (("Hidden", hidden), ("Visible", not hidden)):
        try:
            setattr(widget, attr, value)
            applied = True
            continue
        except Exception:
            try:
                widget[attr] = value
                applied = True
            except Exception:
                continue
    return applied


def tab_bar_label(label):
    """Escape Qt mnemonic ampersands so TabBar shows a literal '&'."""
    return str(label).replace("&", "&&")


def window_creation_attrs():
    return {
        "ID": "CineMotionWin",
        "WindowTitle": "CineMotion for Resolve",
        "Geometry": list(WINDOW_GEOMETRY),
        "MinimumSize": list(WINDOW_MIN_SIZE),
        "StyleSheet": WINDOW_STYLESHEET,
    }


def apply_window_layout(window, width=None, height=None):
    """Force Resolve 21.2 macOS to honor the intended window size after Show()."""
    if window is None:
        return False
    width = int(width or WINDOW_GEOMETRY[2])
    height = int(height or WINDOW_GEOMETRY[3])
    applied = False
    for attr, value in (
        ("MinimumSize", list(WINDOW_MIN_SIZE)),
        ("Geometry", [WINDOW_GEOMETRY[0], WINDOW_GEOMETRY[1], width, height]),
    ):
        try:
            setattr(window, attr, value)
            applied = True
        except Exception:
            try:
                window[attr] = value
                applied = True
            except Exception:
                pass
    resize = getattr(window, "Resize", None)
    if callable(resize):
        try:
            resize([width, height])
            applied = True
        except Exception:
            try:
                resize(width, height)
                applied = True
            except Exception:
                pass
    recalc = getattr(window, "RecalcLayout", None)
    if callable(recalc):
        try:
            recalc()
            applied = True
        except Exception:
            pass
    return applied


def resize_window_height(window, height, grow_only=False):
    """Change only the height; returns the height it had, or None if unknown."""
    try:
        geometry = window.GetGeometry()
        values = list(geometry.values()) if hasattr(geometry, "values") else list(geometry)
        width, before = int(values[2]), int(values[3])
        if before != int(height) and not (grow_only and before > int(height)):
            window.Resize([width, int(height)])
        return before
    except Exception:
        return None


def set_generation_controls(items, running):
    """Disable generation inputs while a run is active; Stop is enabled only then."""
    for widget_id in GENERATION_CONTROL_IDS:
        set_widget_enabled(_item(items, widget_id), not running)
    set_widget_enabled(_item(items, "Stop"), running)
    set_widget_enabled(_item(items, "EffectsStop"), running)
    set_widget_enabled(_item(items, "BatchCancel"), running)
    set_widget_enabled(_item(items, "Close"), True)
    set_widget_enabled(_item(items, "EffectsClose"), True)
    set_widget_enabled(_item(items, "BatchClose"), True)


def scroll_log_to_bottom(log_widget):
    """Keep the newest Fusion TextEdit line visible after a log append."""
    if log_widget is None:
        return False
    moved = False
    move_cursor = getattr(log_widget, "MoveCursor", None)
    if callable(move_cursor):
        for args in (("End", "MoveAnchor"), ("End",)):
            try:
                move_cursor(*args)
                moved = True
                break
            except Exception:
                continue
    if not moved:
        try:
            text = getattr(log_widget, "PlainText", "") or ""
            log_widget.CursorPosition = len(str(text))
            moved = True
        except Exception:
            pass
        if not moved:
            try:
                end = getattr(log_widget, "End", None)
                if callable(end):
                    end(False)
                    moved = True
            except Exception:
                pass
    ensure = getattr(log_widget, "EnsureCursorVisible", None)
    if callable(ensure):
        try:
            ensure()
            moved = True
        except Exception:
            pass
    return moved


def append_log_line(log_widget, message):
    """Append a log line and scroll the Fusion TextEdit to the newest entry."""
    text = str(message)
    appended = False
    append = getattr(log_widget, "Append", None)
    if callable(append):
        try:
            append(text)
            appended = True
        except Exception:
            appended = False
    if not appended:
        current = getattr(log_widget, "PlainText", None) or ""
        log_widget.PlainText = (str(current) + "\n" + text).strip()
    scroll_log_to_bottom(log_widget)
    return getattr(log_widget, "PlainText", text)


def clamp_progress(value):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        number = 0
    return max(0, min(100, number))


def progress_bar_text(percent, width=PROGRESS_BAR_WIDTH):
    percent = clamp_progress(percent)
    width = max(8, int(width or PROGRESS_BAR_WIDTH))
    filled = int(round(width * percent / 100.0))
    filled = max(0, min(width, filled))
    return ("█" * filled) + ("░" * (width - filled))


def progress_status_label(stage, elapsed_seconds=0, percent=0):
    return styled_progress_status_label(stage, elapsed_seconds, percent)


def _parse_progress_value(raw):
    if raw in (None, ""):
        return None
    try:
        return int(round(float(raw)))
    except (TypeError, ValueError):
        return None


def estimate_display_progress(task, started_at, last_percent=0, now=None):
    """Turn poll payloads into a smooth 0-100 display value.

    Kling often reports a constant placeholder of 50 while a job is processing,
    so elapsed time fills in the bar until a real completion value arrives.
    """
    now = time.time() if now is None else now
    status = str((task or {}).get("status") or "").strip().lower()
    if status in {"completed", "succeed", "succeeded"}:
        return 100
    elapsed = max(0.0, float(now) - float(started_at or now))
    timed = int(min(92, 8 + elapsed * 1.25))
    reported = _parse_progress_value((task or {}).get("progress") if task else None)
    if reported is not None and reported >= 100:
        return 100
    pipeline_progress = bool((task or {}).get("stageLabel") or (task or {}).get("stage") or (task or {}).get("pipeline"))
    if reported is not None and (pipeline_progress or reported not in PLACEHOLDER_PROGRESS_VALUES):
        value = max(timed, reported) if not pipeline_progress else reported
    else:
        value = timed
    return max(clamp_progress(last_percent), min(99, int(value)))


def native_progress_bar_available(ui):
    return callable(getattr(ui, "ProgressBar", None))


def native_duration_line_available(ui):
    return callable(getattr(ui, "LineEdit", None))


def native_duration_spin_available(ui):
    return False


def duration_widget_candidates(ui):
    kinds = []
    if native_duration_line_available(ui):
        kinds.append(DURATION_KIND_LINE)
    kinds.append(DURATION_KIND_COMBO)
    return kinds


def duration_field_label(model=DEFAULT_DURATION_MODEL):
    return f"Duration ({duration_label(model)})"


def duration_combo_items(model=DEFAULT_DURATION_MODEL):
    return [str(value) for value in duration_bounds(model)["allowed"]]


def duration_line_attrs(model=DEFAULT_DURATION_MODEL, widget_id="Duration"):
    bounds = duration_bounds(model)
    return {
        "ID": widget_id,
        "Text": str(bounds["default"]),
        "PlaceholderText": str(bounds["default"]),
        "Alignment": {"AlignHCenter": True, "AlignVCenter": True},
        "MinimumSize": list(DURATION_LINE_MIN_SIZE),
        "MaximumSize": list(DURATION_LINE_MAX_SIZE),
        "StyleSheet": DURATION_LINE_STYLESHEET,
        "Events": {"EditingFinished": True, "ReturnPressed": True},
        "Weight": 0,
    }


def duration_spin_attrs(model=DEFAULT_DURATION_MODEL, widget_id="Duration"):
    """Compatibility alias: Duration now uses a compact LineEdit."""
    return duration_line_attrs(model, widget_id)


def _duration_widget_element(ui, kind, model=DEFAULT_DURATION_MODEL, widget_id="Duration"):
    if kind == DURATION_KIND_LINE:
        factory = getattr(ui, "LineEdit", None)
        if not callable(factory):
            raise RuntimeError("Fusion UIManager LineEdit is unavailable")
        return factory(duration_line_attrs(model, widget_id))
    return ui.ComboBox({"ID": widget_id, "Weight": 0.2})


def _widget_text_value(widget):
    if widget is None:
        return ""
    for attr in ("Text", "CurrentText"):
        value = getattr(widget, attr, None)
        if value not in (None, ""):
            return str(value)
    try:
        value = widget["Text"]
        if value not in (None, ""):
            return str(value)
    except Exception:
        pass
    return ""


def read_duration_widget(widget, model=DEFAULT_DURATION_MODEL):
    if widget is None:
        return duration_bounds(model)["default"]
    combo_like = hasattr(widget, "AddItems") or getattr(widget, "kind", None) == "ComboBox"
    if combo_like:
        text = getattr(widget, "CurrentText", None)
        if text not in (None, ""):
            return clamp_duration(text, model)
    text = _widget_text_value(widget)
    if text:
        return clamp_duration(text, model)
    value = getattr(widget, "Value", None)
    if value not in (None, ""):
        try:
            return clamp_duration(int(value), model)
        except (TypeError, ValueError):
            pass
    return duration_bounds(model)["default"]


def _write_duration_text(widget, value):
    text = str(int(value))
    try:
        widget.Text = text
        return True
    except Exception:
        try:
            widget["Text"] = text
            return True
        except Exception:
            return False


def configure_duration_widget(items, model, kind=DURATION_KIND_LINE, widget_id="Duration", label_id="DurationLabel"):
    bounds = duration_bounds(model)
    widget = _item(items, widget_id)
    label = _item(items, label_id)
    set_widget_text(label, duration_field_label(model))
    if widget is None:
        return bounds["default"]
    current = read_duration_widget(widget, model)
    clamped = clamp_duration(current, model)
    if kind == DURATION_KIND_COMBO or native_duration_combo_widget(widget):
        try:
            widget.Clear()
        except Exception:
            pass
        try:
            widget.AddItems(duration_combo_items(model))
            widget.CurrentText = str(clamped)
        except Exception:
            pass
        return clamped
    _write_duration_text(widget, clamped)
    try:
        widget.MinimumSize = list(DURATION_LINE_MIN_SIZE)
        widget.MaximumSize = list(DURATION_LINE_MAX_SIZE)
    except Exception:
        pass
    return clamped


def set_duration_value(items, widget_id, value, model=DEFAULT_DURATION_MODEL, kind=DURATION_KIND_LINE):
    widget = _item(items, widget_id)
    clamped = clamp_duration(value, model)
    if widget is None:
        return clamped
    if kind == DURATION_KIND_COMBO or native_duration_combo_widget(widget):
        try:
            widget.CurrentText = str(clamped)
        except Exception:
            pass
        return clamped
    _write_duration_text(widget, clamped)
    return clamped


def native_duration_combo_widget(widget):
    if widget is None:
        return False
    kind = getattr(widget, "kind", None)
    if kind == "ComboBox" or hasattr(widget, "AddItems"):
        return True
    return False


def native_duration_spin_available_widget(widget):
    return False


def progress_widget_candidates(ui):
    return [PROGRESS_KIND_STYLED]


def _progress_bar_element(ui, kind, prefix="Video"):
    return styled_progress_elements(ui, prefix)


def set_widget_text(widget, text):
    if widget is None:
        return
    try:
        widget.Text = str(text)
        return
    except Exception:
        pass
    try:
        widget["Text"] = str(text)
    except Exception:
        pass


def set_text_edit(widget, text):
    """Fusion TextEdit shows PlainText; other widgets use Text."""
    if widget is None:
        return
    try:
        widget.PlainText = str(text)
    except Exception:
        set_widget_text(widget, text)


def set_widget_value(widget, value):
    if widget is None:
        return
    number = clamp_progress(value)
    try:
        widget.Value = number
        return
    except Exception:
        pass
    try:
        widget["Value"] = number
    except Exception:
        pass


def apply_progress(items, kind, percent, status_text, prefix="Video"):
    percent = clamp_progress(percent)
    apply_styled_progress(items, prefix, percent, status_text)
    # Keep legacy Progress widgets in tests that still look them up.
    set_widget_text(_item(items, "ProgressStatus"), status_text)
    bar = _item(items, "Progress")
    if bar is not None:
        if kind == PROGRESS_KIND_NATIVE:
            set_widget_value(bar, percent)
        else:
            set_widget_text(bar, progress_bar_text(percent))
    return percent


def reset_progress(items, kind, stage="Idle", prefix="Video"):
    return apply_progress(items, kind, 0, progress_status_label(stage, 0, 0), prefix=prefix)


def _plain_label(ui, text, **extra):
    spec = {
        "Text": text,
        "Weight": extra.pop("Weight", 0),
        "StyleSheet": PLAIN_LABEL_STYLESHEET,
    }
    spec.update(extra)
    return ui.Label(spec)


def _section_label(ui, text):
    return ui.Label({
        "Text": text,
        "Weight": 0,
        "StyleSheet": SECTION_LABEL_STYLESHEET,
    })


def _trailing_spacer(ui):
    hgap = getattr(ui, "HGap", None)
    if callable(hgap):
        for args in (({"Weight": 1},), (0, {"Weight": 1}), (1,)):
            try:
                return hgap(*args)
            except Exception:
                continue
    return ui.Label({
        "Text": "",
        "Weight": 1,
        "StyleSheet": PLAIN_LABEL_STYLESHEET,
    })


def _compact_combo_attrs(widget_id, width=None):
    return {
        "ID": widget_id,
        "Weight": 0,
        # The AI settings have more padding than other dropdowns, so 28 clips their text.
        "MinimumSize": [width, 37] if width else list(CAMERA_MOVE_COMBO_MIN_SIZE),
        "MaximumSize": [width, 40] if width else list(CAMERA_MOVE_COMBO_MAX_SIZE),
    }


def _left_row(ui, *children):
    return ui.HGroup({"Weight": 0, "Spacing": 8}, list(children) + [_trailing_spacer(ui)])


def source_placeholder_text(tab=None, workflow=None):
    if tab == TAB_CAMERA:
        return CAMERA_SOURCE_PLACEHOLDER
    if tab == TAB_EFFECTS and normalize_effect_workflow(workflow) == WORKFLOW_VIDEO_EFFECT:
        return VIDEO_SOURCE_PLACEHOLDER
    return IMAGE_SOURCE_PLACEHOLDER


def still_source_mode(tab=None, workflow=None):
    if tab == TAB_CAMERA:
        return True
    if tab == TAB_EFFECTS:
        return normalize_effect_workflow(workflow) != WORKFLOW_VIDEO_EFFECT
    return True


def source_matches_effect_workflow(source, workflow):
    """True when the loaded source type matches the AI Effects workflow."""
    if not source:
        return False
    video_mode = normalize_effect_workflow(workflow) == WORKFLOW_VIDEO_EFFECT
    still = source_is_still(source)
    return (not still) if video_mode else still


def source_needs_workflow_refresh(source, workflow):
    """Refresh when switching workflows leaves a still/video source of the wrong type."""
    if not source:
        return True
    return not source_matches_effect_workflow(source, workflow)


THUMB_STACK_SINGLE = 0
THUMB_STACK_DUAL = 1


def effects_thumb_stack_index(workflow=None):
    """Page 0 is the single source thumbnail; page 1 is side-by-side In/Out."""
    if normalize_effect_workflow(workflow) == WORKFLOW_VIDEO_EFFECT:
        return THUMB_STACK_DUAL
    return THUMB_STACK_SINGLE


def set_stack_index(widget, index):
    if widget is None:
        return False
    try:
        index = int(index)
    except (TypeError, ValueError):
        return False
    applied = False
    try:
        widget.CurrentIndex = index
        applied = True
    except Exception:
        try:
            widget["CurrentIndex"] = index
            applied = True
        except Exception:
            pass
    return applied


def apply_effects_thumb_mode(items, workflow=None):
    index = effects_thumb_stack_index(workflow)
    set_stack_index(_item(items, "EffectsThumbStack"), index)
    return index


def in_out_thumb_texts(before, after, workflow=None):
    """Text for the In/Out labels.

    Resolve can leave the In/Out page showing in photo workflows, so there the
    page must look like the single thumbnail, with no "Out" label.
    """
    if effects_thumb_stack_index(workflow) == THUMB_STACK_DUAL:
        return thumbnail_html(before) or "In", thumbnail_html(after) or "Out"
    return thumbnail_html(before) or "Source", ""


def _normalize_requested_path(path):
    if path in (None, "", False):
        return None
    if isinstance(path, (list, tuple)):
        path = path[0] if path else None
    elif isinstance(path, dict):
        path = path.get(1) or path.get("filename") or path.get("path") or next(iter(path.values()), None)
    if path in (None, "", False):
        return None
    return str(path)


def _tk_request_image_file():
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception:
        return None
    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        path = filedialog.askopenfilename(
            title="Select a photo",
            filetypes=list(STILL_FILE_TYPES),
        )
        return path or None
    except Exception:
        return None
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass


def request_image_file(fusion=None, fallback=None):
    """Open Fusion's native file picker, with a graceful fallback."""
    requester = getattr(fusion, "RequestFile", None) if fusion is not None else None
    if callable(requester):
        for args in (
            (),
            ("", IMAGE_FILE_FILTER, "Select a photo"),
            (IMAGE_FILE_FILTER, "Select a photo"),
            ("", IMAGE_FILE_FILTER),
        ):
            try:
                path = requester(*args)
            except Exception:
                continue
            return _normalize_requested_path(path)
    if callable(fallback):
        return _normalize_requested_path(fallback())
    return _normalize_requested_path(_tk_request_image_file())


def _source_card(ui, effects=False):
    children = [
        ui.HGroup({"Weight": 0, "Spacing": 8}, [
            _section_label(ui, "Source"),
            ui.Button({"ID": "EffectsRefreshSource" if effects else "RefreshSource", "Text": "Refresh", "Weight": 0}),
            ui.Button({"ID": "EffectsBrowseSource" if effects else "BrowseSource", "Text": "Browse…", "Weight": 0}),
        ]),
        ui.Label({
            "ID": "EffectsSourceSummary" if effects else "SourceSummary",
            "Text": IMAGE_SOURCE_PLACEHOLDER if effects else CAMERA_SOURCE_PLACEHOLDER,
            "WordWrap": True,
            "Weight": 0,
            "MinimumSize": list(SOURCE_SUMMARY_MIN_SIZE),
            "Alignment": {"AlignLeft": True, "AlignTop": True},
            "StyleSheet": PLAIN_LABEL_STYLESHEET,
        }),
    ]
    if not effects:
        children.append(ui.Label({
            "ID": "CameraThumb",
            "Text": "Source",
            "Weight": 0,
            "MinimumSize": [CAMERA_THUMB_WIDTH, CAMERA_THUMB_HEIGHT],
            "StyleSheet": PLAIN_LABEL_STYLESHEET,
        }))
    if effects:
        single_page = ui.VGroup({"ID": "EffectsSingleThumbPage", "Weight": 0, "Spacing": 0}, [
            ui.Label({
                "ID": "SourceThumb",
                "Text": "Source",
                "Weight": 0,
                "StyleSheet": PLAIN_LABEL_STYLESHEET,
            }),
        ])
        dual_page = ui.HGroup({"ID": "EffectsDualThumbPage", "Weight": 0, "Spacing": 8}, [
            ui.Label({"ID": "InThumb", "Text": "In", "Weight": 0.5, "StyleSheet": PLAIN_LABEL_STYLESHEET}),
            ui.Label({"ID": "OutThumb", "Text": "Out", "Weight": 0.5, "StyleSheet": PLAIN_LABEL_STYLESHEET}),
        ])
        stack_factory = getattr(ui, "Stack", None)
        if callable(stack_factory):
            children.append(stack_factory({
                "ID": "EffectsThumbStack",
                "Weight": 0,
                "CurrentIndex": THUMB_STACK_SINGLE,
            }, [single_page, dual_page]))
        else:
            children.extend([single_page, dual_page])
    return ui.VGroup({
        "ID": "EffectsSourceCard" if effects else "SourceCard",
        "Weight": 0,
        "Spacing": 6,
        "StyleSheet": CARD_STYLESHEET,
    }, children)


def build_camera_page(ui, duration_kind):
    return ui.VGroup({"ID": "CameraPage", "Spacing": 8, "Weight": 0}, [
        _source_card(ui, effects=False),
        _left_row(
            ui,
            _plain_label(ui, "Camera Move"),
            ui.ComboBox(_compact_combo_attrs("Move")),
        ),
        _left_row(
            ui,
            ui.Label({
                "ID": "DurationLabel",
                "Text": duration_field_label(),
                "Weight": 0,
                "StyleSheet": PLAIN_LABEL_STYLESHEET,
            }),
            _duration_widget_element(ui, duration_kind),
        ),
        ui.CheckBox(append_checkbox_attrs()),
        ui.Label({
            "ID": "VideoStatus",
            "Text": progress_status_label("Idle", 0, 0),
            "Weight": 0,
            "StyleSheet": PLAIN_LABEL_STYLESHEET,
        }),
        styled_progress_elements(ui, "Video"),
        ui.HGroup({"Weight": 0}, [
            ui.Button({"ID": "Generate", "Text": "Generate", "StyleSheet": ACCENT_BUTTON}),
            ui.Button({"ID": "Stop", "Text": "Stop", "Enabled": False}),
            ui.Button({"ID": "Close", "Text": "Close"}),
        ]),
    ])


def build_effects_page(ui, duration_kind):
    return ui.VGroup({"ID": "EffectsPage", "Spacing": 8, "Weight": 0}, [
        _source_card(ui, effects=True),
        _left_row(
            ui,
            _plain_label(ui, "Workflow"),
            ui.ComboBox({"ID": "EffectsWorkflow", "Weight": 0, "MinimumSize": [280, 28]}),
        ),
        _left_row(
            ui,
            _plain_label(ui, "Effect Preset"),
            ui.ComboBox({"ID": "EffectPreset", "Weight": 0, "MinimumSize": [280, 28]}),
        ),
        ui.HGroup({"ID": "EffectsMoveRow", "Weight": 0, "Spacing": 8}, [
            ui.Label({
                "ID": "EffectsMoveLabel",
                "Text": "Camera Move",
                "Weight": 0,
                "StyleSheet": PLAIN_LABEL_STYLESHEET,
            }),
            ui.ComboBox(_compact_combo_attrs("EffectsMove")),
            _trailing_spacer(ui),
        ]),
        _plain_label(ui, "Custom Prompt"),
        ui.LineEdit({"ID": "CustomPrompt", "PlaceholderText": "Required for Custom; otherwise added as creative direction", "Weight": 0}),
        _left_row(
            ui,
            ui.Label({
                "ID": "EffectsDurationLabel",
                "Text": duration_field_label(),
                "Weight": 0,
                "StyleSheet": PLAIN_LABEL_STYLESHEET,
            }),
            _duration_widget_element(ui, duration_kind, widget_id="EffectsDuration"),
        ),
        ui.CheckBox({
            "ID": "PreviewCheck",
            "Text": "Preview AI end frame before sending to Kling",
            "Checked": PREVIEW_DEFAULT,
            "Weight": 0,
        }),
        ui.Label({
            "ID": "ImageStatus",
            "Text": "Image Generation (Nano Banana)  ·  Idle",
            "Weight": 0,
            "StyleSheet": PLAIN_LABEL_STYLESHEET,
        }),
        styled_progress_elements(ui, "Image"),
        ui.Label({
            "ID": "EffectsVideoStatus",
            "Text": progress_status_label("Idle", 0, 0),
            "Weight": 0,
            "StyleSheet": PLAIN_LABEL_STYLESHEET,
        }),
        styled_progress_elements(ui, "EffectsVideo"),
        ui.HGroup({"Weight": 0}, [
            ui.Button({"ID": "EffectsGenerate", "Text": "Generate", "StyleSheet": ACCENT_BUTTON}),
            ui.Button({"ID": "EffectsStop", "Text": "Stop", "Enabled": False}),
            ui.Button({"ID": "EffectsClose", "Text": "Close"}),
        ]),
        # Last on the page, so hiding it leaves no hole between other controls.
        ui.VGroup({
            "ID": "PreviewPanel",
            "Weight": 0,
            "Spacing": 6,
            "Hidden": not PREVIEW_DEFAULT,
            "StyleSheet": CARD_STYLESHEET,
        }, [
            _section_label(ui, "Start / AI End preview"),
            ui.HGroup({"Weight": 0, "Spacing": 8}, [
                ui.Label({"ID": "PreviewStart", "Text": "Start image", "Weight": 0.5, "StyleSheet": PLAIN_LABEL_STYLESHEET}),
                ui.Label({"ID": "PreviewEnd", "Text": "AI end image", "Weight": 0.5, "StyleSheet": PLAIN_LABEL_STYLESHEET}),
            ]),
            ui.HGroup({"Weight": 0}, [
                ui.Button({"ID": "ApprovePreview", "Text": "Approve && Send to Kling", "Enabled": False, "StyleSheet": ACCENT_BUTTON}),
                ui.Button({"ID": "RegeneratePreview", "Text": "Regenerate", "Enabled": False}),
                ui.Button({"ID": "CancelPreview", "Text": "Cancel", "Enabled": False}),
            ]),
        ]),
    ])


def build_batch_page(ui, duration_kind):
    return ui.VGroup({"ID": "BatchPage", "Spacing": 8, "Weight": 0}, [
        ui.VGroup({"Weight": 0, "Spacing": 6, "StyleSheet": CARD_STYLESHEET}, [
            _section_label(ui, "Media Pool bin"),
            ui.HGroup({"Weight": 0}, [
                ui.ComboBox({"ID": "BatchBin", "Weight": 0.75}),
                ui.Button({"ID": "BatchRefresh", "Text": "Refresh", "Weight": 0.25}),
            ]),
            ui.Label({
                "ID": "BatchCount",
                "Text": "0 stills found",
                "Weight": 0,
                "StyleSheet": PLAIN_LABEL_STYLESHEET,
            }),
        ]),
        _left_row(
            ui,
            _plain_label(ui, "Mode"),
            ui.ComboBox({"ID": "BatchMode", "Weight": 0, "MinimumSize": [280, 28]}),
        ),
        _left_row(
            ui,
            ui.Label({
                "ID": "BatchMoveLabel",
                "Text": "Camera Move",
                "Weight": 0,
                "StyleSheet": PLAIN_LABEL_STYLESHEET,
            }),
            ui.ComboBox(_compact_combo_attrs("BatchMove")),
        ),
        _left_row(
            ui,
            ui.Label({
                "ID": "BatchEffectLabel",
                "Text": "Effect Preset",
                "Weight": 0,
                "StyleSheet": PLAIN_LABEL_STYLESHEET,
            }),
            ui.ComboBox({"ID": "BatchEffect", "Weight": 0, "MinimumSize": [280, 28]}),
        ),
        ui.LineEdit({"ID": "BatchPrompt", "PlaceholderText": "Optional custom prompt", "Weight": 0}),
        _left_row(
            ui,
            ui.Label({
                "ID": "BatchDurationLabel",
                "Text": duration_field_label(),
                "Weight": 0,
                "StyleSheet": PLAIN_LABEL_STYLESHEET,
            }),
            _duration_widget_element(ui, duration_kind, widget_id="BatchDuration"),
            ui.ComboBox({"ID": "BatchResolution", "Weight": 0, "MinimumSize": [88, 28]}),
        ),
        ui.HGroup({"Weight": 0}, [
            _plain_label(ui, "Output Bin", Weight=0.3),
            ui.LineEdit({"ID": "BatchOutputBin", "Text": "CineMotion", "Weight": 0.7}),
        ]),
        ui.Label({"ID": "BatchOverall", "Text": "0 / 0", "Weight": 0, "StyleSheet": PLAIN_LABEL_STYLESHEET}),
        ui.Label({
            "ID": "BatchStatus",
            "Text": progress_status_label("Idle", 0, 0),
            "Weight": 0,
            "StyleSheet": PLAIN_LABEL_STYLESHEET,
        }),
        styled_progress_elements(ui, "Batch"),
        ui.TextEdit({"ID": "BatchResults", "ReadOnly": True, "Weight": 0, "MinimumSize": [0, 72]}),
        ui.HGroup({"Weight": 0}, [
            ui.Button({"ID": "BatchGenerate", "Text": "Generate Batch", "StyleSheet": ACCENT_BUTTON}),
            ui.Button({"ID": "BatchCancel", "Text": "Cancel", "Enabled": False}),
            ui.Button({"ID": "RetryFailed", "Text": "Retry Failed", "Enabled": False}),
            ui.Button({"ID": "BatchClose", "Text": "Close"}),
        ]),
    ])


RAMP_FIELDS = ("RampOutPosition", "RampOutEase", "RampInPosition", "RampInEase")


def _ramp_stepper(ui, field, label):
    button = {"Weight": 0, "MinimumSize": [28, 28], "MaximumSize": [28, 28]}
    return [
        _plain_label(ui, label),
        ui.Button({**button, "ID": f"{field}Down", "Text": "−"}),
        ui.LineEdit({
            "ID": field,
            "Text": "0",
            "Weight": 0,
            "MinimumSize": list(DURATION_LINE_MIN_SIZE),
            "MaximumSize": list(DURATION_LINE_MAX_SIZE),
            "StyleSheet": DURATION_LINE_STYLESHEET,
        }),
        ui.Button({**button, "ID": f"{field}Up", "Text": "+"}),
    ]


def build_ramps_page(ui):
    return ui.VGroup({"ID": "RampsPage", "Spacing": 8, "Weight": 0}, [
        ui.VGroup({"ID": "RampCutCard", "Weight": 0, "Spacing": 6, "StyleSheet": CARD_STYLESHEET}, [
            ui.HGroup({"Weight": 0, "Spacing": 8}, [
                _section_label(ui, "Cut"),
                ui.Button({"ID": "RampCheck", "Text": "Use Nearest Cut", "Weight": 0}),
                ui.Button({"ID": "RampAdd", "Text": "Add to List", "Weight": 0}),
                ui.CheckBox({"ID": "RampWholeClip", "Text": "Use whole clips (for long, uncut clips)", "Checked": False, "Weight": 0}),
            ]),
            ui.Label({
                "ID": "RampCut",
                "Text": RAMP_PLACEHOLDER,
                "WordWrap": True,
                "Weight": 0,
                "MinimumSize": [0, 84],
                "StyleSheet": PLAIN_LABEL_STYLESHEET,
            }),
        ]),
        ui.VGroup({"ID": "RampAdjustCard", "Weight": 0, "Spacing": 6, "StyleSheet": CARD_STYLESHEET}, [
            ui.HGroup({"Weight": 0, "Spacing": 8}, [
                _section_label(ui, "Adjust (frames, 0 = default)"),
                ui.Button({"ID": "RampReset", "Text": "Reset to Default", "Weight": 0}),
            ]),
            _left_row(
                ui,
                _plain_label(ui, "First clip", MinimumSize=[82, 0]),
                *_ramp_stepper(ui, "RampOutPosition", "Keyframe"),
                *_ramp_stepper(ui, "RampOutEase", "Ease"),
            ),
            _left_row(
                ui,
                _plain_label(ui, "Second clip", MinimumSize=[82, 0]),
                *_ramp_stepper(ui, "RampInPosition", "Keyframe"),
                *_ramp_stepper(ui, "RampInEase", "Ease"),
            ),
            _plain_label(ui, "Keyframe: + is farther from the cut, − is closer.   Ease: + is longer, − is shorter."),
        ]),
        ui.VGroup({"ID": "RampListCard", "Weight": 0, "Spacing": 6, "StyleSheet": CARD_STYLESHEET}, [
            ui.HGroup({"Weight": 0, "Spacing": 8}, [
                _section_label(ui, "Whips to Apply"),
                ui.Button({"ID": "RampClear", "Text": "Clear List", "Weight": 0}),
            ]),
            ui.TextEdit({
                "ID": "RampList",
                "ReadOnly": True,
                "PlainText": RAMP_LIST_PLACEHOLDER,
                "Weight": 0,
                "MinimumSize": [0, 76],
            }),
        ]),
        ui.Label({
            "ID": "RampStatus",
            "Text": "Your timeline is backed up before its first whip.",
            "WordWrap": True,
            "Weight": 0,
            "MinimumSize": [0, 64],
            "StyleSheet": PLAIN_LABEL_STYLESHEET,
        }),
        ui.CheckBox({"ID": "RampInPlace", "Text": "Keep on this timeline (off: put whips in a new timeline)", "Checked": True, "Weight": 0}),
        ui.HGroup({"Weight": 0}, [
            ui.Button({"ID": "RampApply", "Text": "Apply Whips", "StyleSheet": ACCENT_BUTTON}),
            ui.Button({"ID": "RampRedo", "Text": "Redo Whip"}),
            ui.Button({"ID": "RampClose", "Text": "Close"}),
        ]),
    ])


def build_main_layout(ui, progress_kind=PROGRESS_KIND_STYLED, duration_kind=None):
    if duration_kind is None:
        duration_kind = DURATION_KIND_LINE if native_duration_line_available(ui) else DURATION_KIND_COMBO
    tab_factory = getattr(ui, "TabBar", None)
    stack_factory = getattr(ui, "Stack", None)
    pages = [
        build_camera_page(ui, duration_kind),
        build_effects_page(ui, duration_kind),
        build_batch_page(ui, duration_kind),
        build_ramps_page(ui),
    ]
    children = [
        ui.Label({
            "Text": "CineMotion  ·  Resolve camera moves, AI effects, batch stills, and speed ramps",
            "Weight": 0,
            "StyleSheet": "background: transparent; border: none; padding: 0; color: #f0f0f0; font-size: 13px;",
        }),
    ]
    if callable(tab_factory) and callable(stack_factory):
        children.append(tab_factory({
            "ID": "Tabs",
            "Weight": 0,
            "Expanding": True,
            "Events": {"CurrentChanged": True},
        }))
        children.append(stack_factory({"ID": "Stack", "Weight": 0}, pages))
    else:
        children.extend(pages)
    children.extend([
        ui.VGroup({"ID": "Advanced", "Weight": 0, "Spacing": 6, "StyleSheet": CARD_STYLESHEET}, [
            _section_label(ui, "Advanced"),
            _left_row(
                ui,
                _plain_label(ui, "Model"),
                ui.ComboBox(_compact_combo_attrs("Model", 150)),
                _plain_label(ui, "Mode"),
                ui.ComboBox(_compact_combo_attrs("Mode", 80)),
                _plain_label(ui, "Resolution"),
                ui.ComboBox(_compact_combo_attrs("Resolution", 90)),
            ),
        ]),
        ui.TextEdit({"ID": "Log", "ReadOnly": True, "Weight": 1, "MinimumSize": [0, 88]}),
        ui.Button({"ID": "Pump", "Text": "", "Hidden": True, "Weight": 0}),
    ])
    return [
        ui.VGroup({
            "ID": "Root",
            "Spacing": 8,
            "MinimumSize": list(WINDOW_MIN_SIZE),
            "StyleSheet": WINDOW_STYLESHEET,
        }, children),
    ]


def create_main_window(dispatcher, ui):
    """Create the plugin window, falling back if Fusion rejects LineEdit."""
    last_error = None
    for duration_kind in duration_widget_candidates(ui):
        try:
            window = dispatcher.AddWindow(
                window_creation_attrs(),
                build_main_layout(ui, PROGRESS_KIND_STYLED, duration_kind),
            )
            window._cinemotion_duration_kind = duration_kind
            apply_window_layout(window)
            return window, PROGRESS_KIND_STYLED
        except Exception as error:
            last_error = error
            continue
    if last_error is not None:
        raise last_error
    raise ResolveBridgeError("Could not create the CineMotion window")


def show_startup_error(message, fusion=None, bmd=None, fu=None, app=None, resolve=None):
    resolve = _get_resolve(resolve, app=app, bmd=bmd)
    fusion = _get_fusion(fusion, fu=fu, app=app, bmd=bmd, resolve=resolve)
    if not fusion or not getattr(fusion, "UIManager", None):
        return False
    ui = fusion.UIManager
    try:
        dispatcher = _dispatcher(ui, bmd=bmd)
    except Exception:
        return False

    window = dispatcher.AddWindow(
        {"ID": "CineMotionError", "WindowTitle": "CineMotion", "Geometry": [240, 180, 520, 200]},
        [
            ui.VGroup({"Spacing": 8}, [
                ui.Label({"Text": str(message), "WordWrap": True, "Weight": 1}),
                ui.Button({"ID": "Close", "Text": "Close", "Weight": 0}),
            ]),
        ],
    )

    def close(_event=None):
        dispatcher.ExitLoop()

    window.On.CineMotionError.Close = close
    window.On.Close.Clicked = close
    window.Show()
    dispatcher.RunLoop()
    window.Hide()
    return True


def _combo_text(widget, fallback=""):
    if widget is None:
        return fallback
    text = getattr(widget, "CurrentText", None)
    if text not in (None, ""):
        return text
    return fallback


def _line_text(widget, fallback=""):
    if widget is None:
        return fallback
    text = getattr(widget, "Text", None)
    if text not in (None, ""):
        return str(text)
    return fallback


def _fill_combo(widget, values, current=None):
    if widget is None:
        return
    try:
        widget.Clear()
    except Exception:
        pass
    try:
        widget.AddItems(list(values))
        if current:
            widget.CurrentText = current
        elif values:
            widget.CurrentText = values[0]
    except Exception:
        pass


def run_ui(resolve=None, fusion=None, bmd=None, app=None, fu=None, diagnostics=None):
    resolve = _get_resolve(resolve, app=app, bmd=bmd)
    fusion = _get_fusion(fusion, fu=fu, app=app, bmd=bmd, resolve=resolve)
    if not resolve or not fusion:
        message = (
            "Launch this script from DaVinci Resolve Studio: Workspace > Scripts > CineMotion "
            f"(resolve={bool(resolve)}, fusion={bool(fusion)})"
        )
        if diagnostics:
            message = f"{message} {diagnostics}"
        raise ResolveBridgeError(message)

    bridge = ResolveBridge(resolve)
    ui = fusion.UIManager
    dispatcher = _dispatcher(ui, bmd=bmd)
    prefs = load_prefs()

    camera_ids = list(LISTED_CAMERA_MOVES)

    window, progress_kind = create_main_window(dispatcher, ui)
    duration_kind = getattr(window, "_cinemotion_duration_kind", None) or (
        DURATION_KIND_LINE if native_duration_line_available(ui) else DURATION_KIND_COMBO
    )

    items = window.GetItems()
    tabs = _item(items, "Tabs")
    tab_labels = [tab_bar_label(label) for label in TAB_LABELS]
    if tabs is not None:
        add_tab = getattr(tabs, "AddTab", None)
        if callable(add_tab):
            for label in tab_labels:
                try:
                    add_tab(label)
                except Exception:
                    pass
        else:
            _fill_combo(tabs, tab_labels)

    _fill_combo(_item(items, "Move"), camera_ids, "dolly-forward")
    _fill_combo(_item(items, "EffectsMove"), camera_ids, "dolly-forward")
    _fill_combo(_item(items, "BatchMove"), camera_ids, "dolly-forward")
    _fill_combo(_item(items, "EffectsWorkflow"), list(EFFECT_WORKFLOW_LABELS), DEFAULT_EFFECT_WORKFLOW_LABEL)
    _fill_combo(_item(items, "EffectPreset"), list(EFFECT_PRESET_LABELS), DEFAULT_EFFECT_PRESET_LABEL)
    _fill_combo(_item(items, "BatchEffect"), list(EFFECT_PRESET_LABELS), DEFAULT_EFFECT_PRESET_LABEL)
    _fill_combo(_item(items, "BatchMode"), list(BATCH_MODE_LABELS), BATCH_MODE_CAMERA)
    for combo_id in ("Resolution", "BatchResolution"):
        _fill_combo(_item(items, combo_id), ["480p", "720p", "1080p", "4k"], prefs.get("resolution") or "1080p")
    _fill_combo(_item(items, "Mode"), ["pro", "standard"], prefs.get("mode") or "pro")
    _fill_combo(
        _item(items, "Model"),
        ["kling-4.0", "kling-4.5-preview", "kling-4.0-flash", "kling-3.0", "kling-v3", "kling-2.6"],
        prefs.get("model") or DEFAULT_DURATION_MODEL,
    )
    model = _combo_text(_item(items, "Model"), DEFAULT_DURATION_MODEL)
    configure_duration_widget(items, model, duration_kind, "Duration", "DurationLabel")
    configure_duration_widget(items, model, duration_kind, "EffectsDuration", "EffectsDurationLabel")
    configure_duration_widget(items, model, duration_kind, "BatchDuration", "BatchDurationLabel")
    if _item(items, "Append") is not None:
        items["Append"].Checked = bool(prefs.get("append", APPEND_TO_TIMELINE_DEFAULT))
    if _item(items, "PreviewCheck") is not None:
        items["PreviewCheck"].Checked = bool(prefs.get("preview", PREVIEW_DEFAULT))
    if _item(items, "BatchOutputBin") is not None:
        items["BatchOutputBin"].Text = prefs.get("output_bin") or "CineMotion"
    set_generation_controls(items, running=False)

    state = {
        "before": None,
        "after": None,
        "source": None,
        "running": False,
        "previewing": False,
        "stop": threading.Event(),
        "events": queue.Queue(),
        "worker": None,
        "timer": None,
        "progress_kind": progress_kind,
        "duration_kind": duration_kind,
        "progress": 0,
        "image_progress": 0,
        "video_progress": 0,
        "stage": "Idle",
        "image_stage": None,
        "progress_tracker": new_run_progress_tracker(),
        "started_at": None,
        "last_task": None,
        "client": None,
        "tab": int(prefs.get("tab") or 0),
        "in_override": None,
        "out_override": None,
        "preview_job": None,
        "preview_start": None,
        "preview_end": None,
        "pending_effects": None,
        "window_height": None,
        "shown": False,
        "batch_results": [],
        "batch_failed": [],
        "bins": [],
        "ramp": list(prefs.get("ramp") or [0, 0, 0, 0]),
        "ramp_whole": list(prefs.get("ramp_whole") or [0, 0, 0, 0]),
    }

    def ramp_in_place():
        return bool(getattr(_item(items, "RampInPlace"), "Checked", True))

    def ramp_whole_clip():
        return bool(getattr(_item(items, "RampWholeClip"), "Checked", False))

    def persist():
        try:
            save_prefs({
                "model": _combo_text(_item(items, "Model"), DEFAULT_DURATION_MODEL),
                "mode": _combo_text(_item(items, "Mode"), "pro"),
                "resolution": _combo_text(_item(items, "Resolution"), "1080p"),
                "duration": read_duration_widget(_item(items, "Duration"), model),
                "preview": bool(getattr(_item(items, "PreviewCheck"), "Checked", False)),
                "append": bool(getattr(_item(items, "Append"), "Checked", True)),
                "output_bin": _line_text(_item(items, "BatchOutputBin"), "CineMotion"),
                "tab": state["tab"],
                "ramp": list(state["ramp"]),
                "ramp_whole": list(state["ramp_whole"]),
                "ramp_in_place": ramp_in_place(),
                "ramp_whole_clip": ramp_whole_clip(),
            })
        except Exception:
            pass

    def current_effect_workflow():
        return normalize_effect_workflow(
            _combo_text(_item(items, "EffectsWorkflow"), DEFAULT_EFFECT_WORKFLOW_LABEL)
        )

    def set_preview_panel_visible(visible=None):
        available = preview_available(current_effect_workflow())
        if visible is None:
            visible = bool(state.get("previewing")) or (
                available and bool(getattr(_item(items, "PreviewCheck"), "Checked", False))
            )
        set_widget_hidden(_item(items, "PreviewCheck"), not available)
        set_widget_hidden(_item(items, "PreviewPanel"), not visible)
        # The AI settings do nothing on Speed Ramps and are locked during a review.
        # Don't use a second Stack for this: Resolve 21.2 merges it with the main
        # one, or crashes.
        reviewing = bool(state.get("previewing")) and state["tab"] == TAB_EFFECTS
        set_widget_hidden(_item(items, "Advanced"), state["tab"] == TAB_RAMPS or reviewing)
        fit_window(visible and state["tab"] == TAB_EFFECTS)

    def fit_window(review_section):
        """Make room for the review section, and give it back afterwards."""
        if not state["shown"]:
            return
        if review_section:
            needed = REVIEW_WINDOW_HEIGHT if state.get("preview_end") else PREVIEW_WINDOW_HEIGHT
            before = resize_window_height(window, needed, grow_only=True)
            if state["window_height"] is None:
                state["window_height"] = before
        elif state["window_height"] is not None:
            resize_window_height(window, state["window_height"])
            state["window_height"] = None

    def set_tab(index):
        try:
            index = int(index)
        except (TypeError, ValueError):
            index = 0
        if index not in range(len(TAB_LABELS)):
            index = 0
        state["tab"] = index
        stack = _item(items, "Stack")
        if stack is not None:
            try:
                stack.CurrentIndex = state["tab"]
            except Exception:
                try:
                    stack["CurrentIndex"] = state["tab"]
                except Exception:
                    pass
        set_preview_panel_visible()
        persist()

    tabs_widget = _item(items, "Tabs")
    if tabs_widget is not None:
        try:
            tabs_widget.CurrentIndex = int(state["tab"])
        except Exception:
            try:
                tabs_widget["CurrentIndex"] = int(state["tab"])
            except Exception:
                pass
    set_tab(state["tab"])
    set_preview_panel_visible()

    def log(message):
        append_log_line(_item(items, "Log"), message)

    def elapsed_seconds():
        started = state.get("started_at")
        if not started:
            return 0
        return max(0, int(time.time() - started))

    def refresh_image_progress(stage=None, percent=None):
        if stage:
            state["image_stage"] = stage
        stage = stage or state.get("image_stage") or "Idle"
        if percent is None:
            percent = image_progress_for_stage(stage)
        percent = clamp_progress(percent)
        state["image_progress"] = percent
        heading = image_progress_heading(stage, moving=bool(state.get("moving")))
        apply_styled_progress(
            items,
            "Image",
            percent,
            f"{heading}  ·  {progress_status_label(stage, elapsed_seconds(), percent)}",
        )

    def refresh_video_progress(task=None, stage=None, percent=None, prefix=None):
        prefix = prefix or ("EffectsVideo" if state["tab"] == TAB_EFFECTS else "Video")
        status_id = "EffectsVideoStatus" if prefix == "EffectsVideo" else ("BatchStatus" if prefix == "Batch" else "VideoStatus")
        if task is not None:
            state["last_task"] = task
        if stage:
            state["stage"] = stage
        if percent is None:
            percent = estimate_display_progress(
                state.get("last_task"),
                state.get("started_at"),
                last_percent=state.get("video_progress") or 0,
            )
        else:
            percent = clamp_progress(percent)
            if percent < 100:
                percent = max(state.get("video_progress") or 0, percent)
        state["video_progress"] = percent
        status_text = progress_status_label(state.get("stage"), elapsed_seconds(), percent)
        apply_styled_progress(items, prefix, percent, None)
        set_widget_text(_item(items, status_id), status_text)
        return percent

    def current_batch_mode():
        return _combo_text(_item(items, "BatchMode"), BATCH_MODE_CAMERA)

    def apply_auto_duration(source, widget_id):
        if not source or source_is_still(source):
            return None
        seconds = bridge.source_duration_seconds(source)
        if seconds is None:
            seconds = duration_seconds_from_frames(
                source.get("in_frame") or 0,
                source.get("out_frame") or 0,
                bridge.fps(),
            )
        model_name = _combo_text(_item(items, "Model"), DEFAULT_DURATION_MODEL)
        return set_duration_value(items, widget_id, seconds, model_name, state["duration_kind"])

    def sync_effect_controls():
        running = state["running"] or state["previewing"]
        workflow = current_effect_workflow()
        motion_on = (not running) and camera_motion_enabled(workflow=workflow)
        apply_camera_move_enabled(items, "EffectsMove", "EffectsMoveLabel", motion_on)
        still_mode = still_source_mode(state.get("tab"), workflow)
        set_widget_enabled(_item(items, "BrowseSource"), (not running))
        set_widget_hidden(_item(items, "BrowseSource"), False)
        set_widget_enabled(_item(items, "EffectsBrowseSource"), (not running) and still_mode and state.get("tab") == TAB_EFFECTS)
        set_widget_hidden(_item(items, "EffectsBrowseSource"), (not still_mode) and state.get("tab") == TAB_EFFECTS)
        apply_effects_thumb_mode(items, workflow)
        preview_ready = bool(state.get("previewing"))
        if preview_ready:
            # Nothing but the review, and the prompt Regenerate uses, until it's settled.
            for widget_id in GENERATION_CONTROL_IDS:
                set_widget_enabled(_item(items, widget_id), widget_id == "CustomPrompt")
        set_widget_enabled(_item(items, "ApprovePreview"), preview_ready)
        set_widget_enabled(_item(items, "RegeneratePreview"), preview_ready)
        set_widget_enabled(_item(items, "CancelPreview"), preview_ready)
        set_preview_panel_visible()
        sync_batch_controls()

    def sync_batch_controls():
        running = state["running"] or state["previewing"]
        mode = current_batch_mode()
        move_on = (not running) and mode in {BATCH_MODE_CAMERA, BATCH_MODE_IMAGE_MOVE}
        effect_on = (not running) and mode in {BATCH_MODE_IMAGE_MOVE, BATCH_MODE_STATIC, BATCH_MODE_VIDEO}
        apply_camera_move_enabled(items, "BatchMove", "BatchMoveLabel", move_on)
        set_widget_enabled(_item(items, "BatchEffect"), effect_on)
        set_widget_enabled(_item(items, "BatchEffectLabel"), effect_on)
        set_widget_enabled(_item(items, "BatchPrompt"), effect_on)

    def update_thumbs():
        camera_thumb = thumbnail_html(state.get("before"), width=CAMERA_THUMB_WIDTH) or "Source"
        set_widget_text(_item(items, "CameraThumb"), camera_thumb)
        set_widget_text(_item(items, "SourceThumb"), thumbnail_html(state.get("before")) or "Source")
        in_text, out_text = in_out_thumb_texts(
            state.get("before"), state.get("after"), current_effect_workflow()
        )
        set_widget_text(_item(items, "InThumb"), in_text)
        set_widget_text(_item(items, "OutThumb"), out_text)
        set_widget_text(_item(items, "PreviewStart"), preview_html(state.get("preview_start")) or "Start image")
        set_widget_text(_item(items, "PreviewEnd"), preview_html(state.get("preview_end")) or "AI end image")

    def clear_loaded_source():
        state["source"] = None
        state["before"] = None
        state["after"] = None
        update_source_placeholders()
        update_thumbs()

    def update_source_placeholders():
        placeholder = source_placeholder_text(state.get("tab"), current_effect_workflow())
        if not state.get("source"):
            set_widget_text(_item(items, "SourceSummary"), CAMERA_SOURCE_PLACEHOLDER)
            set_widget_text(_item(items, "EffectsSourceSummary"), placeholder)

    def apply_detected_source(source, log_prefix="Source"):
        state["source"] = source
        state["in_override"] = None
        state["out_override"] = None
        folder = os.path.join(bridge.output_dir(), "frames")
        frames = bridge.grab_source_frames(folder, source)
        state["before"] = frames.get("before")
        state["after"] = frames.get("after")
        summary = bridge.source_summary(source)
        set_widget_text(_item(items, "SourceSummary"), summary)
        set_widget_text(_item(items, "EffectsSourceSummary"), summary)
        update_thumbs()
        if source and not source_is_still(source):
            apply_auto_duration(source, "EffectsDuration")
        log(f"{log_prefix}: {summary}")
        return summary

    def follow_project():
        """Switch to the project open in Resolve, unless a job still needs the old one."""
        if state["running"] or state["previewing"] or not bridge.follow_project():
            return False
        clear_loaded_source()
        state["batch_failed"] = []
        set_widget_enabled(_item(items, "RetryFailed"), False)
        log(f"Now using project {bridge.project_name()}")
        list_bins()
        return True

    def project_changed_before_run():
        """Never spend credits on a source or bin the user has not seen yet."""
        if not follow_project():
            return False
        if state["tab"] != TAB_BATCH:
            refresh_source()
        log("Nothing was generated. Check the source or bin, then click Generate again.")
        return True

    def refresh_source(_event=None):
        if state["running"] or state["previewing"]:
            return
        try:
            follow_project()
            workflow = current_effect_workflow()
            if state.get("tab") == TAB_CAMERA:
                source = bridge.detect_camera_source()
            elif still_source_mode(state.get("tab"), workflow):
                source = bridge.detect_source(prefer_still=True)
            else:
                source = bridge.detect_source(prefer_video=True)
            apply_detected_source(source)
        except Exception as error:
            clear_loaded_source()
            log(f"Refresh failed: {error}")
        sync_effect_controls()

    def browse_still(_event=None):
        if state["running"] or state["previewing"]:
            return
        if not still_source_mode(state.get("tab"), current_effect_workflow()):
            log("Browse is available for photo workflows")
            return
        try:
            follow_project()
            path = request_image_file(fusion)
            if not path:
                return
            source = bridge.file_still_source(path)
            apply_detected_source(source, log_prefix="Browsed photo")
        except Exception as error:
            log(f"Browse failed: {error}")
        sync_effect_controls()

    def refresh_bins(_event=None):
        try:
            follow_project()
        except Exception as error:
            log(f"Bin refresh failed: {error}")
            return
        list_bins()

    def list_bins():
        try:
            bins = bridge.list_bins()
            state["bins"] = bins
            labels = [item["path"] for item in bins]
            _fill_combo(_item(items, "BatchBin"), labels, labels[0] if labels else "")
            update_batch_count()
        except Exception as error:
            log(f"Bin refresh failed: {error}")

    def current_batch_folder():
        path = _combo_text(_item(items, "BatchBin"), "")
        return bridge.folder_by_path(path)

    def update_batch_count():
        folder = current_batch_folder()
        mode = current_batch_mode()
        if mode == BATCH_MODE_VIDEO:
            videos = collect_batch_videos(bridge, folder) if folder is not None else []
            set_widget_text(_item(items, "BatchCount"), f"{len(videos)} video clips found")
            return videos
        stills = collect_batch_stills(bridge, folder) if folder is not None else []
        set_widget_text(_item(items, "BatchCount"), f"{len(stills)} stills found")
        return stills

    def stop_timer():
        timer = state.get("timer")
        if timer is not None:
            try:
                timer.Stop()
            except Exception:
                pass

    def clear_preview():
        state["previewing"] = False
        state["preview_job"] = None
        state["preview_start"] = None
        state["preview_end"] = None
        state["pending_effects"] = None
        update_thumbs()

    def finish_run(stage="Idle", percent=0):
        state["running"] = False
        stop_timer()
        state["stage"] = stage
        state["moving"] = False
        if percent >= 100:
            refresh_video_progress(stage=stage, percent=100)
            refresh_image_progress(stage="Done", percent=100)
        else:
            refresh_video_progress(stage=stage, percent=0)
            refresh_image_progress(stage="Idle", percent=0)
            state["video_progress"] = 0
            state["image_progress"] = 0
        state["started_at"] = None
        state["last_task"] = None
        set_generation_controls(items, running=False)
        sync_effect_controls()
        persist()

    def drain_events():
        finished = False
        outcome = None
        while True:
            try:
                kind, payload = state["events"].get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                log(payload)
            elif kind == "progress":
                task = payload or {}
                status = str(task.get("stageLabel") or task.get("status") or "processing")
                tracker = state.setdefault("progress_tracker", new_run_progress_tracker())
                moving = bool(state.get("moving")) and state["tab"] == TAB_EFFECTS
                applied = apply_progress_task(
                    task,
                    tracker,
                    moving=moving,
                    previous_stage=state.get("image_stage"),
                    include_stage_log=state["tab"] == TAB_EFFECTS,
                )
                state["progress_tracker"] = applied["tracker"]
                for line in applied["logs"]:
                    log(line)
                if state["tab"] == TAB_EFFECTS:
                    image_stage = applied.get("stage") or image_stage_for_status(
                        task, moving=moving, previous_stage=state.get("image_stage")
                    )
                    refresh_image_progress(stage=image_stage)
                    if task.get("status") not in {None, "awaiting_preview"} and (
                        task.get("videoUrl") or str(task.get("stage") or "") in {"4", "rendering"} or "render" in status.lower()
                    ):
                        refresh_video_progress(task=task, stage=video_stage_for_status(task), prefix="EffectsVideo")
                elif state["tab"] == TAB_BATCH:
                    refresh_video_progress(task=task, stage=status, prefix="Batch")
                else:
                    refresh_video_progress(task=task, stage=video_stage_for_status(task), prefix="Video")
            elif kind == "preview":
                state["previewing"] = True
                state["running"] = False
                stop_timer()
                state["preview_start"] = payload.get("start") or state.get("before")
                state["preview_end"] = payload.get("end")
                state["preview_job"] = payload.get("jobId")
                update_thumbs()
                refresh_image_progress(stage="Ready for review", percent=100)
                set_generation_controls(items, running=False)
                sync_effect_controls()
                log("AI end frame ready for review. Approve it to send it to Kling.")
            elif kind == "batch":
                set_widget_text(_item(items, "BatchOverall"), payload.get("label") or "0 / 0")
                if payload.get("results") is not None:
                    set_widget_text(_item(items, "BatchResults"), summarize_results(payload.get("results")))
                    state["batch_results"] = payload.get("results")
                    state["batch_failed"] = failed_items(payload.get("results"))
                    set_widget_enabled(_item(items, "RetryFailed"), bool(state["batch_failed"]))
            elif kind == "done":
                log(payload)
                finished = True
                outcome = "done"
            elif kind == "stopped":
                log("Generation stopped")
                finished = True
                outcome = "stopped"
            elif kind == "error":
                error, details = payload
                log(f"Generate failed: {error}")
                if details and not isinstance(error, BackendOfflineError):
                    log(details)
                finished = True
                outcome = "error"
        if finished:
            clear_preview()
            if outcome == "done":
                finish_run(stage="Complete", percent=100)
            elif outcome == "stopped":
                finish_run(stage="Stopped", percent=0)
            else:
                finish_run(stage="Failed", percent=0)
        elif state["running"]:
            refresh_video_progress()
        return finished

    def schedule_pump():
        pump = _item(items, "Pump")
        queue_event = getattr(pump, "QueueEvent", None) if pump is not None else None
        if callable(queue_event):
            try:
                queue_event("Clicked", {"tick": True})
                return True
            except Exception:
                return False
        return False

    def start_progress_pump():
        timer_factory = getattr(ui, "Timer", None)
        if callable(timer_factory):
            try:
                timer = timer_factory({"ID": "CineMotionPoll", "Interval": 200, "SingleShot": False})
                state["timer"] = timer
                timer.Start()
                return
            except Exception:
                state["timer"] = None
        schedule_pump()

    def current_settings(tab=None):
        tab = state["tab"] if tab is None else tab
        model_name = _combo_text(_item(items, "Model"), DEFAULT_DURATION_MODEL)
        if tab == TAB_BATCH:
            duration = read_duration_widget(_item(items, "BatchDuration"), model_name)
            resolution = _combo_text(_item(items, "BatchResolution"), "1080p")
        elif tab == TAB_EFFECTS:
            duration = read_duration_widget(_item(items, "EffectsDuration"), model_name)
            resolution = _combo_text(_item(items, "Resolution"), "1080p")
        else:
            duration = read_duration_widget(_item(items, "Duration"), model_name)
            resolution = _combo_text(_item(items, "Resolution"), "1080p")
        return {
            "duration": duration,
            "resolution": resolution,
            "mode": _combo_text(_item(items, "Mode"), "pro"),
            "model": model_name,
            "append": bool(getattr(_item(items, "Append"), "Checked", True)),
        }

    def import_result(client, result, feature, label, source_path, append, bin_name="CineMotion"):
        video_url = result.get("videoUrl")
        if not video_url:
            raise RuntimeError(result.get("error") or "No video URL returned")
        dest = allocate_clip_path(
            bridge.output_dir(),
            feature,
            label,
            source_path=source_path,
        )
        state["events"].put(("progress", {"status": "downloading", "progress": 96, "stageLabel": "Downloading"}))
        dest = client.download_video(
            video_url,
            dest,
            should_stop=state["stop"].is_set,
            log=lambda message: state["events"].put(("log", message)),
        )
        raise_if_stopped(state["stop"].is_set)
        state["events"].put(("log", f"Downloaded {dest}"))
        bridge.require_project(saved_path=dest)
        state["events"].put(("progress", {"status": "processing", "progress": 98, "stageLabel": "Remuxing & Importing to Resolve"}))
        bridge.import_clip(dest, append=append, bin_name=bin_name)
        return dest

    def start_worker(worker):
        state["running"] = True
        state["previewing"] = False
        state["stop"].clear()
        state["started_at"] = time.time()
        state["progress"] = 0
        state["video_progress"] = 0
        state["image_progress"] = 0
        state["last_task"] = None
        state["stage"] = "Submitting"
        state["progress_tracker"] = new_run_progress_tracker()
        set_generation_controls(items, running=True)
        sync_effect_controls()
        worker_thread = threading.Thread(target=worker, name="CineMotionGenerate", daemon=True)
        state["worker"] = worker_thread
        worker_thread.start()
        start_progress_pump()

    def generate_camera(_event=None):
        if state["running"] or state["previewing"]:
            return
        try:
            if project_changed_before_run():
                return
            if (not state.get("before")) or source_is_timeline(state.get("source")):
                refresh_source()
            if source_is_timeline(state.get("source")):
                raise ResolveBridgeError(CAMERA_SOURCE_PLACEHOLDER)
            if not state.get("before"):
                raise ResolveBridgeError("Refresh a source frame first")
            settings = current_settings(TAB_CAMERA)
            request = {
                "start_path": state["before"],
                "movement": _combo_text(_item(items, "Move"), "dolly-forward"),
                **settings,
            }
        except Exception as error:
            log(f"Generate failed: {error}")
            return

        def progress(task):
            state["events"].put(("progress", task))

        def worker():
            try:
                client = CineMotionClient()
                state["client"] = client
                result = client.generate(
                    start_path=request["start_path"],
                    feature="camera",
                    duration=request["duration"],
                    resolution=request["resolution"],
                    mode=request["mode"],
                    model=request["model"],
                    movement=request["movement"],
                    workflow="single-frame",
                    on_progress=progress,
                    should_stop=state["stop"].is_set,
                )
                dest = import_result(
                    client, result, "camera", request["movement"], request["start_path"], request["append"]
                )
                state["events"].put(("progress", {"status": "completed", "progress": 100}))
                state["events"].put(("done", f"Imported {dest} into the CineMotion bin"))
            except GenerationCancelled:
                state["events"].put(("stopped", None))
            except Exception as error:
                if state["stop"].is_set():
                    state["events"].put(("stopped", None))
                else:
                    state["events"].put(("error", (error, traceback.format_exc())))

        log("Submitting generation...")
        start_worker(worker)

    def generate_effects(_event=None):
        if state["running"] or state["previewing"]:
            return
        try:
            if project_changed_before_run():
                return
            if not state.get("before"):
                refresh_source()
            if not state.get("before"):
                raise ResolveBridgeError("Refresh a source frame first")
            preset_label = _combo_text(_item(items, "EffectPreset"), DEFAULT_EFFECT_PRESET_LABEL)
            custom = _line_text(_item(items, "CustomPrompt"), "")
            workflow_mode = current_effect_workflow()
            motion = _combo_text(_item(items, "EffectsMove"), "dolly-forward")
            preview = bool(getattr(_item(items, "PreviewCheck"), "Checked", False))
            if workflow_mode == WORKFLOW_VIDEO_EFFECT and source_is_still(state.get("source")):
                raise ResolveBridgeError("Video Clip → AI Effect needs a video clip with In/Out points")
            if workflow_mode != WORKFLOW_VIDEO_EFFECT and not source_is_still(state.get("source")) and workflow_mode == WORKFLOW_STATIC_EFFECT:
                raise ResolveBridgeError("Static Image → AI Effect needs a still photo")
            if workflow_mode == WORKFLOW_IMAGE_MOVE_EFFECT and not source_is_still(state.get("source")):
                raise ResolveBridgeError("Image → Camera Move → AI Effect needs a still photo")
            plan = plan_generation(
                TAB_EFFECTS,
                state.get("source"),
                preset_label,
                motion,
                custom_prompt=custom,
                preview=preview,
                workflow_mode=workflow_mode,
            )
            settings = current_settings(TAB_EFFECTS)
            request = {
                "start_path": state["before"],
                "end_path": state.get("after") if plan["use_clip_motion"] else None,
                "preset": plan["transition"],
                "season_pair": plan.get("season_pair") or season_pair_for_preset(preset_label),
                "custom_prompt": plan["custom_prompt"],
                "plan": plan,
                **settings,
            }
        except Exception as error:
            log(f"Generate failed: {error}")
            return

        state["moving"] = bool(request["plan"].get("moving_effect") or request["plan"].get("moving_twilight"))

        def progress(task):
            state["events"].put(("progress", task))

        state["preview_start"] = None
        state["preview_end"] = None
        state["pending_effects"] = dict(request)
        update_thumbs()

        def worker():
            try:
                client = CineMotionClient()
                state["client"] = client
                plan = request["plan"]
                start_path = request["start_path"]
                end_path = request["end_path"]
                folder = os.path.join(bridge.output_dir(), "frames")

                if plan.get("moving_effect") or plan.get("moving_twilight"):
                    stage_label = moving_effect_stage_label(1)
                    state["events"].put(("progress", {"status": "processing", "stage": 1, "stageLabel": stage_label, "progress": 8}))
                    result = client.generate(
                        start_path=start_path,
                        feature="transition",
                        duration=request["duration"],
                        resolution=request["resolution"],
                        mode=request["mode"],
                        model=request["model"],
                        movement=request["preset"],
                        transition=request["preset"],
                        season_pair=request["season_pair"],
                        workflow="generated-end-frame",
                        custom_prompt=request["custom_prompt"],
                        timelapse_motion=plan["timelapse_motion"],
                        pause_for_preview=plan["preview"],
                        on_progress=progress,
                        should_stop=state["stop"].is_set,
                    )
                    if result.get("status") == "awaiting_preview":
                        start_dest = unique_frame_path(folder, "preview", "start")
                        end_dest = unique_frame_path(folder, "preview", "end")
                        frames = client.download_preview_frames(result, start_dest, end_dest)
                        state["events"].put(("preview", {"start": frames["start"], "end": frames["end"], "jobId": result.get("jobId")}))
                        return
                else:
                    source_for_edit = end_path or start_path
                    if plan["needs_end_frame"] and not end_path:
                        state["events"].put(("progress", {"status": "editing-end-frame", "stageLabel": "Generating AI end frame", "progress": 40}))
                        dest = unique_frame_path(folder, request["preset"], "ai-end").replace(".png", ".jpg")
                        generated = client.generate_end_frame(
                            source_for_edit if plan["use_clip_motion"] else start_path,
                            dest,
                            transition=request["preset"],
                            season_pair=request["season_pair"],
                            custom_prompt=request["custom_prompt"],
                            should_stop=state["stop"].is_set,
                        )
                        end_path = generated["path"]
                        if generated.get("provider"):
                            state["events"].put(("progress", {
                                "status": "editing-end-frame",
                                "stageLabel": "Generating AI end frame",
                                "progress": 54,
                                "endFrameProvider": generated.get("provider"),
                            }))
                        if plan["preview"]:
                            state["events"].put(("preview", {"start": start_path, "end": end_path, "jobId": None}))
                            return
                    result = client.generate(
                        start_path=start_path,
                        end_path=end_path,
                        feature="transition",
                        duration=request["duration"],
                        resolution=request["resolution"],
                        mode=request["mode"],
                        model=request["model"],
                        movement=request["preset"],
                        transition=request["preset"],
                        season_pair=request["season_pair"],
                        workflow="two-frame" if end_path else "generated-end-frame",
                        custom_prompt=request["custom_prompt"],
                        timelapse_motion="none",
                        on_progress=progress,
                        should_stop=state["stop"].is_set,
                    )
                dest = import_result(
                    client, result, "transition", request["preset"], start_path, request["append"]
                )
                state["events"].put(("progress", {"status": "completed", "progress": 100}))
                state["events"].put(("done", f"Imported {dest} into the CineMotion bin"))
            except GenerationCancelled:
                state["events"].put(("stopped", None))
            except Exception as error:
                if state["stop"].is_set():
                    state["events"].put(("stopped", None))
                else:
                    state["events"].put(("error", (error, traceback.format_exc())))

        log("Submitting generation...")
        if state.get("moving"):
            refresh_image_progress(stage=moving_effect_stage_label(1), percent=8)
        else:
            refresh_image_progress(stage="Grabbing frames", percent=12)
        start_worker(worker)

    def approve_preview(_event=None):
        if not state.get("previewing"):
            return
        try:
            bridge.require_project()
        except Exception as error:
            log(f"Not sent to Kling: {error}. Open it, then approve")
            return
        pending = state.get("pending_effects") or {}
        job_id = state.get("preview_job")
        end_path = state.get("preview_end")
        start_path = pending.get("start_path") or state.get("before")
        settings = current_settings(TAB_EFFECTS)

        def progress(task):
            state["events"].put(("progress", task))

        def worker():
            try:
                client = state.get("client") or CineMotionClient()
                state["client"] = client
                if job_id:
                    result = client.continue_moving_twilight(
                        job_id, on_progress=progress, should_stop=state["stop"].is_set
                    )
                    label = pending.get("preset") or "day-to-night"
                else:
                    result = client.generate(
                        start_path=start_path,
                        end_path=end_path,
                        feature="transition",
                        duration=pending.get("duration") or settings["duration"],
                        resolution=pending.get("resolution") or settings["resolution"],
                        mode=pending.get("mode") or settings["mode"],
                        model=pending.get("model") or settings["model"],
                        movement=pending.get("preset") or "day-to-night",
                        transition=pending.get("preset") or "day-to-night",
                        season_pair=pending.get("season_pair") or "summer-autumn",
                        workflow="two-frame",
                        custom_prompt=pending.get("custom_prompt") or "",
                        on_progress=progress,
                        should_stop=state["stop"].is_set,
                    )
                    label = pending.get("preset") or "day-to-night"
                dest = import_result(client, result, "transition", label, start_path, settings["append"])
                state["events"].put(("done", f"Imported {dest} into the CineMotion bin"))
            except GenerationCancelled:
                state["events"].put(("stopped", None))
            except Exception as error:
                if state["stop"].is_set():
                    state["events"].put(("stopped", None))
                else:
                    state["events"].put(("error", (error, traceback.format_exc())))

        log("Sending approved end frame to Kling...")
        start_worker(worker)

    def regenerate_preview(_event=None):
        if not state.get("previewing"):
            return
        custom = _line_text(_item(items, "CustomPrompt"), "")
        job_id = state.get("preview_job")
        pending = state.get("pending_effects") or {}
        shown = {"start": state.get("preview_start"), "end": state.get("preview_end")}

        def worker():
            try:
                client = state.get("client") or CineMotionClient()
                state["client"] = client
                folder = os.path.join(bridge.output_dir(), "frames")
                if job_id:
                    status = client.regenerate_moving_twilight_end_frame(job_id, custom)
                    start_dest = unique_frame_path(folder, "preview", "start")
                    end_dest = unique_frame_path(folder, "preview", "end")
                    frames = client.download_preview_frames(status, start_dest, end_dest)
                    state["events"].put(("preview", {"start": frames["start"], "end": frames["end"], "jobId": job_id}))
                else:
                    dest = unique_frame_path(folder, pending.get("preset") or "effect", "ai-end").replace(".png", ".jpg")
                    generated = client.generate_end_frame(
                        pending.get("start_path") or state.get("before"),
                        dest,
                        transition=pending.get("preset") or "day-to-night",
                        season_pair=pending.get("season_pair") or "summer-autumn",
                        custom_prompt=custom,
                    )
                    pending["custom_prompt"] = custom
                    state["events"].put(("preview", {"start": pending.get("start_path") or state.get("before"), "end": generated["path"], "jobId": None}))
            except Exception as error:
                # Keep the image already made; the clip behind it cost credits.
                state["events"].put(("log", f"Regenerate failed: {error}"))
                state["events"].put(("preview", {**shown, "jobId": job_id}))

        start_worker(worker)

    def cancel_preview(_event=None):
        client = state.get("client")
        if client is not None and state.get("preview_job"):
            try:
                client.last_job_id = state.get("preview_job")
                client.cancel_active_job()
            except Exception:
                pass
        clear_preview()
        finish_run(stage="Cancelled", percent=0)
        log("Preview cancelled")

    def generate_batch(retry=False):
        if state["running"] or state["previewing"]:
            return
        try:
            if project_changed_before_run():
                return
        except Exception as error:
            log(f"Batch failed: {error}")
            return
        items_to_run = state.get("batch_failed") if retry else update_batch_count()
        if retry:
            items_to_run = [{
                "name": item.get("name"),
                "path": item.get("path"),
                "clip": item.get("clip"),
                "kind": item.get("kind"),
                "in_frame": item.get("in_frame"),
                "out_frame": item.get("out_frame"),
            } for item in items_to_run]
        mode = current_batch_mode()
        if not items_to_run:
            log("No video clips found in the selected bin" if mode == BATCH_MODE_VIDEO else "No stills found in the selected bin")
            return
        settings = current_settings(TAB_BATCH)
        movement = _combo_text(_item(items, "BatchMove"), "dolly-forward")
        preset_label = _combo_text(_item(items, "BatchEffect"), DEFAULT_EFFECT_PRESET_LABEL)
        preset = normalize_effect_preset(preset_label)
        season_pair = season_pair_for_preset(preset_label)
        custom = _line_text(_item(items, "BatchPrompt"), "")
        output_bin = _line_text(_item(items, "BatchOutputBin"), "CineMotion")

        def worker():
            results = []
            try:
                client = CineMotionClient()
                state["client"] = client

                def process_one(item, index, total):
                    raise_if_stopped(state["stop"].is_set)
                    bridge.require_project()
                    state["events"].put(("batch", {"label": batch_progress_label(index - 1, total)}))
                    start_path = item["path"]
                    duration = settings["duration"]
                    if mode == BATCH_MODE_IMAGE_MOVE:
                        result = client.generate(
                            start_path=start_path,
                            feature="transition",
                            duration=duration,
                            resolution=settings["resolution"],
                            mode=settings["mode"],
                            model=settings["model"],
                            movement=preset,
                            transition=preset,
                            season_pair=season_pair,
                            workflow="generated-end-frame",
                            custom_prompt=custom,
                            timelapse_motion=normalize_camera_move(movement) or "dolly-forward",
                            on_progress=lambda task: state["events"].put(("progress", task)),
                            should_stop=state["stop"].is_set,
                        )
                        label = preset
                        feature = "transition"
                    elif mode in {BATCH_MODE_STATIC, BATCH_MODE_VIDEO, "AI Effect"}:
                        folder = os.path.join(bridge.output_dir(), "frames")
                        end_source = start_path
                        if mode == BATCH_MODE_VIDEO:
                            clip = item.get("clip")
                            source = bridge.media_pool_source(clip) if clip is not None else None
                            if source is None:
                                raise ResolveBridgeError(f"Could not read video clip {item.get('name')}")
                            frames = bridge.grab_source_frames(folder, source)
                            start_path = frames.get("before")
                            end_source = frames.get("after") or start_path
                            auto = bridge.source_duration_seconds(source)
                            if auto:
                                duration = clamp_duration(auto, settings["model"])
                        dest = unique_frame_path(folder, item.get("name") or "still", "ai-end").replace(".png", ".jpg")
                        generated = client.generate_end_frame(
                            end_source,
                            dest,
                            transition=preset,
                            season_pair=season_pair,
                            custom_prompt=custom,
                            should_stop=state["stop"].is_set,
                        )
                        end_path = generated["path"]
                        result = client.generate(
                            start_path=start_path,
                            end_path=end_path,
                            feature="transition",
                            duration=duration,
                            resolution=settings["resolution"],
                            mode=settings["mode"],
                            model=settings["model"],
                            movement=preset,
                            transition=preset,
                            season_pair=season_pair,
                            workflow="two-frame",
                            custom_prompt=custom,
                            timelapse_motion="none",
                            on_progress=lambda task: state["events"].put(("progress", task)),
                            should_stop=state["stop"].is_set,
                        )
                        label = preset
                        feature = "transition"
                    else:
                        result = client.generate(
                            start_path=start_path,
                            feature="camera",
                            duration=duration,
                            resolution=settings["resolution"],
                            mode=settings["mode"],
                            model=settings["model"],
                            movement=movement,
                            on_progress=lambda task: state["events"].put(("progress", task)),
                            should_stop=state["stop"].is_set,
                        )
                        label = movement
                        feature = "camera"
                    return import_result(
                        client, result, feature, label, start_path, append=False, bin_name=output_bin
                    )

                results = run_batch(
                    items_to_run,
                    process_one,
                    should_stop=state["stop"].is_set,
                    on_progress=lambda payload: state["events"].put(("batch", payload)),
                )
                state["events"].put(("batch", {"label": batch_progress_label(len(results), len(items_to_run)), "results": results}))
                state["events"].put(("done", summarize_results(results)))
            except GenerationCancelled:
                state["events"].put(("batch", {"results": results}))
                state["events"].put(("stopped", None))
            except Exception as error:
                if state["stop"].is_set():
                    state["events"].put(("stopped", None))
                else:
                    state["events"].put(("error", (error, traceback.format_exc())))

        log("Starting batch...")
        start_worker(worker)

    def stop(_event=None):
        if not state["running"] and not state["previewing"]:
            return
        state["stop"].set()
        client = state.get("client")
        cancel = getattr(client, "cancel_active_job", None) if client is not None else None
        if callable(cancel):
            try:
                cancel()
            except Exception:
                pass
        log("Stopping generation...")

    def on_timeout(_event=None):
        drain_events()

    def pump(_event=None):
        if drain_events():
            return
        if state["running"]:
            schedule_pump()

    def close(_event=None):
        if state["running"]:
            state["stop"].set()
        persist()
        finish_run()
        ramp_panel.close()
        dispatcher.ExitLoop()

    def on_tab_changed(_event=None):
        tabs_widget = _item(items, "Tabs")
        index = None
        # Prefer the TabBar event index. Resolve 21.2 stack index reads can be offset.
        if isinstance(_event, dict):
            if _event.get("Index") is not None:
                index = _event.get("Index")
            elif _event.get("index") is not None:
                index = _event.get("index")
        if index is None:
            index = getattr(tabs_widget, "CurrentIndex", None)
        if index is None:
            index = state["tab"]
        try:
            index = int(index)
        except (TypeError, ValueError):
            index = state["tab"]
        if index not in range(len(TAB_LABELS)):
            index = state["tab"]
        set_tab(index)
        try:
            follow_project()
        except Exception as error:
            log(f"Could not read the open project: {error}")
        update_source_placeholders()
        sync_effect_controls()
        if index == TAB_CAMERA and source_is_timeline(state.get("source")) and not state["previewing"]:
            clear_loaded_source()
        if index in (TAB_CAMERA, TAB_EFFECTS) and not state["running"]:
            refresh_source()
        if index == TAB_RAMPS:
            ramp_check()

    ramp_panel = RampPanel(lambda: ResolveBridge(resolve))
    if _item(items, "RampInPlace") is not None:
        items["RampInPlace"].Checked = bool(prefs.get("ramp_in_place", True))
    if _item(items, "RampWholeClip") is not None:
        items["RampWholeClip"].Checked = bool(prefs.get("ramp_whole_clip", False))

    def ramp_action(action, target="RampCut"):
        if state["running"]:
            set_widget_text(_item(items, target), "Wait for the current generation to finish.")
            return
        ramp_panel.in_place = ramp_in_place()
        try:
            message = action()
        except ResolveBridgeError as error:
            message = str(error)
        except Exception as error:
            message = f"Speed ramp failed: {error}"
            log(message)
        set_widget_text(_item(items, target), message)
        set_text_edit(_item(items, "RampList"), ramp_panel.list_text())

    def ramp_values_key():
        # Keyframe means something else for whole clips, so each has its own values.
        return "ramp_whole" if ramp_whole_clip() else "ramp"

    def show_ramp_settings():
        values = state[ramp_values_key()]
        ramp_panel.settings = settings_from_values(values, ramp_whole_clip())
        for field, value in zip(RAMP_FIELDS, values):
            set_widget_text(_item(items, field), format_frames(value))

    def change_ramp_settings(values):
        values = [parse_frames(format_frames(value)) for value in values]
        changed = values != state[ramp_values_key()]
        state[ramp_values_key()] = values
        show_ramp_settings()
        if changed:
            persist()
            ramp_action(ramp_panel.check)

    def ramp_typed(_event=None):
        change_ramp_settings([parse_frames(_line_text(_item(items, field), "0")) for field in RAMP_FIELDS])

    def ramp_step(index, amount):
        def step(_event=None):
            values = [parse_frames(_line_text(_item(items, field), "0")) for field in RAMP_FIELDS]
            values[index] += amount
            change_ramp_settings(values)

        return step

    def ramp_reset(_event=None):
        change_ramp_settings([0, 0, 0, 0])

    def ramp_check(_event=None):
        ramp_typed()
        ramp_action(ramp_panel.check)

    def ramp_add(_event=None):
        ramp_typed()
        ramp_action(ramp_panel.add)

    def ramp_clear(_event=None):
        ramp_panel.clear()
        set_text_edit(_item(items, "RampList"), ramp_panel.list_text())

    def ramp_redo(_event=None):
        def run():
            message = ramp_panel.redo()
            log(message)
            return message

        ramp_typed()
        ramp_action(run, target="RampStatus")

    def ramp_mode(_event=None):
        ramp_typed()
        persist()
        ramp_action(ramp_panel.check)

    def ramp_whole_mode(_event=None):
        show_ramp_settings()
        persist()
        ramp_action(ramp_panel.check)

    def ramp_apply(_event=None):
        ramp_typed()

        def run():
            done, message = ramp_panel.apply()
            if done:
                log(message)
            return message

        ramp_action(run, target="RampStatus")

    def on_model_changed(_event=None):
        if state["running"]:
            return
        model_name = _combo_text(_item(items, "Model"), DEFAULT_DURATION_MODEL)
        configure_duration_widget(items, model_name, state["duration_kind"], "Duration", "DurationLabel")
        configure_duration_widget(items, model_name, state["duration_kind"], "EffectsDuration", "EffectsDurationLabel")
        configure_duration_widget(items, model_name, state["duration_kind"], "BatchDuration", "BatchDurationLabel")
        persist()

    def clamp_duration_fields(_event=None):
        if state["running"]:
            return
        model_name = _combo_text(_item(items, "Model"), DEFAULT_DURATION_MODEL)
        configure_duration_widget(items, model_name, state["duration_kind"], "Duration", "DurationLabel")
        configure_duration_widget(items, model_name, state["duration_kind"], "EffectsDuration", "EffectsDurationLabel")
        configure_duration_widget(items, model_name, state["duration_kind"], "BatchDuration", "BatchDurationLabel")
        persist()

    try:
        dispatcher.On.Timeout = on_timeout
    except Exception:
        try:
            dispatcher.On["Timeout"] = on_timeout
        except Exception:
            pass

    window.On.CineMotionWin.Close = close
    for button_id, handler in (
        ("Generate", generate_camera),
        ("EffectsGenerate", generate_effects),
        ("BatchGenerate", lambda _e=None: generate_batch(False)),
        ("RetryFailed", lambda _e=None: generate_batch(True)),
        ("Stop", stop),
        ("EffectsStop", stop),
        ("BatchCancel", stop),
        ("Close", close),
        ("EffectsClose", close),
        ("BatchClose", close),
        ("RampCheck", ramp_check),
        ("RampAdd", ramp_add),
        ("RampClear", ramp_clear),
        ("RampApply", ramp_apply),
        ("RampRedo", ramp_redo),
        ("RampInPlace", ramp_mode),
        ("RampWholeClip", ramp_whole_mode),
        ("RampReset", ramp_reset),
        *((f"{field}Down", ramp_step(index, -1)) for index, field in enumerate(RAMP_FIELDS)),
        *((f"{field}Up", ramp_step(index, 1)) for index, field in enumerate(RAMP_FIELDS)),
        ("RampClose", close),
        ("Pump", pump),
        ("RefreshSource", refresh_source),
        ("EffectsRefreshSource", refresh_source),
        ("BrowseSource", browse_still),
        ("EffectsBrowseSource", browse_still),
        ("ApprovePreview", approve_preview),
        ("RegeneratePreview", regenerate_preview),
        ("CancelPreview", cancel_preview),
        ("BatchRefresh", refresh_bins),
    ):
        try:
            getattr(window.On, button_id).Clicked = handler
        except Exception:
            pass
    def bind_tab_handler():
        tabs_on = getattr(window.On, "Tabs", None)
        if tabs_on is None:
            return
        # Fusion TabBar fires CurrentChanged; ComboBox fallback uses CurrentIndexChanged.
        for event_name in ("CurrentChanged", "CurrentIndexChanged", "TabBarClicked"):
            try:
                setattr(tabs_on, event_name, on_tab_changed)
            except Exception:
                try:
                    tabs_on[event_name] = on_tab_changed
                except Exception:
                    pass

    bind_tab_handler()
    try:
        window.On.EffectPreset.CurrentIndexChanged = lambda _e=None: sync_effect_controls()
        def on_effects_workflow_changed(_event=None):
            update_source_placeholders()
            sync_effect_controls()
            update_thumbs()
            workflow = current_effect_workflow()
            if source_needs_workflow_refresh(state.get("source"), workflow):
                refresh_source()
            source = state.get("source")
            if source and not source_matches_effect_workflow(source, workflow):
                state["source"] = None
                state["before"] = None
                state["after"] = None
                update_source_placeholders()
                update_thumbs()

        window.On.EffectsWorkflow.CurrentIndexChanged = on_effects_workflow_changed
        window.On.Model.CurrentIndexChanged = on_model_changed
        for duration_id in ("Duration", "EffectsDuration", "BatchDuration"):
            duration_on = getattr(window.On, duration_id, None)
            if duration_on is None:
                continue
            for event_name in ("EditingFinished", "ReturnPressed"):
                try:
                    setattr(duration_on, event_name, clamp_duration_fields)
                except Exception:
                    try:
                        duration_on[event_name] = clamp_duration_fields
                    except Exception:
                        pass
        for field in RAMP_FIELDS:
            field_on = getattr(window.On, field, None)
            for event_name in ("EditingFinished", "ReturnPressed"):
                try:
                    setattr(field_on, event_name, ramp_typed)
                except Exception:
                    pass
        window.On.BatchBin.CurrentIndexChanged = lambda _e=None: update_batch_count()
        window.On.BatchMode.CurrentIndexChanged = lambda _e=None: (sync_batch_controls(), update_batch_count())
        window.On.PreviewCheck.Clicked = lambda _e=None: set_preview_panel_visible()
    except Exception:
        pass

    show_ramp_settings()
    refresh_bins()
    update_thumbs()
    refresh_source()
    sync_effect_controls()
    apply_window_layout(window)
    window.Show()
    apply_window_layout(window)
    state["shown"] = True
    set_preview_panel_visible()
    configure_duration_widget(items, model, duration_kind, "Duration", "DurationLabel")
    configure_duration_widget(items, model, duration_kind, "EffectsDuration", "EffectsDurationLabel")
    configure_duration_widget(items, model, duration_kind, "BatchDuration", "BatchDurationLabel")
    dispatcher.RunLoop()
    window.Hide()
