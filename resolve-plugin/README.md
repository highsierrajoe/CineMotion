# CineMotion Resolve plugin

DaVinci Resolve Studio script for grabbing frames, generating Kling clips, and importing them into a `CineMotion` bin.

## Install (macOS)

```bash
cd resolve-plugin
chmod +x install_macos.sh
./install_macos.sh
```

The installer copies `CineMotion.py` and the `cinemotion/` package to:

```text
~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/
```

## Environment for Dock launches

Resolve launched from the Dock or Finder does not load shell profiles. The plugin reads `~/.cinemotion.env` at startup, so you can open DaVinci Resolve normally after that file is configured.

Example:

```bash
# ~/.cinemotion.env
CINEMOTION_API_URL=http://localhost:3001
KLING_API_KEY=
KLING_ACCESS_KEY=
KLING_SECRET_KEY=
KLING_BASE_URL=https://api-singapore.klingai.com
KLING_MODEL=kling-4.0
GEMINI_API_KEY=
GEMINI_IMAGE_MODEL=gemini-nano-banana-2.1
END_FRAME_PROVIDER=auto
# Optional. Resolve launched from the Dock often cannot see Homebrew on PATH.
FFMPEG_PATH=/opt/homebrew/bin/ffmpeg
```

The parser accepts comments, blank lines, optional `export ` prefixes, and quoted values. Variables already set in the process environment are left unchanged.

Start the CineMotion backend if you want the plugin to call `CINEMOTION_API_URL`. Otherwise set `KLING_API_KEY` so the plugin can call Kling directly. For generated end frames (`day-to-night`, `virtual-staging`, `pond-fill`, `seasons`, `custom`), set `GEMINI_API_KEY` to edit the still with Nano Banana. `END_FRAME_PROVIDER=auto` uses Gemini whenever `GEMINI_API_KEY` is set, otherwise Kling. `gemini` or `kling` force that provider and report a clear error if its key is missing.

When the plugin talks to the local backend, the generate-video response includes `endFrameProvider` if an end frame was generated, and the Log window records `End frame generated with gemini` or `End frame generated with kling`. Direct mode uses the same provider selection and writes the Gemini-edited still into Kling two-frame generation.

AI Effects uses three explicit workflows: **Image → Camera Move → AI Effect**, **Video Clip → AI Effect**, and **Static Image → AI Effect**. The first workflow runs the backend four-stage pipeline for every effect preset: generate the selected camera move, extract first/last frames, convert the last frame with Nano Banana, then interpolate with Kling. That moving workflow requires `CINEMOTION_API_URL`.

## Launch

1. Open DaVinci Resolve Studio from the Dock, Finder, or Terminal.
2. Choose **Workspace > Scripts > CineMotion**.

Resolve 21.2 can execute menu scripts without defining `__file__` or `__name__ == "__main__"`. The plugin locates its install directory from the script path, `inspect` frame filenames, `CINEMOTION_PLUGIN_DIR`, or the standard macOS Utility folders, then opens the UI with the Resolve-injected `resolve`, `fusion`, `fu`, `bmd`, `app`, and `comp` objects. Those names are captured at module top-level so they are found whether Resolve puts them in script locals, globals, or `builtins`. Utility scripts often inject `fu` and set `app` to Fusion, so the plugin treats `app` as Resolve only when it exposes `GetProjectManager`. If those objects are missing, it loads `fusionscript` or adds the default Resolve `Developer/Scripting/Modules` directory to `sys.path`. On Resolve 21.2 macOS, `Workspace > Scripts` may inject only `bmd`, and `bmd.scriptapp("Resolve")` can return `None` because the script host is bound to the Mac LAN IP. The plugin then calls `bmd.pinghosts()` and reconnects with that IP, and it obtains Fusion through `resolve.Fusion()`. If the UI still cannot see Resolve or Fusion, the startup error lists the host keys Resolve exposed.

## UI notes

- The window uses a Resolve-dark four-tab layout: **Image to Video**, **AI Effects**, **Batch Bin**, and **Speed Ramps**. Tab pages live in a `ui:Stack` so unused controls are not left on screen. A second Stack at the bottom shows the Advanced AI settings and log, or only the log on Speed Ramps. TabBar changes are handled with Fusion's `CurrentChanged` event (`Events: {CurrentChanged: true}`), and the active tab index is tracked in Python because Resolve 21.2 can report an offset `Stack.CurrentIndex`. The TabBar label escapes `&` as `&&` so Qt does not treat it as a mnemonic.
- The window opens at 820×780 with a minimum size of 780×700. After `Show()`, the plugin calls `Resize` and `RecalcLayout` so Resolve 21.2 on macOS does not clip the tabs, Close button, or Resolution dropdown.
- Camera Move and Duration sit on the left beside their labels. Duration uses a compact 2-digit LineEdit with no `s` suffix and a visible default of `3`. Camera Move stays enabled for **Image → Camera Move → AI Effect** and Batch Image to Video / Image → Camera Move modes, and is greyed out with a dimmed label for **Video Clip → AI Effect** and **Static Image → AI Effect**.
- **Refresh** is workflow-aware. On **Image to Video**, Refresh and Generate read the selected Media Pool still or source clip only. A selected photo is used as-is; a selected video clip exports the Source Viewer `I` mark frame, or frame 0, with `MediaPoolItem.ExportFrame`. Image to Video never falls back to the timeline clip or playhead. The Source card shows a confirmation thumbnail of that image. On **Image → Camera Move → AI Effect** and **Static Image → AI Effect**, Refresh checks the selected Media Pool still first so a timeline video cannot hijack a photo, then a still under the playhead, then the current timeline frame. On **Video Clip → AI Effect**, it reads Source Viewer `I`/`O` marks on the selected Media Pool clip (`MediaPoolItem.GetMarkInOut()`), then Timeline `I`/`O` marks, then any marked video clip in the current Media Pool folder (then other project bins), then an unmarked selected Media Pool video, then a video clip under the playhead. A still photo is never used as the video source. Switching the Workflow dropdown between an image workflow and **Video Clip → AI Effect** refreshes the Source card so a still cannot linger in video mode. Duration syncs to the In-to-Out span. If the Media Pool clip has no marks yet, the Source card notes `Using full clip (mark I/O in Source Viewer and click Refresh to trim)`. Frames are grabbed with Resolve 21.2 `ExportFrame` when available, with `ExportCurrentFrameAsStill` as the older-Resolve fallback. Grabbed stills use unique filenames.
- **Browse…** sits next to **Refresh** on the Image to Video and AI Effects Source cards. It opens Fusion `RequestFile()` (with a fallback picker) so you can load a `.jpg`, `.jpeg`, `.png`, `.tif`, `.tiff`, `.webp`, or `.heic` photo without importing it first. Browse is hidden for **Video Clip → AI Effect**. Image to Video shows `Select a photo or source clip in the Media Pool and click Refresh, or click Browse...`; image workflows show `Select a photo in Media Pool and click Refresh, or click Browse...`; video workflows show `Mark I / O on a video clip in the Source Viewer (or Timeline) and click Refresh.`
- The AI Effects Source card uses a compact two-page thumbnail stack. **Image → Camera Move → AI Effect** and **Static Image → AI Effect** show the single source image. **Video Clip → AI Effect** shows side-by-side In and Out frames.
- AI Effects include Sunset / Twilight, Interior Shadow / Sunbeam, Virtual Staging, the four Season Change pairs, Weather / Sky Shift, Pond Fill, and Custom Prompt. Season pairs are chosen in the Effect Preset dropdown and sent as `transition: "seasons"` with the matching `seasonPair`.
- **Preview AI end frame before sending to Kling** is off by default. When enabled, the plugin pauses after Nano Banana and shows Start / AI End thumbnails with Approve, Regenerate, and Cancel.
- Image Generation and Video Generation use styled two-label progress bars with stage, elapsed time, and percent. Kling's placeholder `50%` still falls back to a smooth time-based fill.
- Batch Bin lists nested Media Pool bins as paths, counts stills or video clips for the selected mode, runs sequentially, records per-clip failures, and offers **Retry Failed**. Modes are Image to Video, Image → Camera Move → AI Effect, Static Image → AI Effect, and Video Clip → AI Effect. The previously active Media Pool folder is restored after import.
- Model, Mode, and Resolution live in a compact **Advanced** section. Preferences persist in `~/.cinemotion-prefs.json`.
- The Log box auto-scrolls so the newest milestone stays visible.
- **Stop** cancels an active generation or polling run, logs that it was stopped, resets the progress bars, and re-enables the controls.
- **Append generated clip to the active timeline** is checked by default.
- Duration is a compact LineEdit (ComboBox fallback if Fusion rejects LineEdit). Default is `3`. Typed values are parsed as whole seconds and clamped to the selected model's range on edit, submit, or model change, then written back so the field always shows a valid number. The label shows the selected model's allowed range, such as `Duration (3–30s)` for `kling-4.0`, `Duration (3–45s)` for `kling-4.5-preview`, or `Duration (5 or 10s)` for `kling-2.6`. Video In/Out workflows also auto-fill Duration from the marked span.
- Generated clips are saved under unique names such as `DSC05560-camera-dolly-forward-123345.mp4`. Existing files are never overwritten, which avoids Resolve decoder crashes when a clip is still open in the Media Pool.
- Before import, the plugin remuxes Kling MP4s to video-only with `ffmpeg` so Resolve does not try to decode Kling's empty or malformed AAC track. If `ffmpeg` is missing, the original file is imported and a warning is written to the Log.

## Speed ramps

The **Speed Ramps** tab adds eased "whip" ramps across a cut, on the Cut or Edit page.

1. Park the playhead near a cut and click **Use Nearest Cut**. The tab shows both clips, how fast each ramp gets, and a warning when a clip is short on footage.
2. Click **Apply Whips**. To do several cuts at once, click **Add to List** at each cut first.
3. Each whip replaces its two clips on the open timeline as one compound clip. Nothing else moves. The untouched timeline is copied once to the **Whip Backups** bin.
4. To see or adjust the speed handles, go to the Edit page, select the whip and choose **Clip > Decompose in Place**. That gives two normal clips with their ramps.

If the clips have linked audio, it stays where it is but is no longer linked. Undo links it again.

Turn off **Keep on this timeline** to put the whips in a new timeline instead. Use that when a clip touches a transition, because a whip on the open timeline would lose it.

**Use whole clips** is for long clips you haven't cut down yet. Everything you laid on the timeline plays: the first clip starts with about 1.5 seconds at normal speed before it speeds up, the second ends with about 2 seconds at normal speed so there is some to trim, and the rest of both flies by in a few frames. They end up about 2.5 and 3 seconds long, and a longer clip gives a faster whip. The first clip keeps its start, and later clips stay where they are, so there is a gap after the whip. With this on, **Keyframe** changes how long the finished clips are, and the tab remembers those numbers separately. It can't be used where a clip touches a transition.

**Adjust** changes each side of the whip by whole frames, on top of the default ramp (0):

- **Keyframe**: `+` moves the speed keyframe farther from the cut for a longer, slower burst; `-` moves it closer for a shorter, faster one.
- **Ease**: `+` makes the speed change take longer; `-` makes it snappier.

The tab shows the resulting speeds and says when a clip has no room for the full amount. Settings are remembered, and each cut on the list keeps its own.

**Redo Whip** rebuilds the whip nearest the playhead with the current settings. It asks for a second click if you changed the whip after it was added, and it works only until CineMotion is closed.

To remove a whip, use Resolve's own undo (Command-Z, a few times), or go back to the backup timeline.

For whips in a new timeline, **Redo Whip** rebuilds that timeline. It replaces the last one only if nothing in it has changed since; otherwise both are kept.

The engine is `cinemotion/speed_ramp.py`, and `cinemotion/ramp_panel.py` holds the tab's state.

- `SpeedRamper(bridge).nearest_cut()` finds the straight cut closest to the playhead, on the Cut or Edit page. `plan(cut)` checks both clips and warns when there is too little spare footage. `apply([plan, ...])` adds one or more whips.
- `InPlaceRamper` in `cinemotion/ramp_in_place.py` builds the whip on a temporary timeline, makes it a compound clip and places that on the open timeline. If any step fails, the original clips are put back.
- `SpeedRamper.apply` is the new-timeline mode: it creates one timeline named `<timeline> whip` and never changes the original. The ramps are native Resolve keyframes with ease handles on the Retime Speed curve.
- Clips need to match the timeline frame rate and have no speed change yet. Use clips of 5 seconds or more for a full-strength whip.
- Resolve's API cannot set speed keyframes, so the engine edits the curves in an exported DRT and imports it. That format is undocumented. The new timeline is checked, and removed again if its layout differs or the ease is missing.
- Resolve can add a second copy of the music to the Media Pool on import. The new timeline plays that copy, so deleting it silences the music. The result lists it as a warning.

## Tests

```bash
python3 -m unittest discover -s resolve-plugin/tests -v
```
