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

from .client import CineMotionClient
from .kling import (
    GenerationCancelled,
    clamp_duration,
    duration_bounds,
    duration_label,
    raise_if_stopped,
)
from .media import allocate_clip_path
from .prompts import (
    DEFAULT_TIMELAPSE_MOTION_LABEL,
    LISTED_CAMERA_MOVES,
    SEASON_PAIRS,
    TIMELAPSE_MOTION_LABELS,
    TRANSITIONS,
    normalize_timelapse_motion,
)
from .resolve_bridge import ResolveBridge, ResolveBridgeError

APPEND_TO_TIMELINE_DEFAULT = True
PROGRESS_BAR_WIDTH = 28
PROGRESS_KIND_NATIVE = "native"
PROGRESS_KIND_LABEL = "label"
DURATION_KIND_SPIN = "spin"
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


def set_generation_controls(items, running):
    """Disable generation inputs while a run is active; Stop is enabled only then."""
    for widget_id in GENERATION_CONTROL_IDS:
        set_widget_enabled(_item(items, widget_id), not running)
    set_widget_enabled(_item(items, "Stop"), running)
    set_widget_enabled(_item(items, "Close"), True)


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
    stage_text = str(stage or "Idle").strip() or "Idle"
    elapsed = max(0, int(elapsed_seconds or 0))
    return f"{stage_text}  ·  {elapsed}s  ·  {clamp_progress(percent)}%"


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


def native_duration_spin_available(ui):
    return callable(getattr(ui, "SpinBox", None))


def duration_widget_candidates(ui):
    kinds = []
    if native_duration_spin_available(ui):
        kinds.append(DURATION_KIND_SPIN)
    kinds.append(DURATION_KIND_COMBO)
    return kinds


def duration_field_label(model=DEFAULT_DURATION_MODEL):
    return f"Duration ({duration_label(model)})"


def duration_combo_items(model=DEFAULT_DURATION_MODEL):
    return [str(value) for value in duration_bounds(model)["allowed"]]


def duration_spin_attrs(model=DEFAULT_DURATION_MODEL):
    bounds = duration_bounds(model)
    return {
        "ID": "Duration",
        "Minimum": bounds["min"],
        "Maximum": bounds["max"],
        "Value": bounds["default"],
        "SingleStep": 1,
        "Suffix": "s",
        "Weight": 0.2,
    }


def _duration_widget_element(ui, kind, model=DEFAULT_DURATION_MODEL):
    if kind == DURATION_KIND_SPIN:
        factory = getattr(ui, "SpinBox", None)
        if not callable(factory):
            raise RuntimeError("Fusion UIManager SpinBox is unavailable")
        return factory(duration_spin_attrs(model))
    return ui.ComboBox({"ID": "Duration", "Weight": 0.2})


def read_duration_widget(widget, model=DEFAULT_DURATION_MODEL):
    if widget is None:
        return duration_bounds(model)["default"]
    combo_like = hasattr(widget, "AddItems") or getattr(widget, "kind", None) == "ComboBox"
    if combo_like:
        text = getattr(widget, "CurrentText", None)
        if text not in (None, ""):
            return clamp_duration(text, model)
    value = getattr(widget, "Value", None)
    if value not in (None, ""):
        try:
            return clamp_duration(int(value), model)
        except (TypeError, ValueError):
            pass
    text = getattr(widget, "CurrentText", None)
    if text not in (None, ""):
        return clamp_duration(text, model)
    return duration_bounds(model)["default"]


def configure_duration_widget(items, model, kind=DURATION_KIND_SPIN):
    bounds = duration_bounds(model)
    widget = _item(items, "Duration")
    label = _item(items, "DurationLabel")
    set_widget_text(label, duration_field_label(model))
    if widget is None:
        return bounds["default"]
    current = read_duration_widget(widget, model)
    clamped = clamp_duration(current, model)
    if kind == DURATION_KIND_COMBO or not native_duration_spin_available_widget(widget):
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
    try:
        widget.Minimum = bounds["min"]
        widget.Maximum = bounds["max"]
        widget.Value = clamped
        widget.SingleStep = 1
        widget.Suffix = "s"
    except Exception:
        try:
            widget["Minimum"] = bounds["min"]
            widget["Maximum"] = bounds["max"]
            widget["Value"] = clamped
        except Exception:
            pass
    return clamped


def native_duration_spin_available_widget(widget):
    if widget is None:
        return False
    kind = getattr(widget, "kind", None)
    if kind == "SpinBox":
        return True
    if kind == "ComboBox" or hasattr(widget, "AddItems"):
        return False
    return hasattr(widget, "Value")


def progress_widget_candidates(ui):
    kinds = []
    if native_progress_bar_available(ui):
        kinds.append(PROGRESS_KIND_NATIVE)
    kinds.append(PROGRESS_KIND_LABEL)
    return kinds


def _progress_bar_element(ui, kind):
    if kind == PROGRESS_KIND_NATIVE:
        factory = getattr(ui, "ProgressBar", None)
        if not callable(factory):
            raise RuntimeError("Fusion UIManager ProgressBar is unavailable")
        return factory({
            "ID": "Progress",
            "Minimum": 0,
            "Maximum": 100,
            "Value": 0,
            "Weight": 0,
        })
    return ui.Label({
        "ID": "Progress",
        "Text": progress_bar_text(0),
        "Weight": 0,
    })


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


def apply_progress(items, kind, percent, status_text):
    percent = clamp_progress(percent)
    set_widget_text(_item(items, "ProgressStatus"), status_text)
    bar = _item(items, "Progress")
    if kind == PROGRESS_KIND_NATIVE:
        set_widget_value(bar, percent)
        return percent
    set_widget_text(bar, progress_bar_text(percent))
    return percent


def reset_progress(items, kind, stage="Idle"):
    return apply_progress(items, kind, 0, progress_status_label(stage, 0, 0))


def build_main_layout(ui, progress_kind=PROGRESS_KIND_LABEL, duration_kind=None):
    if duration_kind is None:
        duration_kind = DURATION_KIND_SPIN if native_duration_spin_available(ui) else DURATION_KIND_COMBO
    return [
        ui.VGroup({"Spacing": 8}, [
            ui.Label({"Text": "High Sierra Media  ·  Kling camera moves, transitions, and timelapse", "Weight": 0}),
            ui.HGroup({"Weight": 0}, [
                ui.Label({"Text": "Feature", "Weight": 0.3}),
                ui.ComboBox({"ID": "Feature", "Weight": 0.7}),
            ]),
            ui.HGroup({"Weight": 0}, [
                ui.Label({"Text": "Camera move", "Weight": 0.3}),
                ui.ComboBox({"ID": "Move", "Weight": 0.7}),
            ]),
            ui.HGroup({"Weight": 0}, [
                ui.Label({"Text": "Transition", "Weight": 0.3}),
                ui.ComboBox({"ID": "Transition", "Weight": 0.7}),
            ]),
            ui.HGroup({"ID": "TimelapseMotionRow", "Weight": 0}, [
                ui.Label({"ID": "TimelapseMotionLabel", "Text": "Camera Motion", "Weight": 0.3}),
                ui.ComboBox({"ID": "TimelapseMotion", "Weight": 0.7}),
            ]),
            ui.HGroup({"Weight": 0}, [
                ui.Label({"Text": "Season pair", "Weight": 0.3}),
                ui.ComboBox({"ID": "Season", "Weight": 0.7}),
            ]),
            ui.HGroup({"Weight": 0}, [
                ui.Label({"Text": "Frame source", "Weight": 0.3}),
                ui.ComboBox({"ID": "Source", "Weight": 0.7}),
            ]),
            ui.HGroup({"Weight": 0}, [
                ui.Label({"Text": "Still workflow", "Weight": 0.3}),
                ui.ComboBox({"ID": "Workflow", "Weight": 0.7}),
            ]),
            ui.HGroup({"Weight": 0}, [
                ui.Label({"ID": "DurationLabel", "Text": duration_field_label(), "Weight": 0.4}),
                _duration_widget_element(ui, duration_kind),
                ui.ComboBox({"ID": "Resolution", "Weight": 0.2}),
                ui.ComboBox({"ID": "Mode", "Weight": 0.2}),
            ]),
            ui.HGroup({"Weight": 0}, [
                ui.Label({"Text": "Kling model", "Weight": 0.3}),
                ui.ComboBox({"ID": "Model", "Weight": 0.7}),
            ]),
            ui.CheckBox(append_checkbox_attrs()),
            ui.Label({"ID": "ProgressStatus", "Text": progress_status_label("Idle", 0, 0), "Weight": 0}),
            _progress_bar_element(ui, progress_kind),
            ui.TextEdit({"ID": "Log", "ReadOnly": True, "Weight": 1}),
            ui.HGroup({"Weight": 0}, [
                ui.Button({"ID": "Grab", "Text": "Grab Frames"}),
                ui.Button({"ID": "Generate", "Text": "Generate"}),
                ui.Button({"ID": "Stop", "Text": "Stop", "Enabled": False}),
                ui.Button({"ID": "Close", "Text": "Close"}),
            ]),
            ui.Button({"ID": "Pump", "Text": "", "Hidden": True, "Weight": 0}),
        ]),
    ]


def create_main_window(dispatcher, ui):
    """Create the plugin window, falling back if Fusion rejects ProgressBar or SpinBox."""
    last_error = None
    for progress_kind in progress_widget_candidates(ui):
        for duration_kind in duration_widget_candidates(ui):
            try:
                window = dispatcher.AddWindow(
                    {"ID": "CineMotionWin", "WindowTitle": "CineMotion for Resolve", "Geometry": [200, 120, 560, 800]},
                    build_main_layout(ui, progress_kind, duration_kind),
                )
                window._cinemotion_duration_kind = duration_kind
                return window, progress_kind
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

    camera_ids = list(LISTED_CAMERA_MOVES)
    transition_ids = list(TRANSITIONS.keys())
    season_ids = list(SEASON_PAIRS.keys())

    window, progress_kind = create_main_window(dispatcher, ui)
    duration_kind = getattr(window, "_cinemotion_duration_kind", None) or (
        DURATION_KIND_SPIN if native_duration_spin_available(ui) else DURATION_KIND_COMBO
    )

    items = window.GetItems()
    items["Feature"].AddItems(["camera", "transition", "timelapse"])
    items["Move"].AddItems(camera_ids)
    items["Transition"].AddItems(transition_ids)
    items["TimelapseMotion"].AddItems(list(TIMELAPSE_MOTION_LABELS))
    items["TimelapseMotion"].CurrentText = DEFAULT_TIMELAPSE_MOTION_LABEL
    items["Season"].AddItems(season_ids)
    items["Source"].AddItems(["playhead", "in-out", "selected-clips", "media-pool"])
    items["Workflow"].AddItems(["single-frame", "generated-end-frame", "two-frame"])
    items["Resolution"].AddItems(["480p", "720p", "1080p", "4k"])
    items["Mode"].AddItems(["pro", "standard"])
    items["Model"].AddItems(["kling-4.0", "kling-4.5-preview", "kling-4.0-flash", "kling-3.0", "kling-v3", "kling-2.6"])
    items["Model"].CurrentText = DEFAULT_DURATION_MODEL
    configure_duration_widget(items, items["Model"].CurrentText or DEFAULT_DURATION_MODEL, duration_kind)
    items["Append"].Checked = APPEND_TO_TIMELINE_DEFAULT
    set_generation_controls(items, running=False)

    state = {
        "before": None,
        "after": None,
        "running": False,
        "stop": threading.Event(),
        "events": queue.Queue(),
        "worker": None,
        "timer": None,
        "progress_kind": progress_kind,
        "duration_kind": duration_kind,
        "progress": 0,
        "stage": "Idle",
        "started_at": None,
        "last_task": None,
        "client": None,
    }
    reset_progress(items, progress_kind, stage="Idle")

    def sync_timelapse_motion_controls():
        feature = items["Feature"].CurrentText
        transition = items["Transition"].CurrentText
        enabled = (not state["running"]) and feature == "transition" and transition == "day-to-night"
        set_widget_enabled(_item(items, "TimelapseMotion"), enabled)
        set_widget_enabled(_item(items, "TimelapseMotionLabel"), enabled)

    sync_timelapse_motion_controls()

    def log(message):
        append_log_line(items["Log"], message)

    def elapsed_seconds():
        started = state.get("started_at")
        if not started:
            return 0
        return max(0, int(time.time() - started))

    def refresh_progress(task=None, stage=None, percent=None):
        if task is not None:
            state["last_task"] = task
        if stage:
            state["stage"] = stage
        if percent is None:
            percent = estimate_display_progress(
                state.get("last_task"),
                state.get("started_at"),
                last_percent=state.get("progress") or 0,
            )
        else:
            percent = clamp_progress(percent)
            if percent < 100:
                percent = max(state.get("progress") or 0, percent)
        state["progress"] = percent
        apply_progress(
            items,
            state["progress_kind"],
            percent,
            progress_status_label(state.get("stage"), elapsed_seconds(), percent),
        )
        return percent

    def snapshot_generate_request():
        feature = items["Feature"].CurrentText
        workflow = items["Workflow"].CurrentText
        source = items["Source"].CurrentText
        end_path = state["after"] if workflow == "two-frame" or source in {"in-out", "selected-clips"} else None
        move = items["Move"].CurrentText
        transition = items["Transition"].CurrentText
        return {
            "start_path": state["before"],
            "end_path": end_path,
            "feature": feature,
            "duration": read_duration_widget(items["Duration"], items["Model"].CurrentText),
            "resolution": items["Resolution"].CurrentText,
            "mode": items["Mode"].CurrentText,
            "model": items["Model"].CurrentText,
            "movement": move,
            "transition": transition,
            "season_pair": items["Season"].CurrentText,
            "workflow": workflow,
            "timelapse_motion": normalize_timelapse_motion(
                items["TimelapseMotion"].CurrentText or DEFAULT_TIMELAPSE_MOTION_LABEL
            ) or "dolly-forward",
            "append": bool(items["Append"].Checked),
            "source_path": state["before"],
            "clip_label": move or transition,
        }

    def finish_run(stage="Idle", percent=0):
        state["running"] = False
        timer = state.get("timer")
        if timer is not None:
            try:
                timer.Stop()
            except Exception:
                pass
        state["stage"] = stage
        state["progress"] = clamp_progress(percent)
        if percent >= 100:
            apply_progress(
                items,
                state["progress_kind"],
                100,
                progress_status_label(stage, elapsed_seconds(), 100),
            )
        else:
            reset_progress(items, state["progress_kind"], stage=stage)
            state["progress"] = 0
        state["started_at"] = None
        state["last_task"] = None
        set_generation_controls(items, running=False)
        sync_timelapse_motion_controls()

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
                refresh_progress(task=task, stage=status)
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
                if details:
                    log(details)
                finished = True
                outcome = "error"
        if finished:
            if outcome == "done":
                finish_run(stage="Complete", percent=100)
            elif outcome == "stopped":
                finish_run(stage="Stopped", percent=0)
            else:
                finish_run(stage="Failed", percent=0)
        elif state["running"]:
            refresh_progress()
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

    def grab(_event=None):
        if state["running"]:
            return
        try:
            folder = os.path.join(bridge.output_dir(), "frames")
            source = items["Source"].CurrentText
            if source == "media-pool":
                paths = bridge.selected_media_paths()
                if not paths:
                    raise ResolveBridgeError("Select a still or image in the Media Pool")
                state["before"] = paths[0]
                state["after"] = paths[1] if len(paths) > 1 else None
            elif source == "playhead":
                frames = bridge.grab_before_after(folder, mode="playhead")
                state["before"] = frames["before"]
                state["after"] = None
            else:
                frames = bridge.grab_before_after(folder, mode=source)
                state["before"] = frames["before"]
                state["after"] = frames["after"]
            log(f"Before: {state['before']}")
            if state["after"]:
                log(f"After: {state['after']}")
        except Exception as error:
            log(f"Grab failed: {error}")

    def generate(_event=None):
        if state["running"]:
            return
        try:
            if not state["before"]:
                grab()
            if not state["before"]:
                raise ResolveBridgeError("Grab a source frame first")
            request = snapshot_generate_request()
        except Exception as error:
            log(f"Generate failed: {error}")
            log(traceback.format_exc())
            return

        state["running"] = True
        state["stop"].clear()
        state["started_at"] = time.time()
        state["progress"] = 0
        state["last_task"] = None
        state["stage"] = "Submitting"
        reset_progress(items, progress_kind, stage="Submitting")
        refresh_progress(stage="Submitting", percent=4)
        set_generation_controls(items, running=True)
        sync_timelapse_motion_controls()
        log("Submitting generation...")

        logged_provider = {"value": None}

        def progress(task):
            provider = (task or {}).get("endFrameProvider")
            if provider and logged_provider["value"] != provider:
                logged_provider["value"] = provider
                state["events"].put(("log", f"End frame generated with {provider}"))
            state["events"].put(("progress", task))

        def worker():
            try:
                client = CineMotionClient()
                state["client"] = client
                result = client.generate(
                    start_path=request["start_path"],
                    end_path=request["end_path"],
                    feature=request["feature"],
                    duration=request["duration"],
                    resolution=request["resolution"],
                    mode=request["mode"],
                    model=request["model"],
                    movement=request["movement"],
                    transition=request["transition"],
                    season_pair=request["season_pair"],
                    workflow=request["workflow"],
                    timelapse_motion=request["timelapse_motion"] if request["feature"] == "transition" else None,
                    on_progress=progress,
                    should_stop=state["stop"].is_set,
                )
                raise_if_stopped(state["stop"].is_set)
                video_url = result.get("videoUrl")
                if result.get("endFrameProvider") and logged_provider["value"] != result.get("endFrameProvider"):
                    state["events"].put(("log", f"End frame generated with {result.get('endFrameProvider')}"))
                if not video_url:
                    raise RuntimeError(result.get("error") or "No video URL returned")
                dest = allocate_clip_path(
                    bridge.output_dir(),
                    request["feature"],
                    request["clip_label"],
                    source_path=request.get("source_path"),
                )
                state["events"].put(("progress", {"status": "downloading", "progress": 96}))
                dest = client.download_video(
                    video_url,
                    dest,
                    should_stop=state["stop"].is_set,
                    log=lambda message: state["events"].put(("log", message)),
                )
                raise_if_stopped(state["stop"].is_set)
                state["events"].put(("log", f"Downloaded {dest}"))
                bridge.import_clip(dest, append=request["append"])
                state["events"].put(("progress", {"status": "completed", "progress": 100}))
                state["events"].put(("done", f"Imported {dest} into the CineMotion bin"))
            except GenerationCancelled:
                state["events"].put(("stopped", None))
            except Exception as error:
                if state["stop"].is_set():
                    state["events"].put(("stopped", None))
                else:
                    state["events"].put(("error", (error, traceback.format_exc())))

        worker_thread = threading.Thread(target=worker, name="CineMotionGenerate", daemon=True)
        state["worker"] = worker_thread
        worker_thread.start()
        start_progress_pump()

    def stop(_event=None):
        if not state["running"]:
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
        finish_run()
        dispatcher.ExitLoop()

    try:
        dispatcher.On.Timeout = on_timeout
    except Exception:
        try:
            dispatcher.On["Timeout"] = on_timeout
        except Exception:
            pass

    def on_feature_or_transition(_event=None):
        if not state["running"]:
            sync_timelapse_motion_controls()

    def on_model_changed(_event=None):
        if state["running"]:
            return
        configure_duration_widget(
            items,
            items["Model"].CurrentText or DEFAULT_DURATION_MODEL,
            state["duration_kind"],
        )

    window.On.CineMotionWin.Close = close
    window.On.Grab.Clicked = grab
    window.On.Generate.Clicked = generate
    window.On.Stop.Clicked = stop
    window.On.Pump.Clicked = pump
    window.On.Close.Clicked = close
    try:
        window.On.Feature.CurrentIndexChanged = on_feature_or_transition
        window.On.Transition.CurrentIndexChanged = on_feature_or_transition
        window.On.Model.CurrentIndexChanged = on_model_changed
    except Exception:
        pass
    window.Show()
    dispatcher.RunLoop()
    window.Hide()
