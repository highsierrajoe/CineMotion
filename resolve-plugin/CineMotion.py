#!/usr/bin/env python
"""CineMotion DaVinci Resolve script.

Install on macOS:
  ~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/CineMotion.py

Then open Resolve Studio and choose Workspace > Scripts > CineMotion.
Resolve 21.2 executes menu scripts without defining ``__file__``.
"""

# Snapshot host keys before this module defines names of its own.
# Resolve may exec this file with separate globals/locals dicts.
_HOST_LOCAL_KEYS = tuple(sorted(key for key in locals() if not str(key).startswith("__")))
_HOST_GLOBAL_KEYS = tuple(sorted(key for key in globals() if not str(key).startswith("__")))

import builtins
import os
import re
import sys
import traceback

_INJECTED_NAME_RE = re.compile(r"resolve|fusion|fu|bmd|app|comp|script|dvr", re.I)

# Bare-name lookups follow LEGB (locals → globals → builtins) and must run
# at module top-level. globals().get(...) inside a function misses locals
# from exec(code, g, l) and names injected onto builtins.
try:
    _BARE_RESOLVE = resolve
except NameError:
    _BARE_RESOLVE = None
try:
    _BARE_FUSION = fusion
except NameError:
    _BARE_FUSION = None
try:
    _BARE_FU = fu
except NameError:
    _BARE_FU = None
try:
    _BARE_BMD = bmd
except NameError:
    _BARE_BMD = None
try:
    _BARE_APP = app
except NameError:
    _BARE_APP = None
try:
    _BARE_COMP = comp
except NameError:
    _BARE_COMP = None

# getattr(builtins, ...) is inlined here: helper functions cannot see this
# module's names until locals are published into globals.
_INJECTED_RESOLVE = _BARE_RESOLVE if _BARE_RESOLVE is not None else getattr(builtins, "resolve", None)
_INJECTED_FUSION = _BARE_FUSION if _BARE_FUSION is not None else getattr(builtins, "fusion", None)
_INJECTED_FU = _BARE_FU if _BARE_FU is not None else getattr(builtins, "fu", None)
_INJECTED_BMD = _BARE_BMD if _BARE_BMD is not None else getattr(builtins, "bmd", None)
_INJECTED_APP = _BARE_APP if _BARE_APP is not None else getattr(builtins, "app", None)
_INJECTED_COMP = _BARE_COMP if _BARE_COMP is not None else getattr(builtins, "comp", None)


def _injected_from_builtins(name):
    return getattr(builtins, name, None)


def _matching_builtin_names():
    names = []
    for name in dir(builtins):
        if str(name).startswith("__"):
            continue
        if _INJECTED_NAME_RE.search(str(name)):
            names.append(str(name))
    return tuple(sorted(names))


def host_injection_report():
    """Concise host-namespace summary for ResolveDebug.txt."""
    builtin_names = _matching_builtin_names()
    return (
        "injected locals=[{locals}] globals=[{globals}] builtins=[{builtins}]".format(
            locals=", ".join(_HOST_LOCAL_KEYS),
            globals=", ".join(_HOST_GLOBAL_KEYS),
            builtins=", ".join(builtin_names),
        )
    )


# Keep path lookup self-contained: Resolve may execute this file before
# ``cinemotion`` is importable, and ``__file__`` may be missing.
def _existing_script_dir(path):
    if not path:
        return None
    abs_path = os.path.abspath(path)
    if os.path.isfile(abs_path):
        return os.path.dirname(abs_path)
    if os.path.isdir(abs_path):
        return abs_path
    return None


def resolve_plugin_dir(module_globals=None):
    module_globals = globals() if module_globals is None else module_globals

    from_file = _existing_script_dir(module_globals.get("__file__"))
    if from_file:
        return from_file

    try:
        from_bare_file = __file__
    except NameError:
        from_bare_file = None
    from_bare = _existing_script_dir(from_bare_file)
    if from_bare:
        return from_bare

    try:
        import inspect
        frame = inspect.currentframe()
        while frame is not None:
            candidate = getattr(frame.f_code, "co_filename", None)
            if candidate and candidate not in {"<string>", "<stdin>", "<module>", "<cinemotion-exec>"}:
                abs_candidate = os.path.abspath(candidate)
                if os.path.isfile(abs_candidate) and (
                    os.path.basename(abs_candidate) == "CineMotion.py"
                    or os.path.isdir(os.path.join(os.path.dirname(abs_candidate), "cinemotion"))
                ):
                    return os.path.dirname(abs_candidate)
            frame = frame.f_back
    except Exception:
        pass

    env_dir = os.environ.get("CINEMOTION_PLUGIN_DIR")
    if env_dir:
        env_dir = os.path.abspath(os.path.expanduser(env_dir))
        if os.path.isdir(env_dir):
            return env_dir

    home = os.path.expanduser("~")
    candidates = (
        os.path.join(
            home,
            "Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility",
        ),
        "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility",
    )
    for candidate in candidates:
        if os.path.isfile(os.path.join(candidate, "CineMotion.py")) or os.path.isdir(
            os.path.join(candidate, "cinemotion")
        ):
            return candidate
    return candidates[0]


def should_launch(module_globals=None):
    skip = os.environ.get("CINEMOTION_SKIP_LAUNCH", "").strip().lower()
    if skip in {"1", "true", "yes"}:
        return False
    injected = (
        _INJECTED_RESOLVE,
        _INJECTED_FUSION,
        _INJECTED_FU,
        _INJECTED_BMD,
        _INJECTED_APP,
        _INJECTED_COMP,
    )
    if any(value is not None for value in injected):
        return True
    if module_globals is not None:
        if any(module_globals.get(name) is not None for name in ("resolve", "fusion", "fu", "bmd", "app", "comp")):
            return True
        name = module_globals.get("__name__")
    else:
        try:
            name = __name__
        except NameError:
            name = None
    # Importing this module in unit tests sets __name__ to CineMotion.
    if name == "CineMotion":
        return False
    return True


def launch():
    from cinemotion.bootstrap import launch_plugin, load_user_env

    load_user_env()
    launch_plugin(
        resolve=_INJECTED_RESOLVE,
        fusion=_INJECTED_FUSION,
        fu=_INJECTED_FU,
        bmd=_INJECTED_BMD,
        app=_INJECTED_APP,
        plugin_dir=SCRIPT_DIR,
        diagnostics=host_injection_report(),
    )


# Functions look up names in globals, not the exec locals dict. Publish this
# module's namespace before calling any helpers when the host used exec(g, l).
_MODULE_GLOBALS = globals()
_MODULE_LOCALS = locals()
if _MODULE_GLOBALS is not _MODULE_LOCALS:
    _MODULE_GLOBALS.update(_MODULE_LOCALS)

if _INJECTED_RESOLVE is None:
    _INJECTED_RESOLVE = _injected_from_builtins("resolve")
if _INJECTED_FUSION is None:
    _INJECTED_FUSION = _injected_from_builtins("fusion")
if _INJECTED_FU is None:
    _INJECTED_FU = _injected_from_builtins("fu")
if _INJECTED_BMD is None:
    _INJECTED_BMD = _injected_from_builtins("bmd")
if _INJECTED_APP is None:
    _INJECTED_APP = _injected_from_builtins("app")
if _INJECTED_COMP is None:
    _INJECTED_COMP = _injected_from_builtins("comp")


SCRIPT_DIR = resolve_plugin_dir()
if SCRIPT_DIR and SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

if _MODULE_GLOBALS is not _MODULE_LOCALS:
    _MODULE_GLOBALS.update(_MODULE_LOCALS)


if should_launch():
    try:
        launch()
    except Exception as error:
        traceback.print_exc()
        print(f"CineMotion failed to start: {error}", file=sys.stderr)
