# CineMotion Audit

Audit date: 26 December 2026  
Scope: frontend, backend, prompt templates, API integrations, config, error handling, and unused or retired model IDs.

## Summary

CineMotion Pro was a working MVP for turning listing photos into short camera-move clips. It depended on Runway Gen-4 Turbo and a retired Claude Sonnet 4 snapshot. Several UI settings were collected and then ignored. Prompt failures were hidden behind generic fallbacks. There was no DaVinci Resolve integration, no start/end-frame interpolation, and no AI transition or timelapse features.

This branch migrates generation to the official Kling API, makes prompt models configurable with explicit errors, honors duration and resolution end-to-end, expands camera-move templates, and adds a Resolve Studio Python plugin.

## Findings

### Critical

1. **Retired prompt model ID.**  
   `backend/server.js` called Claude with `claude-sonnet-4-20250514`. That snapshot retired on 15 June 2026. Prompt generation would fail in production.

2. **Silent prompt fallbacks.**  
   When Claude failed, the backend returned a generic movement prompt with HTTP 200. The frontend also swallowed errors and substituted local defaults. Operators could not tell that vision analysis had failed.

3. **Resolution was ignored.**  
   The UI offered 1080p / 720p / 360p and posted `resolution`, but `generateVideoRunway()` always sent `ratio: '1280:720'`. Images were also resized to 1280x720 before upload.

4. **Duration was only partly honored.**  
   Duration reached Runway, but Luma and Replicate helpers ignored it. Batch generation defaulted to Replicate and dropped duration entirely.

5. **Provider mismatch and dead code.**  
   Runway, Replicate, and Luma helpers lived in one file. Luma was called with a base64 data URI even though that helper expected a public image URL. Replicate used a hard-coded Stable Video Diffusion version string and passed a `prompt` that SVD does not use. Status mapping assumed Runway's `SUCCEEDED` / `RUNNING` values for every provider.

### High

6. **Camera-move prompts encouraged geometric drift.**  
   Orbit prompts asked the model to rotate walls around furniture. Crane-up described a bird's-eye floor reveal rather than a controlled rise. Lateral moves mixed camera direction with on-screen slide direction. Full 360 orbits invent unseen rooms, which is unsafe for listing work.

7. **Prompt length was capped for Runway, not the current provider.**  
   The 950-character Runway limit truncated useful cinematography instructions. Kling 4.0 accepts much longer prompts.

8. **Job IDs and cleanup were fragile.**  
   Jobs were keyed by provider task IDs in memory. Cleanup used the original filename, while Multer stored files under random names. Regenerating a video always called Runway even if another provider had been selected.

9. **Frontend API URL was hard-coded** to `http://localhost:3001/api`. Downloads fetched the provider URL directly, which fails when the CDN blocks browser CORS.

10. **No tests, no health details, no catalog endpoint.**  
    There was no automated coverage for providers, prompts, or Resolve scripting.

### Medium

11. Docs still described Raspberry Pi setup, Gen-3, and three unused providers. `package-backend.json`, `App.jsx.backup`, and `test-runway.js` were leftover scaffolding.
12. CORS allowed every origin. Uploaded files were never deleted after generation.
13. `claude-sonnet-4-20250514` was also advertised in the README as "Claude Sonnet 4".
14. The crop UI state existed in comments/imports (`Crop`) but was unused.
15. `.gitignore` ignored `package-lock.json`, which makes installs less reproducible.

## Why non-dolly camera moves failed

Joe's production note matches the code: only dolly forward and dolly backward were reliable. The other moves failed for stacked reasons, not a single typo.

1. **Retired Claude prompt enhancer, then a silent fallback.**  
   Prompt generation used `claude-sonnet-4-20250514`, which retired on 15 June 2026. When that call failed, the backend returned a short generic fallback and HTTP 200. Dolly fallbacks still described a simple push or pull, which older video models can often fake. Lateral, crane, orbit, and tilt fallbacks were one-liners with no geometry constraints, so those jobs started from weak instructions.

2. **The original non-dolly prompts asked the model to warp the room.**  
   Orbit prompts told the model that walls should rotate around furniture: "Fireplace starts on left wall, rotates to back wall, then to right wall." That is a morph, not a camera move. Crane-up described the floor expanding and the ceiling leaving frame, which fights a real rise. Lateral prompts mixed camera direction with on-screen slide direction (`dolly-left` was described as "moving left to right"). Ambiguous wording is enough for a video model to invent a zoom, a pan, or a melt.

3. **No negative prompt and no structured camera parameters.**  
   Runway Gen-4 Turbo received only `promptText`, a still, duration, and a fixed 1280:720 ratio. There was no `negative_prompt`, no camera-axis control, and no distinction between a truck, a pan, and a tilt. Dolly in/out can succeed as a slow zoom-like push. A slider or orbit needs either a structured camera parameter or a much tighter prompt. The MVP had neither.

4. **Resolution and duration were not reliable controls.**  
   The UI posted resolution, but Runway always got 720p. Duration reached Runway, then disappeared on the unused Luma/Replicate paths. Inconsistent output settings made it harder to tell a bad move from a bad config.

5. **Full orbits and invented coverage.**  
   A 360-style orbit asks the model to show walls that were never in the still. Listing photos do not contain that coverage, so the model hallucinates architecture. That failure mode almost never appears on a short dolly.

The fix in this branch is layered: current Claude model with hard errors, rewritten geometry-preserving prompts, a shared negative prompt, and Kling structured `camera_control` wherever the selected model and shot type allow it.

## Camera movement template review

Existing moves: dolly forward/back, dolly left/right, crane up/down, orbit clockwise/counter-clockwise.

Recommended changes, now implemented:

- Keep motion slow and stabilized.
- Lock architectural geometry: planar walls, vertical lines, rectangular openings.
- Replace full orbits with short hero arcs of about 20–35 degrees.
- Describe crane/jib as a rise that reveals volume and ceiling, not a morphing bird's-eye view.
- Align slider direction with camera travel and on-screen parallax.

Added high-value listing and commercial moves that were missing:

- Hero arc left / right
- Tilt-up ceiling reveal
- Pedestal up
- Foreground parallax left / right
- Window-to-view reveal
- Aerial drone ascend
- Aerial drone pull-back
- Kitchen island slider
- Pan left / pan right
- Ascending dolly push-in

The original eight IDs remain so existing habits still work, with rewritten prompts. Pan left and pan right were added because the old app had no dedicated pan, and pans were being confused with lateral trucks.

## Kling camera_control vs prompt-driven motion

Structured `camera_control` lives on the legacy image-to-video endpoint `POST /v1/videos/image2video`. Official constraints that matter here:

- `type: "simple"` plus one non-zero axis in `config`: `horizontal`, `vertical`, `pan`, `tilt`, `roll`, `zoom`, each from -10 to 10.
- Presets: `down_back`, `forward_up`, `right_turn_forward`, `left_turn_forward`.
- `camera_control` cannot be combined with an end frame / `image_tail`.
- Current capability notes: `kling-v3` supports camera control in `std` and `pro`, not in 4K. `kling-v1` supports it at 5 seconds. `kling-v1-5` supports simple control in pro mode. `kling-2.6`, `kling-4.0`, `kling-4.5-preview`, and Omni models do not expose this parameter on the current image-to-video APIs.

Default behavior (`KLING_CAMERA_CONTROL=off`):

- Camera-move jobs stay on the selected Flagship model (`kling-4.0`, `kling-4.5-preview`, `kling-4.0-flash`) and use geometry-lock prompts plus the shared negative prompt.
- The $9 Flagship Trial Pack covers only those three models and cannot bill `kling-v3`, which needs a separate Advanced pack.
- `KLING_CAMERA_CONTROL=auto` or `on` remains an explicit opt-in. In that mode, mapped camera moves can route to `kling-v3` for structured `camera_control`.
- Transitions, timelapse, 4K, and two-frame jobs stay prompt-driven.
- If an opt-in `camera_control` request is rejected, the client retries once with prompt-driven motion.
- `kling-4.5-preview` accepts `480p` draft mode for low-cost tests. `kling-4.0-flash` is `720p` only. Unsupported resolutions are clamped to the nearest value the selected model allows.

The table below describes the opt-in `camera_control` mapping. With the default `off` setting, every move uses the prompt-driven path.

| Move | Motion path | Kling control |
| --- | --- | --- |
| Slow Dolly Push-In | `camera_control` | `simple` / `zoom: 4` |
| Pull-Back Room Reveal | `camera_control` | `simple` / `zoom: -4` |
| Lateral Slider Left | `camera_control` | `simple` / `horizontal: -4` |
| Lateral Slider Right | `camera_control` | `simple` / `horizontal: 4` |
| Crane / Jib Rise | `camera_control` | `simple` / `vertical: 4` |
| Crane / Jib Descend | `camera_control` | `simple` / `vertical: -4` |
| Pedestal Up | `camera_control` | `simple` / `vertical: 3` |
| Pan Left / Pan Right | `camera_control` | `simple` / `pan: ±4` |
| Tilt-Up Ceiling | `camera_control` | `simple` / `tilt: 3` |
| Aerial Drone Ascend | `camera_control` | `simple` / `vertical: 5` |
| Aerial Drone Pull-Back | `camera_control` | preset `down_back` |
| Window Reveal | `camera_control` | `simple` / `zoom` |
| Foreground Parallax Left / Right, Kitchen Slider | `camera_control` | `simple` / `horizontal` |
| Hero Arc Left / Right | `camera_control` | presets `left_turn_forward` / `right_turn_forward` |
| Ascending Dolly Push-In | `camera_control` | preset `forward_up` |
| Gentle Hero Orbit CW / CCW | prompt-driven | single-axis control cannot describe an orbit; prompt keeps the arc short and geometry locked |

Every camera-move request also sends this negative prompt: warped walls, bent vertical lines, melting architecture, morphing furniture, fisheye distortion, handheld shake, jump cuts, invented rooms, changing floor plan, flickering geometry.

## What this branch changes

- Kling official API provider with API-key or legacy AK/SK JWT auth, configurable base URL and model, single-frame I2V, start+end frame interpolation (`first_frame`/`last_frame`, plus legacy `image`/`image_tail`), and structured `camera_control` with prompt fallback.
- Configurable Claude model, default `claude-sonnet-5-6`. Failures return the provider error and model ID.
- Duration, resolution, mode, and model travel from UI to Kling settings, including `480p` draft on `kling-4.5-preview` and `720p`-only `kling-4.0-flash`.
- `KLING_CAMERA_CONTROL` defaults to `off` so Flagship Trial Pack jobs are not routed to `kling-v3`.
- AI transitions: day-to-night, virtual staging, pond fill, seasons, custom before/after. Still workflows: single-frame, generated end frame, uploaded after frame.
- Interior shadow timelapse with a locked camera.
- DaVinci Resolve Studio Python plugin with frame grab, generation, Media Pool import, and optional timeline append.
- Unit tests for the Kling client, prompt builders, Claude error reporting, and a mocked Resolve bridge.

## Remaining follow-ups

- Persist jobs in a database if the backend must survive restarts.
- Add a Resolve MCP path for the later Standard-walkthrough auto-edit pipeline. That work belongs to the Master Plan initiative **End-to-End Shoot-to-HDPhotoHub Automation** (Production Ops Bot), not a new bot created by this CineMotion task.
- Validate first/last-frame quality on real listing pairs inside Resolve.
- Consider 4K delivery presets once Kling 4.0 4K jobs are budgeted.
- Restore committed lockfiles for reproducible installs.
