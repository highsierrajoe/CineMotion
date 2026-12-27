"""Clip naming, atomic downloads, and video-only remux for Resolve imports."""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from datetime import datetime

from .kling import raise_if_stopped

MAX_SOURCE_STEM_LENGTH = 48
MAX_LABEL_LENGTH = 48
GENERIC_SOURCE_STEMS = {"before", "after", "frame", "still", "playhead"}
FFMPEG_FALLBACKS = (
    "/opt/homebrew/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
    "/usr/bin/ffmpeg",
)
_SAFE_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")


def _log(log, message):
    if callable(log):
        log(message)


def sanitize_filename_part(value, max_length=MAX_LABEL_LENGTH):
    """Return a filesystem-safe stem truncated to ``max_length``."""
    text = os.path.basename(str(value or "").strip())
    if not text:
        return ""
    stem, _ext = os.path.splitext(text)
    source = stem or text
    chars = []
    for char in source:
        if char in _SAFE_CHARS:
            chars.append(char)
        elif char in {" ", ".", "(", ")", "[", "]", ",", "+"}:
            chars.append("-")
    cleaned = "".join(chars)
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    cleaned = cleaned.strip("-_")
    if max_length and len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip("-_")
    return cleaned


def source_image_stem(source_path, max_length=MAX_SOURCE_STEM_LENGTH):
    """Return a usable source-image stem, or empty when the name is generic."""
    stem = sanitize_filename_part(source_path, max_length=max_length)
    if not stem or stem.lower() in GENERIC_SOURCE_STEMS:
        return ""
    return stem


def clip_filename(feature, movement, source_path=None, timestamp=None):
    """Build ``[stem-]feature-movement-HHMMSS.mp4``."""
    stamp = timestamp or datetime.now().strftime("%H%M%S")
    stamp = sanitize_filename_part(stamp, max_length=16) or datetime.now().strftime("%H%M%S")
    feature_part = sanitize_filename_part(feature, max_length=24) or "clip"
    movement_part = sanitize_filename_part(movement, max_length=MAX_LABEL_LENGTH) or "move"
    parts = []
    stem = source_image_stem(source_path)
    if stem:
        parts.append(stem)
    parts.extend([feature_part, movement_part, stamp])
    return "-".join(parts) + ".mp4"


def allocate_unique_path(directory, filename):
    """Return a path in ``directory`` that does not already exist."""
    os.makedirs(directory, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(filename))
    ext = ext or ".mp4"
    candidate = os.path.join(directory, f"{base}{ext}")
    index = 2
    while os.path.exists(candidate):
        candidate = os.path.join(directory, f"{base}-{index}{ext}")
        index += 1
    return candidate


def allocate_clip_path(directory, feature, movement, source_path=None, timestamp=None):
    """Allocate a unique clip path that will not overwrite an existing file."""
    return allocate_unique_path(
        directory,
        clip_filename(feature, movement, source_path=source_path, timestamp=timestamp),
    )


def make_temp_path(directory, name):
    """Return a hidden unique temp path in the same directory as the final clip."""
    safe_name = os.path.basename(name) or "clip.mp4"
    token = uuid.uuid4().hex[:10]
    return os.path.join(directory, f".{safe_name}.{os.getpid()}.{token}.tmp.mp4")


def find_ffmpeg(environ=None, which=None, isfile=None):
    """Locate ffmpeg even when Resolve was launched with a minimal Dock PATH."""
    environ = os.environ if environ is None else environ
    which = shutil.which if which is None else which
    isfile = os.path.isfile if isfile is None else isfile

    configured = str(environ.get("FFMPEG_PATH") or "").strip()
    if configured and isfile(configured):
        return configured

    found = which("ffmpeg")
    if found:
        return found

    for candidate in FFMPEG_FALLBACKS:
        if isfile(candidate):
            return candidate
    return None


def _remove_quietly(path):
    if not path:
        return
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def remux_video_only(src_path, dest_path, ffmpeg_path=None, runner=None, log=None):
    """Copy the video stream into ``dest_path`` and drop audio.

    Returns True on success. On missing ffmpeg, a non-zero exit, or an empty
    output file, logs a warning and returns False so the caller can keep the
    original download.
    """
    ffmpeg = ffmpeg_path if ffmpeg_path is not None else find_ffmpeg()
    if not ffmpeg:
        _log(log, "Warning: ffmpeg was not found; importing the original MP4 with its audio track")
        return False

    command = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        src_path,
        "-c:v",
        "copy",
        "-an",
        "-movflags",
        "+faststart",
        dest_path,
    ]
    run = runner or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True))
    try:
        result = run(command)
        returncode = getattr(result, "returncode", result)
        stderr = getattr(result, "stderr", "") or ""
    except Exception as error:
        _remove_quietly(dest_path)
        _log(log, f"Warning: ffmpeg audio strip failed ({error}); importing the original MP4")
        return False

    if returncode != 0 or not os.path.isfile(dest_path) or os.path.getsize(dest_path) <= 0:
        _remove_quietly(dest_path)
        detail = str(stderr).strip() or f"exit {returncode}"
        _log(log, f"Warning: ffmpeg audio strip failed ({detail}); importing the original MP4")
        return False
    return True


def save_downloaded_clip(download_fn, dest_path, should_stop=None, log=None, remux=True, remux_fn=None):
    """Download to a temp file, optionally strip audio, then atomically rename.

    ``dest_path`` is treated as the preferred final path. If it already exists,
    a collision suffix is added. Temp files are removed on failure or cancel.
    """
    dest_path = os.path.abspath(dest_path)
    directory = os.path.dirname(dest_path) or "."
    os.makedirs(directory, exist_ok=True)
    dest_path = allocate_unique_path(directory, os.path.basename(dest_path))
    raw_tmp = make_temp_path(directory, os.path.basename(dest_path))
    clean_tmp = make_temp_path(directory, os.path.basename(dest_path) + ".clean")
    temps = [raw_tmp, clean_tmp]
    remux_fn = remux_fn or remux_video_only

    try:
        raise_if_stopped(should_stop)
        download_fn(raw_tmp)
        raise_if_stopped(should_stop)
        if not os.path.isfile(raw_tmp) or os.path.getsize(raw_tmp) <= 0:
            raise RuntimeError("Downloaded clip was empty")

        source_for_final = raw_tmp
        if remux and remux_fn(raw_tmp, clean_tmp, log=log):
            source_for_final = clean_tmp

        raise_if_stopped(should_stop)
        dest_path = allocate_unique_path(directory, os.path.basename(dest_path))
        os.replace(source_for_final, dest_path)
        return dest_path
    finally:
        for path in temps:
            if os.path.abspath(path) != os.path.abspath(dest_path):
                _remove_quietly(path)
