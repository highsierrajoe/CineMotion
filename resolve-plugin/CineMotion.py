#!/usr/bin/env python
"""CineMotion DaVinci Resolve script.

Install on macOS:
  ~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/CineMotion.py

Then open Resolve Studio and choose Workspace > Scripts > CineMotion.
Resolve 21.2 executes menu scripts without defining ``__file__``.
"""

import os
import sys
import traceback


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
    module_globals = globals() if module_globals is None else module_globals
    skip = os.environ.get("CINEMOTION_SKIP_LAUNCH", "").strip().lower()
    if skip in {"1", "true", "yes"}:
        return False
    if any(module_globals.get(name) is not None for name in ("resolve", "fusion", "fu", "bmd", "app")):
        return True
    # Importing this module in unit tests sets __name__ to CineMotion.
    if module_globals.get("__name__") == "CineMotion":
        return False
    return True


SCRIPT_DIR = resolve_plugin_dir()
if SCRIPT_DIR and SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)


def launch():
    from cinemotion.bootstrap import launch_plugin, load_user_env

    load_user_env()
    launch_plugin(
        resolve=globals().get("resolve"),
        fusion=globals().get("fusion"),
        fu=globals().get("fu"),
        bmd=globals().get("bmd"),
        app=globals().get("app"),
        plugin_dir=SCRIPT_DIR,
    )


if should_launch():
    try:
        launch()
    except Exception as error:
        traceback.print_exc()
        print(f"CineMotion failed to start: {error}", file=sys.stderr)
