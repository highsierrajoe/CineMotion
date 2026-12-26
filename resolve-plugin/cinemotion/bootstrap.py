"""Startup helpers for the CineMotion Resolve plugin."""

from __future__ import annotations

import inspect
import os
import sys
import traceback


MACOS_USER_SCRIPT_DIR = os.path.join(
    os.path.expanduser("~"),
    "Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility",
)
MACOS_SYSTEM_SCRIPT_DIR = (
    "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility"
)
DEFAULT_ENV_PATH = os.path.join(os.path.expanduser("~"), ".cinemotion.env")
_SKIP_FILENAMES = {"<string>", "<stdin>", "<module>", "<cinemotion-exec>"}


def _existing_script_dir(path):
    if not path:
        return None
    abs_path = os.path.abspath(path)
    if os.path.isfile(abs_path):
        return os.path.dirname(abs_path)
    if os.path.isdir(abs_path):
        return abs_path
    return None


def _filename_from_inspect():
    try:
        frame = inspect.currentframe()
        while frame is not None:
            candidate = getattr(frame.f_code, "co_filename", None)
            if candidate and candidate not in _SKIP_FILENAMES:
                abs_candidate = os.path.abspath(candidate)
                if os.path.isfile(abs_candidate) and (
                    os.path.basename(abs_candidate) == "CineMotion.py"
                    or _looks_like_plugin_dir(os.path.dirname(abs_candidate))
                ):
                    return os.path.dirname(abs_candidate)
            frame = frame.f_back
    except Exception:
        return None
    return None


def _looks_like_plugin_dir(path):
    if not path or not os.path.isdir(path):
        return False
    return os.path.isfile(os.path.join(path, "CineMotion.py")) or os.path.isdir(
        os.path.join(path, "cinemotion")
    )


def resolve_plugin_dir(module_globals=None, inspect_filename=None):
    """Return the plugin directory without requiring ``__file__``.

    Resolve 21.2 menu scripts can execute without defining ``__file__``.
    """
    module_globals = module_globals if module_globals is not None else {}

    from_file = _existing_script_dir(module_globals.get("__file__"))
    if from_file:
        return from_file

    if inspect_filename:
        from_inspect_arg = _existing_script_dir(inspect_filename)
        if from_inspect_arg:
            return from_inspect_arg

    from_inspect = _filename_from_inspect()
    if from_inspect:
        return from_inspect

    env_dir = os.environ.get("CINEMOTION_PLUGIN_DIR")
    if env_dir:
        env_dir = os.path.abspath(os.path.expanduser(env_dir))
        if os.path.isdir(env_dir):
            return env_dir

    for candidate in (MACOS_USER_SCRIPT_DIR, MACOS_SYSTEM_SCRIPT_DIR):
        if _looks_like_plugin_dir(candidate):
            return candidate

    return MACOS_USER_SCRIPT_DIR


def should_launch(module_globals=None):
    """Launch from Resolve even when ``__name__`` is not ``__main__``.

    Unit tests can import ``CineMotion`` without opening the UI.
    """
    module_globals = module_globals if module_globals is not None else {}
    skip = os.environ.get("CINEMOTION_SKIP_LAUNCH", "").strip().lower()
    if skip in {"1", "true", "yes"}:
        return False
    if any(module_globals.get(name) is not None for name in ("resolve", "fusion", "fu", "bmd", "app")):
        return True
    name = module_globals.get("__name__")
    if name == "CineMotion":
        return False
    return True


def parse_env_file(text):
    """Parse a simple KEY=VALUE env file.

    Supports comments, blank lines, optional ``export `` prefixes, and quoted values.
    """
    parsed = {}
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            parsed[key] = value
    return parsed


def load_user_env(path=None, environ=None):
    """Load ``~/.cinemotion.env`` without overwriting variables already set."""
    env_path = path or DEFAULT_ENV_PATH
    target = os.environ if environ is None else environ
    if not os.path.isfile(env_path):
        return {}
    with open(env_path, encoding="utf-8") as handle:
        parsed = parse_env_file(handle.read())
    loaded = {}
    for key, value in parsed.items():
        if key in target:
            continue
        target[key] = value
        loaded[key] = value
    return loaded


def report_startup_error(error, fusion=None, bmd=None, fu=None, app=None, resolve=None):
    """Log a startup failure and show a Resolve dialog when UIManager is available."""
    message = f"CineMotion failed to start: {error}"
    traceback.print_exc()
    print(message, file=sys.stderr)
    try:
        from .ui import show_startup_error
        show_startup_error(message, fusion=fusion, bmd=bmd, fu=fu, app=app, resolve=resolve)
    except Exception as dialog_error:
        print(f"CineMotion could not show an error dialog: {dialog_error}", file=sys.stderr)


def launch_plugin(resolve=None, fusion=None, bmd=None, app=None, plugin_dir=None, fu=None, diagnostics=None):
    """Load user env, then open the Resolve UI with injected Fusion globals."""
    if plugin_dir and plugin_dir not in sys.path:
        sys.path.insert(0, plugin_dir)
    load_user_env()
    try:
        from .ui import run_ui
        run_ui(resolve=resolve, fusion=fusion, bmd=bmd, app=app, fu=fu, diagnostics=diagnostics)
    except Exception as error:
        report_startup_error(error, fusion=fusion, bmd=bmd, fu=fu, app=app, resolve=resolve)
