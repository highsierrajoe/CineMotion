"""HTTP client for the CineMotion backend, with a direct Gemini/Kling fallback."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import uuid
import urllib.error
import urllib.request

from .end_frame import generate_end_frame
from .gemini import GeminiClient
from .kling import KlingClient, interruptible_sleep, raise_if_stopped
from .media import save_downloaded_clip
from .prompts import (
    MOVING_TWILIGHT_BACKEND_REQUIRED,
    build_prompt,
    end_frame_prompt,
    is_moving_effect,
    normalize_camera_move,
    normalize_timelapse_motion,
)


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


class BackendOfflineError(RuntimeError):
    def __init__(self, url):
        super().__init__(
            f"The CineMotion server is not running at {url}. Start it in Terminal with: "
            "cd ~/Documents/CineMotion/backend && nohup node server.js > /tmp/cinemotion-backend.log 2>&1 < /dev/null &"
        )


class CineMotionClient:
    def __init__(self, backend_url=None, kling=None, gemini=None):
        self.backend_url = (backend_url or os.environ.get("CINEMOTION_API_URL") or "").rstrip("/")
        self.kling = kling or KlingClient()
        self.gemini = gemini or GeminiClient()
        self.last_end_frame_provider = None
        self.last_job_id = None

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
        except urllib.error.URLError as err:
            if isinstance(err.reason, ConnectionRefusedError):
                raise BackendOfflineError(self.backend_url) from err
            raise

    def generate(self, start_path, feature="camera", duration=3, resolution="1080p", mode="pro",
                 model=None, movement="dolly-forward", transition="day-to-night",
                 season_pair="summer-autumn", workflow="single-frame", end_path=None,
                 custom_prompt="", prompt=None, on_progress=None, should_stop=None,
                 timelapse_motion=None, pause_for_preview=False):
        self.last_end_frame_provider = None
        self.last_job_id = None
        raise_if_stopped(should_stop)
        motion = None
        if timelapse_motion not in (None, ""):
            motion = normalize_camera_move(timelapse_motion)
            if motion is None:
                motion = normalize_timelapse_motion(timelapse_motion)
            if motion is None:
                raise RuntimeError("Camera Move must be a supported move or Static (No Motion).")
        moving_effect = is_moving_effect(feature, transition, motion or "none", bool(end_path))
        if moving_effect:
            # Backend builds the Stage 4 moving-camera transition prompt.
            prompt = None
        else:
            prompt = prompt or build_prompt(
                feature, duration, movement, transition, season_pair, custom_prompt, bool(end_path)
            )
        if self.backend_url:
            return self._generate_via_backend(
                start_path, end_path, feature, duration, resolution, mode, model,
                movement, transition, season_pair, workflow, custom_prompt, prompt, on_progress,
                should_stop, motion, pause_for_preview,
            )
        if is_moving_effect(feature, transition, motion or "none", bool(end_path)):
            raise RuntimeError(MOVING_TWILIGHT_BACKEND_REQUIRED)
        return self._generate_via_kling(
            start_path, end_path, feature, duration, resolution, model,
            movement, transition, season_pair, workflow, custom_prompt, prompt, on_progress,
            should_stop,
        )

    def cancel_active_job(self):
        if not self.backend_url or not self.last_job_id:
            return None
        try:
            return self._backend("POST", f"/api/cancel/{self.last_job_id}")
        except Exception:
            return None

    def _generate_via_backend(self, start_path, end_path, feature, duration, resolution, mode, model,
                              movement, transition, season_pair, workflow, custom_prompt, prompt, on_progress,
                              should_stop=None, timelapse_motion=None, pause_for_preview=False):
        fields = {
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
        if prompt:
            fields["prompt"] = prompt
        if feature == "transition" and timelapse_motion not in (None, ""):
            fields["timelapseMotion"] = timelapse_motion or "none"
        if pause_for_preview:
            fields["pauseForPreview"] = "true"
        files = {"image": start_path}
        if end_path:
            files["endImage"] = end_path
        created = self._backend("POST", "/api/generate-video", fields=fields, files=files)
        raise_if_stopped(should_stop)
        job_id = created.get("jobId")
        if not job_id:
            raise RuntimeError(created.get("error") or "Backend did not return a job id")
        self.last_job_id = job_id
        self.last_end_frame_provider = created.get("endFrameProvider")
        if on_progress:
            on_progress({
                "status": created.get("status") or "processing",
                "progress": created.get("progress") or 12,
                "stage": created.get("stage"),
                "stageLabel": created.get("stageLabel"),
                "endFrameProvider": self.last_end_frame_provider,
                "jobId": job_id,
            })
        while True:
            if callable(should_stop) and should_stop():
                self.cancel_active_job()
                raise_if_stopped(should_stop)
            status = self._backend("GET", f"/api/status/{job_id}")
            if self.last_end_frame_provider and not status.get("endFrameProvider"):
                status["endFrameProvider"] = self.last_end_frame_provider
            if status.get("endFrameProvider"):
                self.last_end_frame_provider = status.get("endFrameProvider")
            if on_progress:
                on_progress(status)
            if status.get("status") == "completed":
                return status
            if status.get("status") == "awaiting_preview":
                return status
            if status.get("status") == "failed":
                raise RuntimeError(status.get("error") or "Generation failed")
            interruptible_sleep(4, should_stop=should_stop)

    def save_image_url(self, image_url, dest_path):
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        if str(image_url).startswith("data:"):
            payload = str(image_url).split(",", 1)[1]
            with open(dest_path, "wb") as handle:
                handle.write(base64.b64decode(payload))
            return dest_path
        if str(image_url).startswith("/") and self.backend_url:
            image_url = f"{self.backend_url}{image_url}"
        with urllib.request.urlopen(image_url, timeout=180) as response:
            data = response.read()
        with open(dest_path, "wb") as handle:
            handle.write(data)
        return dest_path

    def generate_end_frame(self, start_path, dest_path, transition="day-to-night",
                           season_pair="summer-autumn", custom_prompt="", should_stop=None):
        raise_if_stopped(should_stop)
        if self.backend_url:
            result = self._backend(
                "POST",
                "/api/generate-end-frame",
                fields={
                    "transition": transition,
                    "seasonPair": season_pair,
                    "customPrompt": custom_prompt,
                },
                files={"image": start_path},
            )
            image_url = result.get("imageUrl")
            if not image_url:
                raise RuntimeError(result.get("error") or "End-frame generation returned no image")
            self.last_end_frame_provider = result.get("endFrameProvider")
            return {
                "path": self.save_image_url(image_url, dest_path),
                "provider": result.get("endFrameProvider"),
                "prompt": result.get("prompt"),
            }
        start_b64 = self._file_b64(start_path)
        generated = generate_end_frame(
            start_b64,
            end_frame_prompt(transition, season_pair, custom_prompt),
            kling=self.kling,
            gemini=self.gemini,
            should_stop=should_stop,
        )
        self.last_end_frame_provider = generated.get("provider")
        if generated.get("bytes"):
            with open(dest_path, "wb") as handle:
                handle.write(generated["bytes"])
        else:
            self.kling.download(generated["imageUrl"], dest_path)
        return {"path": dest_path, "provider": generated.get("provider")}

    def continue_moving_twilight(self, job_id, on_progress=None, should_stop=None):
        if not self.backend_url:
            raise RuntimeError("Moving twilight preview requires the CineMotion backend")
        created = self._backend("POST", f"/api/moving-twilight/{job_id}/continue")
        self.last_job_id = job_id
        if on_progress:
            on_progress(created)
        while True:
            if callable(should_stop) and should_stop():
                self.cancel_active_job()
                raise_if_stopped(should_stop)
            status = self._backend("GET", f"/api/status/{job_id}")
            if on_progress:
                on_progress(status)
            if status.get("status") == "completed":
                return status
            if status.get("status") == "failed":
                raise RuntimeError(status.get("error") or "Generation failed")
            interruptible_sleep(4, should_stop=should_stop)

    def regenerate_moving_twilight_end_frame(self, job_id, custom_prompt=""):
        if not self.backend_url:
            raise RuntimeError("Moving twilight preview requires the CineMotion backend")
        return self._backend(
            "POST",
            f"/api/moving-twilight/{job_id}/regenerate-end-frame",
            json_body={"customPrompt": custom_prompt},
        )

    def download_preview_frames(self, status, start_dest, end_dest):
        start_url = (status or {}).get("startFrameUrl")
        end_url = (status or {}).get("endFrameUrl")
        if not start_url or not end_url:
            raise RuntimeError("Preview frames are not ready")
        return {
            "start": self.save_image_url(start_url, start_dest),
            "end": self.save_image_url(end_url, end_dest),
        }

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
            generated = generate_end_frame(
                start_b64,
                end_frame_prompt(transition, season_pair, custom_prompt),
                kling=self.kling,
                gemini=self.gemini,
                should_stop=should_stop,
                on_progress=on_progress,
            )
            self.last_end_frame_provider = generated.get("provider")
            raise_if_stopped(should_stop)
            tmp = start_path + ".end.jpg"
            if generated.get("bytes"):
                with open(tmp, "wb") as handle:
                    handle.write(generated["bytes"])
            else:
                self.kling.download(generated["imageUrl"], tmp)
            end_b64 = self._file_b64(tmp)
        raise_if_stopped(should_stop)
        task_id = self.kling.create_image_to_video(
            start_b64, prompt, duration=duration, resolution=resolution, end_image=end_b64, model=model,
            feature=feature, movement=movement,
        )
        result = self.kling.wait_for_task(task_id, on_progress=on_progress, should_stop=should_stop)
        if self.last_end_frame_provider:
            result["endFrameProvider"] = self.last_end_frame_provider
        return result

    def download_video(self, video_url, dest_path, should_stop=None, log=None):
        def _download(tmp_path):
            self.kling.download(video_url, tmp_path)

        return save_downloaded_clip(
            _download,
            dest_path,
            should_stop=should_stop,
            log=log,
        )
