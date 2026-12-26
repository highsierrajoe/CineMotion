"""UIManager window for the CineMotion Resolve plugin."""

from __future__ import annotations

import os
import traceback

from .client import CineMotionClient
from .prompts import CAMERA_MOVES, TRANSITIONS, SEASON_PAIRS
from .resolve_bridge import ResolveBridge, ResolveBridgeError


def _get_resolve():
    try:
        import DaVinciResolveScript as dvr
        return dvr.scriptapp("Resolve")
    except Exception:
        return globals().get("resolve")


def _get_fusion():
    try:
        import DaVinciResolveScript as dvr
        return dvr.scriptapp("Fusion")
    except Exception:
        return globals().get("fusion")


def run_ui():
    resolve = _get_resolve()
    fusion = _get_fusion()
    if not resolve or not fusion:
        raise ResolveBridgeError("Launch this script from DaVinci Resolve Studio: Workspace > Scripts > CineMotion")

    bridge = ResolveBridge(resolve)
    ui = fusion.UIManager
    dispatcher = bmd.UIDispatcher(ui) if "bmd" in globals() else None
    if dispatcher is None:
        import DaVinciResolveScript as dvr
        dispatcher = dvr.UIDispatcher(ui)

    camera_ids = list(CAMERA_MOVES.keys())
    transition_ids = list(TRANSITIONS.keys())
    season_ids = list(SEASON_PAIRS.keys())

    window = dispatcher.AddWindow(
        {"ID": "CineMotionWin", "WindowTitle": "CineMotion for Resolve", "Geometry": [200, 120, 560, 720]},
        [
            ui.VGroup({"Spacing": 8}, [
                ui.Label({"Text": "High Sierra Media  ·  Kling camera moves, transitions, and timelapse", "Weight": 0}),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Feature", "Weight": 0.3}),
                    ui.ComboBox({"ID": "Feature", "Weight": 0.7}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Camera move", "Weight": 0.3}),
                    ui.ComboBox({"ID": "Move", "Weight": 0.7}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Transition", "Weight": 0.3}),
                    ui.ComboBox({"ID": "Transition", "Weight": 0.7}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Season pair", "Weight": 0.3}),
                    ui.ComboBox({"ID": "Season", "Weight": 0.7}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Frame source", "Weight": 0.3}),
                    ui.ComboBox({"ID": "Source", "Weight": 0.7}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Still workflow", "Weight": 0.3}),
                    ui.ComboBox({"ID": "Workflow", "Weight": 0.7}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Duration / Resolution / Mode", "Weight": 0.4}),
                    ui.ComboBox({"ID": "Duration", "Weight": 0.2}),
                    ui.ComboBox({"ID": "Resolution", "Weight": 0.2}),
                    ui.ComboBox({"ID": "Mode", "Weight": 0.2}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Kling model", "Weight": 0.3}),
                    ui.ComboBox({"ID": "Model", "Weight": 0.7}),
                ]),
                ui.CheckBox({"ID": "Append", "Text": "Append generated clip to the active timeline", "Weight": 0}),
                ui.TextEdit({"ID": "Log", "ReadOnly": True, "Weight": 1}),
                ui.HGroup({"Weight": 0}, [
                    ui.Button({"ID": "Grab", "Text": "Grab Frames"}),
                    ui.Button({"ID": "Generate", "Text": "Generate"}),
                    ui.Button({"ID": "Close", "Text": "Close"}),
                ]),
            ]),
        ],
    )

    items = window.GetItems()
    items["Feature"].AddItems(["camera", "transition", "timelapse"])
    items["Move"].AddItems(camera_ids)
    items["Transition"].AddItems(transition_ids)
    items["Season"].AddItems(season_ids)
    items["Source"].AddItems(["playhead", "in-out", "selected-clips", "media-pool"])
    items["Workflow"].AddItems(["single-frame", "generated-end-frame", "two-frame"])
    items["Duration"].AddItems(["5", "10"])
    items["Resolution"].AddItems(["480p", "720p", "1080p", "4k"])
    items["Mode"].AddItems(["pro", "standard"])
    items["Model"].AddItems(["kling-4.0", "kling-4.5-preview", "kling-4.0-flash", "kling-3.0", "kling-v3", "kling-2.6"])

    state = {"before": None, "after": None}

    def log(message):
        current = items["Log"].PlainText or ""
        items["Log"].PlainText = (current + "\n" + message).strip()

    def grab(_event=None):
        try:
            folder = os.path.join(bridge.output_dir(), "frames")
            source = items["Source"].CurrentText
            if source == "media-pool":
                paths = bridge.selected_media_paths()
                if not paths:
                    raise ResolveBridgeError("Select a still or image in the Media Pool")
                state["before"] = paths[0]
                state["after"] = paths[1] if len(paths) > 1 else None
            elif source == "playhead":
                frames = bridge.grab_before_after(folder, mode="playhead")
                state["before"] = frames["before"]
                state["after"] = None
            else:
                frames = bridge.grab_before_after(folder, mode=source)
                state["before"] = frames["before"]
                state["after"] = frames["after"]
            log(f"Before: {state['before']}")
            if state["after"]:
                log(f"After: {state['after']}")
        except Exception as error:
            log(f"Grab failed: {error}")

    def generate(_event=None):
        try:
            if not state["before"]:
                grab()
            if not state["before"]:
                raise ResolveBridgeError("Grab a source frame first")
            feature = items["Feature"].CurrentText
            workflow = items["Workflow"].CurrentText
            end_path = state["after"] if workflow == "two-frame" or items["Source"].CurrentText in {"in-out", "selected-clips"} else None
            client = CineMotionClient()
            log("Submitting generation...")

            def progress(task):
                log(f"Status: {task.get('status')} ({task.get('progress', '')})")

            result = client.generate(
                start_path=state["before"],
                end_path=end_path,
                feature=feature,
                duration=int(items["Duration"].CurrentText),
                resolution=items["Resolution"].CurrentText,
                mode=items["Mode"].CurrentText,
                model=items["Model"].CurrentText,
                movement=items["Move"].CurrentText,
                transition=items["Transition"].CurrentText,
                season_pair=items["Season"].CurrentText,
                workflow=workflow,
                on_progress=progress,
            )
            video_url = result.get("videoUrl")
            if not video_url:
                raise RuntimeError(result.get("error") or "No video URL returned")
            dest = os.path.join(bridge.output_dir(), f"{feature}-{items['Move'].CurrentText or items['Transition'].CurrentText}.mp4")
            client.download_video(video_url, dest)
            bridge.import_clip(dest, append=bool(items["Append"].Checked))
            log(f"Imported {dest} into the CineMotion bin")
        except Exception as error:
            log(f"Generate failed: {error}")
            log(traceback.format_exc())

    def close(_event=None):
        dispatcher.ExitLoop()

    window.On.CineMotionWin.Close = close
    window.On.Grab.Clicked = grab
    window.On.Generate.Clicked = generate
    window.On.Close.Clicked = close
    window.Show()
    dispatcher.RunLoop()
    window.Hide()
