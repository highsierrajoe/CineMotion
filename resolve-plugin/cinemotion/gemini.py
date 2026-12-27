"""Stdlib Gemini / Nano Banana image-editing client for Resolve's bundled Python."""

from __future__ import annotations

import base64
import json
import os
import struct
import urllib.error
import urllib.request


GEMINI_ASPECT_RATIOS = (
    ("1:1", 1.0),
    ("5:4", 5 / 4),
    ("4:3", 4 / 3),
    ("3:2", 3 / 2),
    ("16:9", 16 / 9),
    ("21:9", 21 / 9),
    ("4:1", 4.0),
    ("8:1", 8.0),
    ("4:5", 4 / 5),
    ("3:4", 3 / 4),
    ("2:3", 2 / 3),
    ("9:16", 9 / 16),
    ("1:4", 1 / 4),
    ("1:8", 1 / 8),
)


class GeminiError(RuntimeError):
    def __init__(self, message, status=None, body=None, model=None):
        super().__init__(message)
        self.status = status
        self.body = body
        self.model = model


def strip_data_uri(value: str) -> str:
    if value.startswith("data:") and "," in value:
        return value.split(",", 1)[1]
    return value


def closest_gemini_aspect_ratio(width, height, requested=None):
    explicit = str(requested or "").strip()
    if explicit and explicit.lower() != "auto":
        for label, _ratio in GEMINI_ASPECT_RATIOS:
            if label == explicit:
                return label
    try:
        w = float(width)
        h = float(height)
    except (TypeError, ValueError):
        return "16:9"
    if w <= 0 or h <= 0:
        return "16:9"
    ratio = w / h
    return sorted(GEMINI_ASPECT_RATIOS, key=lambda item: abs(item[1] - ratio))[0][0]


def image_dimensions(data: bytes):
    if not data:
        return None, None
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        return int(width), int(height)
    if data[:2] == b"\xff\xd8":
        index = 2
        length = len(data)
        while index < length - 8:
            if data[index] != 0xFF:
                index += 1
                continue
            marker = data[index + 1]
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                height, width = struct.unpack(">HH", data[index + 5:index + 9])
                return int(width), int(height)
            if marker in {0xD8, 0xD9}:
                index += 2
                continue
            if index + 3 >= length:
                break
            block = struct.unpack(">H", data[index + 2:index + 4])[0]
            index += 2 + block
    return None, None


def fidelity_prompt(prompt: str) -> str:
    parts = [
        "Edit this real-estate photograph in place.",
        "Keep the same camera position, lens, framing, architecture, materials, landscaping, and object placement.",
        "Do not crop, reframe, restyle the building, or change the viewpoint.",
        str(prompt or "").strip(),
        "Return only the edited photograph.",
    ]
    return " ".join(part for part in parts if part)


def gemini_error_message(status, payload, model):
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        api_message = error.get("message") or ""
        api_status = str(error.get("status") or "")
    else:
        api_message = ""
        api_status = ""
        if isinstance(payload, dict):
            api_message = payload.get("message") or payload.get("error") or ""
    combined = f"{api_message} {api_status}".lower()
    if status == 401 or any(token in combined for token in ("api key not valid", "invalid api key", "unauthenticated", "api_key_invalid")):
        return f"Gemini API key is invalid. Check GEMINI_API_KEY. {api_message}".strip()
    if status == 403 or any(token in combined for token in ("permission", "billing", "not enabled", "forbidden")):
        return f"Gemini billing or permission error. Enable the Gemini API and billing for this key. {api_message}".strip()
    if status == 429 or any(token in combined for token in ("quota", "rate limit", "resource_exhausted")):
        return f"Gemini quota or rate limit exceeded. {api_message}".strip()
    if status == 404 or "not found" in combined:
        return (
            f'Gemini image model "{model}" was not found or is unavailable. '
            f"Set GEMINI_IMAGE_MODEL to a current Nano Banana model. {api_message}"
        ).strip()
    return api_message or f"Gemini image edit failed ({status})"


def extract_inline_image(payload):
    for candidate in payload.get("candidates") or []:
        parts = ((candidate.get("content") or {}).get("parts") or [])
        for part in reversed(parts):
            if part.get("thought"):
                continue
            inline = part.get("inlineData") or part.get("inline_data") or {}
            data = inline.get("data")
            if data:
                return {
                    "base64": strip_data_uri(data),
                    "mediaType": inline.get("mimeType") or inline.get("mime_type") or "image/png",
                }
    return None


class GeminiClient:
    def __init__(self, api_key=None, model=None, base_url=None, image_size=None, opener=None, timeout=180):
        self.api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        self.model = model or os.environ.get("GEMINI_IMAGE_MODEL", "gemini-nano-banana-2.1")
        self.base_url = (base_url or os.environ.get("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com/v1").rstrip("/")
        self.image_size = image_size if image_size is not None else os.environ.get("GEMINI_IMAGE_SIZE", "2K")
        self.opener = opener or urllib.request.urlopen
        self.timeout = timeout

    def edit_image(self, image_b64, prompt, media_type="image/jpeg", aspect_ratio=None, width=None, height=None):
        if not self.api_key:
            raise GeminiError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY or set END_FRAME_PROVIDER=kling.",
                status=500,
                model=self.model,
            )
        if not image_b64:
            raise GeminiError("A source image is required for Gemini end-frame editing.", status=400, model=self.model)

        raw = base64.b64decode(strip_data_uri(image_b64))
        if width is None or height is None:
            detected_w, detected_h = image_dimensions(raw)
            width = width or detected_w
            height = height or detected_h
        resolved_ratio = closest_gemini_aspect_ratio(width, height, aspect_ratio)
        image_config = {"aspectRatio": resolved_ratio}
        if self.image_size and self.model != "gemini-2.5-flash-image":
            image_config["imageSize"] = self.image_size

        body = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": fidelity_prompt(prompt)},
                    {"inlineData": {"mimeType": media_type or "image/jpeg", "data": strip_data_uri(image_b64)}},
                ],
            }],
            "generationConfig": {
                "responseModalities": ["TEXT", "IMAGE"],
                "imageConfig": image_config,
            },
        }
        request = urllib.request.Request(
            f"{self.base_url}/models/{self.model}:generateContent",
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.api_key,
            },
        )
        try:
            with self.opener(request, timeout=self.timeout) as response:
                raw_text = response.read().decode("utf-8")
                payload = json.loads(raw_text) if raw_text else {}
                status = getattr(response, "status", 200)
        except urllib.error.HTTPError as error:
            raw_text = error.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw_text) if raw_text else {}
            except json.JSONDecodeError:
                payload = {"message": raw_text}
            if not isinstance(payload, dict):
                payload = {"message": raw_text}
            raise GeminiError(
                gemini_error_message(error.code, payload, self.model),
                status=error.code,
                body=payload,
                model=self.model,
            ) from error

        if payload.get("error"):
            status = payload.get("error", {}).get("code") or status or 502
            raise GeminiError(gemini_error_message(status, payload, self.model), status=status, body=payload, model=self.model)

        block_reason = (payload.get("promptFeedback") or {}).get("blockReason") or (payload.get("promptFeedback") or {}).get("block_reason")
        if block_reason:
            raise GeminiError(f"Gemini blocked the end-frame edit ({block_reason}).", status=422, body=payload, model=self.model)

        image = extract_inline_image(payload)
        if not image:
            finish = ((payload.get("candidates") or [{}])[0] or {}).get("finishReason")
            raise GeminiError(
                f"Gemini returned no edited image ({finish})." if finish else "Gemini returned no edited image.",
                status=502,
                body=payload,
                model=self.model,
            )
        return {
            "bytes": base64.b64decode(image["base64"]),
            "base64": image["base64"],
            "mediaType": image["mediaType"],
            "model": self.model,
            "aspectRatio": resolved_ratio,
            "provider": "gemini",
        }
