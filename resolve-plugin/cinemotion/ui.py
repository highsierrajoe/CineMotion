"""UIManager window for the CineMotion Resolve plugin."""

from __future__ import annotations

import builtins
import getpass
import importlib.machinery
import importlib.util
import os
import sys
import traceback

from .client import CineMotionClient
from .prompts import CAMERA_MOVES, TRANSITIONS, SEASON_PAIRS
from .resolve_bridge import ResolveBridge, ResolveBridgeError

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

    camera_ids = list(CAMERA_MOVES.keys())
    transition_ids = list(TRANSITIONS.keys())
    season_ids = list(SEASON_PAIRS.keys())

    window = dispatcher.AddWindow(
        {"ID": "CineMotionWin", "WindowTitle": "CineMotion for Resolve", "Geometry": [200, 120, 560, 720]},
        [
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
                    ui.Label({"Text": "Duration / Resolution / Mode", "Weight": 0.4}),
                    ui.ComboBox({"ID": "Duration", "Weight": 0.2}),
                    ui.ComboBox({"ID": "Resolution", "Weight": 0.2}),
                    ui.ComboBox({"ID": "Mode", "Weight": 0.2}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Kling model", "Weight": 0.3}),
                    ui.ComboBox({"ID": "Model", "Weight": 0.7}),
                ]),
                ui.CheckBox({"ID": "Append", "Text": "Append generated clip to the active timeline", "Weight": 0}),
                ui.TextEdit({"ID": "Log", "ReadOnly": True, "Weight": 1}),
                ui.HGroup({"Weight": 0}, [
                    ui.Button({"ID": "Grab", "Text": "Grab Frames"}),
                    ui.Button({"ID": "Generate", "Text": "Generate"}),
                    ui.Button({"ID": "Close", "Text": "Close"}),
                ]),
            ]),
        ],
    )

    items = window.GetItems()
    items["Feature"].AddItems(["camera", "transition", "timelapse"])
    items["Move"].AddItems(camera_ids)
    items["Transition"].AddItems(transition_ids)
    items["Season"].AddItems(season_ids)
    items["Source"].AddItems(["playhead", "in-out", "selected-clips", "media-pool"])
    items["Workflow"].AddItems(["single-frame", "generated-end-frame", "two-frame"])
    items["Duration"].AddItems(["5", "10"])
    items["Resolution"].AddItems(["480p", "720p", "1080p", "4k"])
    items["Mode"].AddItems(["pro", "standard"])
    items["Model"].AddItems(["kling-4.0", "kling-4.5-preview", "kling-4.0-flash", "kling-3.0", "kling-v3", "kling-2.6"])

    state = {"before": None, "after": None}

    def log(message):
        current = items["Log"].PlainText or ""
        items["Log"].PlainText = (current + "\n" + message).strip()

    def grab(_event=None):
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
        try:
            if not state["before"]:
                grab()
            if not state["before"]:
                raise ResolveBridgeError("Grab a source frame first")
            feature = items["Feature"].CurrentText
            workflow = items["Workflow"].CurrentText
            end_path = state["after"] if workflow == "two-frame" or items["Source"].CurrentText in {"in-out", "selected-clips"} else None
            client = CineMotionClient()
            log("Submitting generation...")

            def progress(task):
                log(f"Status: {task.get('status')} ({task.get('progress', '')})")

            result = client.generate(
                start_path=state["before"],
                end_path=end_path,
                feature=feature,
                duration=int(items["Duration"].CurrentText),
                resolution=items["Resolution"].CurrentText,
                mode=items["Mode"].CurrentText,
                model=items["Model"].CurrentText,
                movement=items["Move"].CurrentText,
                transition=items["Transition"].CurrentText,
                season_pair=items["Season"].CurrentText,
                workflow=workflow,
                on_progress=progress,
            )
            video_url = result.get("videoUrl")
            if not video_url:
                raise RuntimeError(result.get("error") or "No video URL returned")
            dest = os.path.join(bridge.output_dir(), f"{feature}-{items['Move'].CurrentText or items['Transition'].CurrentText}.mp4")
            client.download_video(video_url, dest)
            bridge.import_clip(dest, append=bool(items["Append"].Checked))
            log(f"Imported {dest} into the CineMotion bin")
        except Exception as error:
            log(f"Generate failed: {error}")
            log(traceback.format_exc())

    def close(_event=None):
        dispatcher.ExitLoop()

    window.On.CineMotionWin.Close = close
    window.On.Grab.Clicked = grab
    window.On.Generate.Clicked = generate
    window.On.Close.Clicked = close
    window.Show()
    dispatcher.RunLoop()
    window.Hide()
