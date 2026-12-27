"""End-frame provider selection for the Resolve plugin."""

from __future__ import annotations

import os

from .gemini import GeminiClient, GeminiError
from .kling import KlingClient, KlingError


def normalize_end_frame_provider(value=None):
    raw = str(value if value is not None else os.environ.get("END_FRAME_PROVIDER", "auto")).strip().lower()
    if raw in {"gemini", "kling", "auto"}:
        return raw
    return "auto"


def kling_credentials_present(kling=None):
    if kling is not None:
        return bool(kling.api_key or (kling.access_key and kling.secret_key))
    return bool(
        os.environ.get("KLING_API_KEY")
        or (os.environ.get("KLING_ACCESS_KEY") and os.environ.get("KLING_SECRET_KEY"))
    )


def resolve_end_frame_provider(setting=None, gemini_api_key=None):
    provider = normalize_end_frame_provider(setting)
    key = gemini_api_key if gemini_api_key is not None else os.environ.get("GEMINI_API_KEY", "")
    if provider == "gemini":
        return "gemini"
    if provider == "kling":
        return "kling"
    return "gemini" if key else "kling"


def generate_end_frame(start_b64, prompt, kling=None, gemini=None, aspect_ratio="auto", should_stop=None, on_progress=None):
    kling = kling or KlingClient()
    gemini = gemini or GeminiClient()
    provider = resolve_end_frame_provider(gemini_api_key=gemini.api_key)
    if provider == "gemini":
        if not gemini.api_key:
            raise GeminiError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY or set END_FRAME_PROVIDER=kling.",
                status=500,
                model=gemini.model,
            )
        if on_progress:
            on_progress({"status": "editing-end-frame", "progress": 12, "endFrameProvider": "gemini"})
        edited = gemini.edit_image(start_b64, prompt, aspect_ratio=aspect_ratio)
        return {
            "provider": "gemini",
            "model": edited["model"],
            "bytes": edited["bytes"],
            "imageUrl": None,
        }

    if not kling_credentials_present(kling):
        raise KlingError(
            "Kling credentials missing. Set KLING_API_KEY or KLING_ACCESS_KEY and KLING_SECRET_KEY, "
            "or configure GEMINI_API_KEY with END_FRAME_PROVIDER=auto."
        )
    if on_progress:
        on_progress({"status": "editing-end-frame", "progress": 12, "endFrameProvider": "kling"})
    task_id = kling.create_end_frame(start_b64, prompt)
    image_url = kling.wait_for_image(task_id, should_stop=should_stop, on_progress=on_progress)
    return {
        "provider": "kling",
        "model": os.environ.get("KLING_IMAGE_MODEL", "kling-4.0"),
        "bytes": None,
        "imageUrl": image_url,
        "taskId": task_id,
    }
