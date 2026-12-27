"""Stdlib Kling client for DaVinci Resolve's bundled Python (no pip)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request


class KlingError(RuntimeError):
    def __init__(self, message, status=None, body=None):
        super().__init__(message)
        self.status = status
        self.body = body


class GenerationCancelled(RuntimeError):
    """Raised when the user stops an in-flight generation or poll loop."""


def raise_if_stopped(should_stop):
    if callable(should_stop) and should_stop():
        raise GenerationCancelled("Generation stopped")


def interruptible_sleep(seconds, should_stop=None, interval=0.2):
    deadline = time.time() + max(0, float(seconds))
    while True:
        raise_if_stopped(should_stop)
        remaining = deadline - time.time()
        if remaining <= 0:
            return
        time.sleep(min(interval, remaining))


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def encode_jwt(access_key: str, secret_key: str, now: int | None = None) -> str:
    now = int(time.time() if now is None else now)
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url(json.dumps({"iss": access_key, "exp": now + 1800, "nbf": now - 5}, separators=(",", ":")).encode())
    signing = f"{header}.{payload}".encode()
    signature = hmac.new(secret_key.encode(), signing, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url(signature)}"


DEFAULT_DURATION = 3

# Official Kling image-to-video duration bounds.
# 2.6 accepts only 5s or 10s; later models accept any integer in [min, max].
MODEL_DURATIONS = {
    "kling-4.0": {"min": 3, "max": 30, "allowed": list(range(3, 31))},
    "kling-4.5-preview": {"min": 3, "max": 45, "allowed": list(range(3, 46))},
    "kling-4.0-flash": {"min": 3, "max": 20, "allowed": list(range(3, 21))},
    "kling-3.0": {"min": 3, "max": 15, "allowed": list(range(3, 16))},
    "kling-3.0-turbo": {"min": 3, "max": 15, "allowed": list(range(3, 16))},
    "kling-v3": {"min": 3, "max": 15, "allowed": list(range(3, 16))},
    "kling-2.6": {"min": 5, "max": 10, "allowed": [5, 10]},
}

MODEL_RESOLUTIONS = {
    "kling-4.0": ["720p", "1080p", "4k"],
    "kling-4.5-preview": ["480p", "1080p"],
    "kling-4.0-flash": ["720p"],
    "kling-3.0": ["720p", "1080p", "4k"],
    "kling-v3": ["720p", "1080p"],
    "kling-2.6": ["720p", "1080p"],
}


RESOLUTION_RANK = {"360p": 360, "480p": 480, "540p": 540, "720p": 720, "1080p": 1080, "4k": 2160}


def duration_bounds(model):
    caps = MODEL_DURATIONS.get(model or "kling-4.0", MODEL_DURATIONS["kling-4.0"])
    allowed = list(caps["allowed"])
    default = DEFAULT_DURATION if DEFAULT_DURATION in allowed else caps["min"]
    continuous = allowed == list(range(caps["min"], caps["max"] + 1))
    return {
        "min": caps["min"],
        "max": caps["max"],
        "default": default,
        "allowed": allowed,
        "continuous": continuous,
    }


def duration_label(model):
    bounds = duration_bounds(model)
    if not bounds["continuous"]:
        return " or ".join(str(value) for value in bounds["allowed"]) + "s"
    return f"{bounds['min']}–{bounds['max']}s"


def parse_integer_duration(value):
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    text = str(value).strip()
    if text.endswith("s") and text[:-1].lstrip("-").isdigit():
        text = text[:-1]
    if text.lstrip("-").isdigit():
        return int(text)
    return None


def clamp_duration(duration, model):
    bounds = duration_bounds(model)
    requested = parse_integer_duration(duration)
    if requested is None:
        return bounds["default"]
    if requested in bounds["allowed"]:
        return requested
    return min(bounds["allowed"], key=lambda value: (abs(value - requested), value))


def normalize_duration(duration, model):
    return clamp_duration(duration, model)


def normalize_resolution(model, resolution):
    allowed = MODEL_RESOLUTIONS.get(model or "kling-4.0", MODEL_RESOLUTIONS["kling-4.0"])
    requested = str(resolution or "").lower()
    if requested in allowed:
        return requested
    target = RESOLUTION_RANK.get(requested, 1080)
    return sorted(allowed, key=lambda item: (abs(RESOLUTION_RANK.get(item, 0) - target), RESOLUTION_RANK.get(item, 0)))[0]


def strip_data_uri(value: str) -> str:
    if value.startswith("data:") and "," in value:
        return value.split(",", 1)[1]
    return value


class KlingClient:
    def __init__(self, api_key=None, access_key=None, secret_key=None, base_url=None,
                 model="kling-4.0", opener=None):
        self.api_key = api_key or os.environ.get("KLING_API_KEY", "")
        self.access_key = access_key or os.environ.get("KLING_ACCESS_KEY", "")
        self.secret_key = secret_key or os.environ.get("KLING_SECRET_KEY", "")
        self.base_url = (base_url or os.environ.get("KLING_BASE_URL") or "https://api-singapore.klingai.com").rstrip("/")
        self.model = model or os.environ.get("KLING_MODEL", "kling-4.0")
        self.opener = opener or urllib.request.urlopen
        self._token = None
        self._token_exp = 0

    def _auth(self) -> str:
        if self.api_key:
            return f"Bearer {self.api_key}"
        if self.access_key and self.secret_key:
            now = int(time.time())
            if not self._token or now >= self._token_exp - 60:
                self._token = encode_jwt(self.access_key, self.secret_key, now)
                self._token_exp = now + 1800
            return f"Bearer {self._token}"
        raise KlingError("Set KLING_API_KEY or KLING_ACCESS_KEY and KLING_SECRET_KEY")

    def _request(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            method=method,
            headers={"Authorization": self._auth(), "Content-Type": "application/json"},
        )
        try:
            with self.opener(request, timeout=60) as response:
                raw = response.read().decode("utf-8")
                payload = json.loads(raw) if raw else {}
                status = getattr(response, "status", 200)
        except urllib.error.HTTPError as error:
            raw = error.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                payload = {"message": raw}
            if not isinstance(payload, dict):
                payload = {"message": raw}
            detail = payload.get("error") or payload.get("message") or raw or f"Kling HTTP {error.code}"
            raise KlingError(f"HTTP {error.code}: {detail}", status=error.code, body=payload)
        if payload.get("code") not in (None, 0):
            raise KlingError(payload.get("message") or "Kling request failed", status=status, body=payload)
        return payload

    def create_image_to_video(self, start_image, prompt, duration=DEFAULT_DURATION, resolution="1080p",
                              end_image=None, model=None, aspect_ratio="16:9",
                              feature="camera", movement=None, camera_control=None,
                              negative_prompt=None, audio=None):
        from .prompts import MOVE_CONTROLS, NEGATIVE_PROMPT
        model = model or self.model
        duration = normalize_duration(duration, model)
        resolution = normalize_resolution(model, resolution)
        negative_prompt = negative_prompt or NEGATIVE_PROMPT
        control = camera_control
        camera_control_mode = os.environ.get("KLING_CAMERA_CONTROL", "off").strip().lower()
        use_control = (
            camera_control_mode in {"auto", "on"}
            and feature == "camera"
            and not end_image
            and str(resolution).lower() != "4k"
            and (control or MOVE_CONTROLS.get(movement))
        )
        if use_control:
            control = control or MOVE_CONTROLS.get(movement)
            control_duration = normalize_duration(duration, "kling-v3")
            body = {
                "model_name": "kling-v3",
                "image": strip_data_uri(start_image),
                "prompt": prompt,
                "negative_prompt": negative_prompt,
                "duration": str(control_duration),
                "mode": "pro" if resolution != "720p" else "std",
                "camera_control": control,
            }
            try:
                payload = self._request("POST", "/v1/videos/image2video", body)
                task_id = (payload.get("data") or {}).get("task_id") or (payload.get("data") or {}).get("id")
                if not task_id:
                    raise KlingError("Kling did not return a task id", body=payload)
                self._task_models = getattr(self, "_task_models", {})
                self._task_models[task_id] = "legacy"
                return task_id
            except KlingError as error:
                if "camera" not in str(error).lower() and "not supported" not in str(error).lower():
                    raise
        prompt_text = prompt if "Avoid:" in prompt else f"{prompt} Avoid: {negative_prompt}."
        contents = [{"type": "prompt", "text": prompt_text}, {"type": "first_frame", "url": strip_data_uri(start_image), "id": "start"}]
        if end_image:
            contents.append({"type": "last_frame", "url": strip_data_uri(end_image), "id": "end"})
        settings = {
            "duration": int(duration),
            "resolution": resolution,
            "aspect_ratio": aspect_ratio,
        }
        if audio not in (None, "") and str(audio).lower() != "off":
            settings["audio"] = audio
        payload = self._request("POST", f"/image-to-video/{model}", {
            "contents": contents,
            "settings": settings,
            "options": {"watermark_info": {"enabled": False}},
        })
        task_id = (payload.get("data") or {}).get("id")
        if not task_id:
            raise KlingError("Kling did not return a task id", body=payload)
        return task_id

    def get_task(self, task_id):
        if getattr(self, "_task_models", {}).get(task_id) == "legacy":
            payload = self._request("GET", f"/v1/videos/image2video/{urllib.parse.quote(task_id)}")
            data = payload.get("data") or {}
            status = str(data.get("task_status") or "").lower()
            videos = ((data.get("task_result") or {}).get("videos") or [])
            mapped = "completed" if status in {"succeed", "succeeded"} else "failed" if status == "failed" else "processing"
            return {
                "taskId": task_id,
                "status": mapped,
                "videoUrl": videos[0]["url"] if videos else None,
                "error": data.get("task_status_msg") if mapped == "failed" else None,
                "progress": 100 if mapped in {"completed", "failed"} else 50,
            }
        payload = self._request("GET", f"/tasks?task_ids={urllib.parse.quote(task_id)}")
        data = payload.get("data")
        task = data[0] if isinstance(data, list) else data
        if not task:
            raise KlingError(f"Task {task_id} not found", body=payload)
        status = str(task.get("status") or "").lower()
        video_url = None
        for item in task.get("outputs") or []:
            if item.get("type") == "video" and item.get("url"):
                video_url = item["url"]
                break
        mapped = "completed" if status in {"succeeded", "succeed"} else "failed" if status == "failed" else "processing"
        return {
            "taskId": task_id,
            "status": mapped,
            "videoUrl": video_url,
            "error": task.get("message") if mapped == "failed" else None,
            "progress": 100 if mapped in {"completed", "failed"} else 50,
        }

    def wait_for_task(self, task_id, timeout=720, interval=4, on_progress=None, should_stop=None):
        started = time.time()
        while time.time() - started < timeout:
            raise_if_stopped(should_stop)
            task = self.get_task(task_id)
            if on_progress:
                on_progress(task)
            if task["status"] in {"completed", "failed"}:
                return task
            interruptible_sleep(interval, should_stop=should_stop)
        raise KlingError(f"Timed out waiting for task {task_id}")

    def create_end_frame(self, start_image, prompt, image_model=None):
        image_model = image_model or os.environ.get("KLING_IMAGE_MODEL", "kling-4.0")
        payload = self._request("POST", f"/image-generation/{image_model}", {
            "contents": [
                {"type": "prompt", "text": prompt},
                {"type": "refer_image", "url": strip_data_uri(start_image), "id": "source"},
            ],
            "settings": {"result_type": "single", "n": 1, "resolution": "2k", "aspect_ratio": "auto"},
            "options": {"watermark_info": {"enabled": False}},
        })
        task_id = (payload.get("data") or {}).get("id")
        if not task_id:
            raise KlingError("Kling image generation did not return a task id", body=payload)
        return task_id

    def wait_for_image(self, task_id, timeout=720, interval=4, should_stop=None, on_progress=None):
        started = time.time()
        while time.time() - started < timeout:
            raise_if_stopped(should_stop)
            payload = self._request("GET", f"/tasks?task_ids={urllib.parse.quote(task_id)}")
            data = payload.get("data")
            task = data[0] if isinstance(data, list) else data
            status = str((task or {}).get("status") or "").lower()
            if on_progress:
                on_progress({"status": status or "processing", "progress": ""})
            if status in {"succeeded", "succeed"}:
                for item in task.get("outputs") or []:
                    if item.get("url"):
                        return item["url"]
                raise KlingError("End-frame task succeeded without an image URL", body=payload)
            if status == "failed":
                raise KlingError(task.get("message") or "End-frame generation failed", body=payload)
            interruptible_sleep(interval, should_stop=should_stop)
        raise KlingError(f"Timed out waiting for image task {task_id}")

    def download(self, url, dest_path):
        request = urllib.request.Request(url, method="GET")
        with self.opener(request, timeout=120) as response, open(dest_path, "wb") as handle:
            handle.write(response.read())
        return dest_path
