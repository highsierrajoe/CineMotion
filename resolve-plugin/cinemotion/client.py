"""HTTP client for the CineMotion backend, with a Kling fallback."""

from __future__ import annotations

import json
import mimetypes
import os
import uuid
import urllib.error
import urllib.request

from .kling import KlingClient, interruptible_sleep, raise_if_stopped
from .prompts import build_prompt, end_frame_prompt


def _encode_multipart(fields, files):
    boundary = uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        if value is None:
            continue
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    for name, path in files.items():
        if not path:
            continue
        filename = os.path.basename(path)
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        with open(path, "rb") as handle:
            data = handle.read()
        chunks.append(
            (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {mime}\r\n\r\n"
            ).encode() + data + b"\r\n"
        )
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


class CineMotionClient:
    def __init__(self, backend_url=None, kling=None):
        self.backend_url = (backend_url or os.environ.get("CINEMOTION_API_URL") or "").rstrip("/")
        self.kling = kling or KlingClient()

    def _backend(self, method, path, fields=None, files=None, json_body=None):
        url = f"{self.backend_url}{path}"
        headers = {}
        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode()
            headers["Content-Type"] = "application/json"
        elif fields is not None or files is not None:
            data, content_type = _encode_multipart(fields or {}, files or {})
            headers["Content-Type"] = content_type
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", errors="replace")
            parsed = {}
            try:
                loaded = json.loads(body) if body else {}
                if isinstance(loaded, dict):
                    parsed = loaded
            except json.JSONDecodeError:
                parsed = {}
            raise RuntimeError(f"HTTP {err.code}: {parsed.get('error') or parsed.get('message') or body}") from err

    def generate(self, start_path, feature="camera", duration=5, resolution="1080p", mode="pro",
                 model=None, movement="dolly-forward", transition="day-to-night",
                 season_pair="summer-autumn", workflow="single-frame", end_path=None,
                 custom_prompt="", prompt=None, on_progress=None, should_stop=None):
        prompt = prompt or build_prompt(
            feature, duration, movement, transition, season_pair, custom_prompt, bool(end_path)
        )
        raise_if_stopped(should_stop)
        if self.backend_url:
            return self._generate_via_backend(
                start_path, end_path, feature, duration, resolution, mode, model,
                movement, transition, season_pair, workflow, custom_prompt, prompt, on_progress,
                should_stop,
            )
        return self._generate_via_kling(
            start_path, end_path, feature, duration, resolution, model,
            movement, transition, season_pair, workflow, custom_prompt, prompt, on_progress,
            should_stop,
        )

    def _generate_via_backend(self, start_path, end_path, feature, duration, resolution, mode, model,
                              movement, transition, season_pair, workflow, custom_prompt, prompt, on_progress,
                              should_stop=None):
        fields = {
            "prompt": prompt,
            "feature": feature,
            "duration": str(duration),
            "resolution": resolution,
            "mode": mode,
            "model": model or os.environ.get("KLING_MODEL", "kling-4.0"),
            "movement": movement,
            "transition": transition,
            "seasonPair": season_pair,
            "workflow": workflow,
            "customPrompt": custom_prompt,
        }
        files = {"image": start_path}
        if end_path:
            files["endImage"] = end_path
        created = self._backend("POST", "/api/generate-video", fields=fields, files=files)
        raise_if_stopped(should_stop)
        job_id = created.get("jobId")
        if not job_id:
            raise RuntimeError(created.get("error") or "Backend did not return a job id")
        while True:
            raise_if_stopped(should_stop)
            status = self._backend("GET", f"/api/status/{job_id}")
            if on_progress:
                on_progress(status)
            if status.get("status") == "completed":
                return status
            if status.get("status") == "failed":
                raise RuntimeError(status.get("error") or "Generation failed")
            interruptible_sleep(4, should_stop=should_stop)

    def _file_b64(self, path):
        import base64
        with open(path, "rb") as handle:
            return base64.b64encode(handle.read()).decode("ascii")

    def _generate_via_kling(self, start_path, end_path, feature, duration, resolution, model,
                            movement, transition, season_pair, workflow, custom_prompt, prompt, on_progress,
                            should_stop=None):
        raise_if_stopped(should_stop)
        start_b64 = self._file_b64(start_path)
        end_b64 = self._file_b64(end_path) if end_path else None
        if feature == "transition" and workflow == "generated-end-frame" and not end_b64:
            image_task = self.kling.create_end_frame(start_b64, end_frame_prompt(transition, season_pair, custom_prompt))
            image_url = self.kling.wait_for_image(image_task, should_stop=should_stop, on_progress=on_progress)
            raise_if_stopped(should_stop)
            tmp = start_path + ".end.jpg"
            self.kling.download(image_url, tmp)
            end_b64 = self._file_b64(tmp)
        raise_if_stopped(should_stop)
        task_id = self.kling.create_image_to_video(
            start_b64, prompt, duration=duration, resolution=resolution, end_image=end_b64, model=model,
            feature=feature, movement=movement,
        )
        return self.kling.wait_for_task(task_id, on_progress=on_progress, should_stop=should_stop)

    def download_video(self, video_url, dest_path, should_stop=None):
        raise_if_stopped(should_stop)
        self.kling.download(video_url, dest_path)
        raise_if_stopped(should_stop)
        return dest_path
