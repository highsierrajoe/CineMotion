# CineMotion Pro

AI video tools for High Sierra Media listing and commercial work. CineMotion turns stills into camera-move clips, AI transitions, and interior shadow timelapses with the Kling API, and can run from the web app or from DaVinci Resolve Studio.

## Features

- Kling image-to-video with configurable model, mode, duration, and resolution
- Start + end frame interpolation for seamless transitions
- 21 real-estate camera moves with geometry-preserving prompts, structured Kling `camera_control` where supported, and prompt fallback otherwise
- AI transitions: day-to-night, virtual staging, pond fill, seasons, interior shadow / sunbeam, weather / sky shift, custom before/after
- One-click Image → Camera Move → AI Effect: generate a camera move from a still, extract start/end frames, convert the moved last frame with any AI effect, then interpolate with Kling start+end frames
- Gemini / Nano Banana image editing for generated end frames, with Kling kept for video animation
- Interior shadow timelapse from a single still
- Claude Vision prompt enhancement with a configurable model ID
- DaVinci Resolve Studio plugin with Camera Motion, AI Effects & Transitions, and Batch Bin tabs, three AI-effect workflows, inline Nano Banana end-frame preview, and Source Viewer / timeline In/Out frame grabbing

## Setup

### Backend

```bash
cd backend
npm install
cp env.example .env
# add KLING_API_KEY and ANTHROPIC_API_KEY
# add GEMINI_API_KEY to generate end frames with Nano Banana instead of Kling Image
npm start
```

The API listens on [http://localhost:3001](http://localhost:3001). Health check: `GET /health`.

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173).

### Tests

```bash
cd backend && npm test
python3 -m unittest discover -s resolve-plugin/tests -v
cd frontend && npm run build
```

## Environment variables

| Variable | Purpose |
| --- | --- |
| `KLING_API_KEY` | Official Kling API key. Preferred auth method. |
| `KLING_ACCESS_KEY` / `KLING_SECRET_KEY` | Legacy JWT credentials if you do not have an API key. |
| `KLING_BASE_URL` | Default `https://api-singapore.klingai.com` |
| `KLING_MODEL` | Default `kling-4.0`. Flagship Trial Pack covers `kling-4.5-preview`, `kling-4.0`, and `kling-4.0-flash`. |
| `KLING_MODE` | `pro` or `standard`. Used when resolution is omitted. |
| `KLING_DURATION` | Default clip length in whole seconds. Default `3`. Must be within the selected model's range: `kling-4.0` 3–30s, `kling-4.5-preview` 3–45s, `kling-4.0-flash` 3–20s, `kling-3.0` / `kling-v3` 3–15s, `kling-2.6` 5s or 10s. |
| `KLING_RESOLUTION` | Model-dependent: `kling-4.5-preview` supports `480p` draft and `1080p`; `kling-4.0-flash` is `720p` only; `kling-4.0` supports `720p`, `1080p`, and `4k`. |
| `KLING_CAMERA_CONTROL` | Default `off`. Camera moves stay on the selected Flagship model with geometry-lock prompts and a negative prompt. Set `auto` or `on` only with a Kling Advanced pack that can bill `kling-v3`. |
| `KLING_CAMERA_CONTROL_MODEL` | Default `kling-v3`. Used only when `KLING_CAMERA_CONTROL` is `auto` or `on`. |
| `KLING_IMAGE_MODEL` | Kling image model used to generate an end frame when the end-frame provider is Kling. Default `kling-4.0`. |
| `GEMINI_API_KEY` | Google Gemini API key for Nano Banana image editing. Used for generated end frames. |
| `GEMINI_IMAGE_MODEL` | Default `gemini-nano-banana-2.1`. Also accepts `gemini-nano-banana-3`, `gemini-3.1-flash-image`, `gemini-3.1-flash-lite-image`, and legacy `gemini-2.5-flash-image`. |
| `END_FRAME_PROVIDER` | `auto` (default), `gemini`, or `kling`. `auto` uses Gemini whenever `GEMINI_API_KEY` is set, otherwise Kling. |
| `ANTHROPIC_API_KEY` | Claude key for prompt enhancement. |
| `ANTHROPIC_MODEL` | Default `claude-sonnet-5-6`. Change this if Anthropic retires the current ID. |
| `CINEMOTION_API_URL` | Used by the Resolve plugin, for example `http://localhost:3001`. |

Create a Kling key in the [Kling developer console](https://app.klingai.com/global/dev). Create an Anthropic key at [console.anthropic.com](https://console.anthropic.com/settings/keys). Create a Gemini key at [Google AI Studio](https://aistudio.google.com/apikey).

`GET /health` reports `endFrameProvider` as `gemini` or `kling` so you can confirm which end-frame path is active. It also reports the active model's `minDuration`, `maxDuration`, and `defaultDuration`, plus `modelDurations` for every supported Kling model. Generated twilight, virtual staging, pond-fill, seasonal, and custom end frames can run on Gemini image editing, then feed the edited still into Kling two-frame video generation.

## Camera moves and Kling camera_control

Dolly in/out used to be the only reliable CineMotion moves. Lateral slides, pans, tilts, cranes, and orbits failed because the old prompts were vague or asked the model to warp walls, Claude failures silently fell back to weak text, and Runway received no structured camera parameters.

By default (`KLING_CAMERA_CONTROL=off`), camera-move jobs stay on the selected Flagship model (`kling-4.0`, `kling-4.5-preview`, or `kling-4.0-flash`) and use the rewritten geometry-lock prompts plus a negative prompt. The $9 Flagship Trial Pack cannot bill `kling-v3`.

Structured `camera_control` remains available as an explicit opt-in. Set `KLING_CAMERA_CONTROL=auto` or `on` only if the account has a Kling Advanced pack. `kling-v3` accepts `camera_control` in standard and pro modes, not 4K. `camera_control` cannot be combined with an end frame. Kling 4.0 / 4.5 / 2.6 image-to-video APIs do not expose this field, so opt-in auto mode routes those camera-move jobs to `kling-v3`. Transitions, timelapse, 4K, and start+end-frame jobs stay prompt-driven.

For low-cost Flagship tests, choose `kling-4.5-preview` at `480p` draft, or `kling-4.0-flash` at `720p`, then re-render keepers at `1080p`.

| Moves | Path |
| --- | --- |
| Dolly, slider, crane, pedestal, pan, tilt, drone ascend, window push, parallax left/right, kitchen slider | `camera_control` `simple` axes: zoom, horizontal, vertical, pan, tilt |
| Hero arc left/right, aerial pull-back, ascending dolly push-in | `camera_control` presets `left_turn_forward`, `right_turn_forward`, `down_back`, `forward_up` |
| Gentle hero orbit CW/CCW | Prompt-driven. A single camera axis cannot describe an orbit without warping the room. |

If Kling rejects `camera_control`, the client retries once with prompt + negative prompt.

## DaVinci Resolve plugin (macOS, Resolve Studio)

The plugin uses Resolve's Python Scripting API and UIManager. UIManager requires DaVinci Resolve Studio.

1. Start the CineMotion backend, or export `KLING_API_KEY` if you want the plugin to call Kling directly. Set `GEMINI_API_KEY` if generated end frames should use Nano Banana.
2. Install the script:

```bash
cd resolve-plugin
chmod +x install_macos.sh
./install_macos.sh
```

The installer copies files to:

```text
~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/CineMotion.py
~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/cinemotion/
```

All-users path, if you prefer:

```text
/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/
```

3. Put your keys in `~/.cinemotion.env`. The plugin loads that file at startup and does not overwrite variables already present in the environment. After the file is configured, open DaVinci Resolve normally from the Dock or Finder.

```bash
# ~/.cinemotion.env
CINEMOTION_API_URL=http://localhost:3001
KLING_API_KEY=your-kling-key
GEMINI_API_KEY=your-gemini-key
GEMINI_IMAGE_MODEL=gemini-nano-banana-2.1
END_FRAME_PROVIDER=auto
FFMPEG_PATH=/opt/homebrew/bin/ffmpeg
```

4. In Resolve: **Workspace > Scripts > CineMotion**.

### Resolve workflow

1. Choose Camera Move, AI Transition, or Shadow Timelapse.
2. Grab frames from the playhead, timeline In/Out marks, two selected clips, or Media Pool stills.
3. For a still-to-transition shot, choose single-frame, generate an end frame, or supply an after frame. For Day to Night, Camera Motion defaults to Dolly Forward and can be switched to Orbit Left or Static (No Motion). Duration defaults to 3 seconds and accepts any whole second in the selected model's range (for example 3–30s on `kling-4.0`). Use about 2–3s for standard listing clips and 5–10s when the edit will need a speed ramp.
4. Generate. A progress bar shows stage, elapsed time, and percent while Kling works. The clip downloads to `~/Movies/CineMotion/<Project>/<YYYYMMDD>/` under a unique name such as `DSC05560-camera-dolly-forward-123345.mp4`, imports into the `CineMotion` bin, and appends to the active timeline by default. Existing clips are never overwritten. Before import, `ffmpeg` remuxes the MP4 to video-only so Resolve does not decode Kling's empty AAC track; if `ffmpeg` is unavailable the original file is imported and a warning is logged. Use **Stop** to cancel an in-flight generation or poll loop. The Log window records milestones only: frame grab, submission, download, timeline import, stop/cancellation, and errors.

The plugin uses only the Python standard library so it can run inside Resolve's bundled interpreter.

## API

- `GET /api/catalog` — camera moves, transitions, defaults, and per-model duration bounds
- `POST /api/generate-prompt` — Claude Vision prompt; returns an error if the model ID is invalid
- `POST /api/template-prompt` — local template prompt
- `POST /api/generate-end-frame` — generate a twilight, staging, pond-fill, seasonal, or custom end frame
- `POST /api/generate-video` — multipart `image`, optional `endImage`, plus feature settings. For `feature=transition` and `transition=day-to-night`, optional `timelapseMotion` may be `none` (static), `dolly-forward`, or `orbit-counter`. Moving values run a four-stage pipeline under one `jobId`.
- `GET /api/status/:jobId` — poll Kling task status, or live `stage` / `stageLabel` / `progress` for a moving twilight job
- `POST /api/cancel/:jobId` — stop an in-flight job
- `GET /api/download/:jobId` — download the finished MP4. When `ffmpeg` is available the audio track is stripped; otherwise the original Kling file is returned.

### Moving twilight timelapse

When a daytime still should become a moving day-to-night clip, set `timelapseMotion` to `dolly-forward` or `orbit-counter` and omit `endImage`. The backend then:

1. Generates a daytime camera-move clip (`kling-4.0-flash` at 720p, `kling-4.5-preview` at 480p draft, `kling-4.0` at 1080p).
2. Extracts the first and last frames with `ffmpeg` (clear error if `ffmpeg` is missing).
3. Converts the moved last frame to twilight with the configured end-frame provider (Gemini Nano Banana by default).
4. Submits the daytime first frame plus twilight last frame to Kling (`kling-4.0` for 720p/1080p, `kling-4.5-preview` for 480p). `kling-4.0-flash` is not used for this interpolation because it does not support start+end frames.

`customPrompt` on `POST /api/generate-end-frame` is appended for `day-to-night` as well as `custom`.

## Audit

See [AUDIT.md](AUDIT.md) for the full findings and follow-up list.
