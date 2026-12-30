"""Persist CineMotion plugin preferences across Resolve sessions."""

from __future__ import annotations

import json
import os

DEFAULT_PREFS = {
    "model": "kling-4.0",
    "mode": "pro",
    "resolution": "1080p",
    "duration": 3,
    "preview": False,
    "append": True,
    "output_bin": "CineMotion",
    "tab": 0,
    "ramp": [0, 0, 0, 0],
    "ramp_in_place": True,
    "ramp_whole_clip": False,
    "ramp_whole": [0, 0, 0, 0],
}

PREFS_PATH = os.path.join(os.path.expanduser("~"), ".cinemotion-prefs.json")


def prefs_path(path=None):
    return path or os.environ.get("CINEMOTION_PREFS_PATH") or PREFS_PATH


def load_prefs(path=None):
    prefs = dict(DEFAULT_PREFS)
    target = prefs_path(path)
    try:
        with open(target, "r", encoding="utf-8") as handle:
            loaded = json.load(handle)
        if isinstance(loaded, dict):
            prefs.update({key: loaded[key] for key in DEFAULT_PREFS if key in loaded})
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    prefs["duration"] = int(prefs.get("duration") or 3)
    prefs["preview"] = bool(prefs.get("preview"))
    prefs["append"] = bool(prefs.get("append", True))
    prefs["tab"] = int(prefs.get("tab") or 0)
    for key in ("ramp", "ramp_whole"):
        ramp = prefs.get(key)
        valid = isinstance(ramp, list) and len(ramp) == 4 and all(type(value) is int for value in ramp)
        prefs[key] = list(ramp) if valid else [0, 0, 0, 0]
    prefs["ramp_in_place"] = bool(prefs.get("ramp_in_place", True))
    prefs["ramp_whole_clip"] = bool(prefs.get("ramp_whole_clip", False))
    prefs["model"] = str(prefs.get("model") or "kling-4.0")
    prefs["mode"] = str(prefs.get("mode") or "pro")
    prefs["resolution"] = str(prefs.get("resolution") or "1080p")
    prefs["output_bin"] = str(prefs.get("output_bin") or "CineMotion")
    return prefs


def save_prefs(prefs, path=None):
    target = prefs_path(path)
    payload = dict(DEFAULT_PREFS)
    payload.update(prefs or {})
    directory = os.path.dirname(target)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(tmp, target)
    return payload
