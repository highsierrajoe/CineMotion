# CineMotion Pro

AI video tools for High Sierra Media listing and commercial work. CineMotion turns stills into camera-move clips, AI transitions, and interior shadow timelapses with the Kling API, and can run from the web app or from DaVinci Resolve Studio.

## Features

- Kling image-to-video with configurable model, mode, duration, and resolution
- Start + end frame interpolation for seamless transitions
- 21 real-estate camera moves with geometry-preserving prompts, structured Kling `camera_control` where supported, and prompt fallback otherwise
- AI transitions: day-to-night, virtual staging, pond fill, seasons, custom before/after
- Interior shadow timelapse from a single still
- Claude Vision prompt enhancement with a configurable model ID
- DaVinci Resolve Studio plugin for grabbing frames, generating clips, and importing them into a `CineMotion` bin

## Setup

### Backend

```bash
cd backend
npm install
cp env.example .env
# add KLING_API_KEY and ANTHROPIC_API_KEY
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
| `KLING_MODEL` | Default `kling-4.0`. Also supports `kling-4.5-preview`, `kling-3.0`, `kling-2.6`. |
| `KLING_MODE` | `pro` or `standard`. Used when resolution is omitted. |
| `KLING_DURATION` | Default clip length, `5` or `10`. |
| `KLING_RESOLUTION` | `720p`, `1080p`, or `4k` depending on the model. |
| `KLING_CAMERA_CONTROL` | `auto` (default), `on`, or `off`. Auto sends structured camera moves to a `camera_control`-capable model. |
| `KLING_CAMERA_CONTROL_MODEL` | Default `kling-v3`. Used when the selected model cannot take `camera_control`. |
| `KLING_IMAGE_MODEL` | Image model used to generate an end frame from a still. Default `kling-4.0`. |
| `ANTHROPIC_API_KEY` | Claude key for prompt enhancement. |
| `ANTHROPIC_MODEL` | Default `claude-sonnet-5-6`. Change this if Anthropic retires the current ID. |
| `CINEMOTION_API_URL` | Used by the Resolve plugin, for example `http://localhost:3001`. |

Create a Kling key in the [Kling developer console](https://app.klingai.com/global/dev). Create an Anthropic key at [console.anthropic.com](https://console.anthropic.com/settings/keys).

## Camera moves and Kling camera_control

Dolly in/out used to be the only reliable CineMotion moves. Lateral slides, pans, tilts, cranes, and orbits failed because the old prompts were vague or asked the model to warp walls, Claude failures silently fell back to weak text, and Runway received no structured camera parameters.

CineMotion now uses Kling `camera_control` on `POST /v1/videos/image2video` when the shot is a single-frame camera move and the control model supports it. `kling-v3` accepts `camera_control` in standard and pro modes, not 4K. `camera_control` cannot be combined with an end frame. Kling 4.0 / 4.5 / 2.6 image-to-video APIs do not expose this field, so `KLING_CAMERA_CONTROL=auto` routes those camera-move jobs to `kling-v3`. Transitions, timelapse, 4K, and start+end-frame jobs stay prompt-driven and include a geometry negative prompt.

| Moves | Path |
| --- | --- |
| Dolly, slider, crane, pedestal, pan, tilt, drone ascend, doorway/window push, parallax, kitchen slider | `camera_control` `simple` axes: zoom, horizontal, vertical, pan, tilt |
| Hero arc left/right, aerial pull-back | `camera_control` presets `left_turn_forward`, `right_turn_forward`, `down_back` |
| Gentle hero orbit CW/CCW | Prompt-driven. A single camera axis cannot describe an orbit without warping the room. |

If Kling rejects `camera_control`, the client retries once with prompt + negative prompt.

## DaVinci Resolve plugin (macOS, Resolve Studio)

The plugin uses Resolve's Python Scripting API and UIManager. UIManager requires DaVinci Resolve Studio.

1. Start the CineMotion backend, or export `KLING_API_KEY` if you want the plugin to call Kling directly.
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

3. If Resolve is launched from Finder, start it from Terminal so environment variables are visible:

```bash
set -a
source ~/.cinemotion.env
set +a
open -a "DaVinci Resolve"
```

4. In Resolve: **Workspace > Scripts > CineMotion**.

### Resolve workflow

1. Choose Camera Move, AI Transition, or Shadow Timelapse.
2. Grab frames from the playhead, timeline In/Out marks, two selected clips, or Media Pool stills.
3. For a still-to-transition shot, choose single-frame, generate an end frame, or supply an after frame.
4. Generate. The clip downloads to `~/Movies/CineMotion/<Project>/<YYYYMMDD>/`, imports into the `CineMotion` bin, and can append to the active timeline.

The plugin uses only the Python standard library so it can run inside Resolve's bundled interpreter.

## API

- `GET /api/catalog` — camera moves, transitions, defaults
- `POST /api/generate-prompt` — Claude Vision prompt; returns an error if the model ID is invalid
- `POST /api/template-prompt` — local template prompt
- `POST /api/generate-video` — multipart `image`, optional `endImage`, plus feature settings
- `GET /api/status/:jobId` — poll Kling task status
- `GET /api/download/:jobId` — download the finished MP4

## Audit

See [AUDIT.md](AUDIT.md) for the full findings and follow-up list.
