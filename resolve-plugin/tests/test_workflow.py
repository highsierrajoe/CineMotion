import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.prompts import EFFECT_PRESET_LABELS, normalize_effect_preset, season_pair_for_preset
from cinemotion.workflow import (
    TAB_CAMERA,
    TAB_EFFECTS,
    WORKFLOW_IMAGE_MOVE_EFFECT,
    WORKFLOW_STATIC_EFFECT,
    WORKFLOW_VIDEO_EFFECT,
    camera_motion_enabled,
    custom_prompt_required,
    image_progress_for_stage,
    image_progress_heading,
    image_stage_for_status,
    MOVING_EFFECT_STAGE_LABELS,
    NANO_BANANA_PROGRESS_LABEL,
    plan_generation,
    preview_html,
    season_enabled,
    uses_moving_twilight,
    video_stage_for_status,
)


STILL = {"kind": "media-pool", "type": "still", "still": True, "name": "hero.jpg"}
VIDEO = {"kind": "timeline-clip", "type": "video", "still": False, "name": "A001"}


class WorkflowStateTests(unittest.TestCase):
    def test_camera_motion_enabled_for_image_camera_effect_workflow(self):
        self.assertTrue(camera_motion_enabled(workflow=WORKFLOW_IMAGE_MOVE_EFFECT))
        self.assertFalse(camera_motion_enabled(workflow=WORKFLOW_VIDEO_EFFECT))
        self.assertFalse(camera_motion_enabled(workflow=WORKFLOW_STATIC_EFFECT))
        self.assertTrue(camera_motion_enabled(STILL, "virtual-staging"))

    def test_season_pair_dropdown_is_removed(self):
        self.assertFalse(season_enabled("Season Change (Summer → Autumn)"))
        self.assertFalse(season_enabled("Pond Fill"))
        self.assertIn("Season Change (Summer → Autumn)", EFFECT_PRESET_LABELS)
        self.assertIn("Season Change (Autumn → Winter)", EFFECT_PRESET_LABELS)
        self.assertIn("Season Change (Winter → Spring)", EFFECT_PRESET_LABELS)
        self.assertIn("Season Change (Spring → Summer)", EFFECT_PRESET_LABELS)
        self.assertEqual(normalize_effect_preset("Season Change (Winter → Spring)"), "seasons")
        self.assertEqual(season_pair_for_preset("Season Change (Winter → Spring)"), "winter-to-spring")

    def test_custom_prompt_required_for_custom_preset(self):
        self.assertTrue(custom_prompt_required("Custom"))
        self.assertFalse(custom_prompt_required("day-to-night"))

    def test_moving_effect_runs_for_stills_with_any_camera_move(self):
        self.assertTrue(uses_moving_twilight(STILL, "day-to-night", "dolly-forward"))
        self.assertTrue(uses_moving_twilight(STILL, "virtual-staging", "crane-up"))
        self.assertFalse(uses_moving_twilight(VIDEO, "day-to-night", "dolly-forward"))
        self.assertFalse(uses_moving_twilight(STILL, "day-to-night", "none"))

    def test_preview_html_uses_file_uri_and_fixed_width(self):
        html = preview_html("/tmp/end.jpg", width=270)
        self.assertIn('src="file:///tmp/end.jpg"', html)
        self.assertIn('width="270"', html)

    def test_plan_camera_tab_ignores_effect_controls(self):
        plan = plan_generation(TAB_CAMERA, STILL, "day-to-night", "Dolly Forward")
        self.assertEqual(plan["feature"], "camera")
        self.assertFalse(plan["needs_end_frame"])
        self.assertFalse(plan["preview"])

    def test_plan_effects_preview_and_custom_prompt(self):
        plan = plan_generation(
            TAB_EFFECTS,
            STILL,
            "Custom",
            "none",
            custom_prompt="Make it snowy dusk.",
            preview=True,
        )
        self.assertEqual(plan["transition"], "custom")
        self.assertTrue(plan["preview"])
        self.assertEqual(plan["custom_prompt"], "Make it snowy dusk.")
        with self.assertRaises(ValueError):
            plan_generation(TAB_EFFECTS, STILL, "custom", "none", custom_prompt="")

    def test_plan_three_effect_workflows(self):
        moving = plan_generation(
            TAB_EFFECTS, STILL, "Virtual Staging", "crane-up",
            workflow_mode=WORKFLOW_IMAGE_MOVE_EFFECT,
        )
        self.assertTrue(moving["moving_effect"])
        self.assertEqual(moving["timelapse_motion"], "crane-up")
        video = plan_generation(
            TAB_EFFECTS, VIDEO, "Pond Fill", "dolly-forward",
            workflow_mode=WORKFLOW_VIDEO_EFFECT,
        )
        self.assertFalse(video["moving_effect"])
        self.assertTrue(video["use_clip_motion"])
        static = plan_generation(
            TAB_EFFECTS, STILL, "Season Change (Summer → Autumn)", "dolly-forward",
            workflow_mode=WORKFLOW_STATIC_EFFECT,
        )
        self.assertFalse(static["moving_effect"])
        self.assertEqual(static["transition"], "seasons")
        self.assertEqual(static["season_pair"], "summer-to-autumn")

    def test_image_and_video_stage_mapping(self):
        self.assertEqual(
            image_stage_for_status({"stage": 1, "stageLabel": "Generating daytime camera move"}, moving=True),
            MOVING_EFFECT_STAGE_LABELS[1],
        )
        self.assertEqual(
            image_stage_for_status({"stage": 2, "stageLabel": "Extracting start & end frames"}, moving=True),
            MOVING_EFFECT_STAGE_LABELS[2],
        )
        self.assertEqual(
            image_stage_for_status({"stage": 3, "stageLabel": "Converting end frame to twilight"}, moving=True),
            MOVING_EFFECT_STAGE_LABELS[3],
        )
        self.assertEqual(
            image_stage_for_status({"stage": 4, "stageLabel": "Rendering moving twilight timelapse"}, moving=True),
            MOVING_EFFECT_STAGE_LABELS[4],
        )
        self.assertEqual(image_progress_heading(MOVING_EFFECT_STAGE_LABELS[1], moving=True), MOVING_EFFECT_STAGE_LABELS[1])
        self.assertEqual(image_progress_heading(MOVING_EFFECT_STAGE_LABELS[2], moving=True), MOVING_EFFECT_STAGE_LABELS[2])
        self.assertEqual(image_progress_heading(MOVING_EFFECT_STAGE_LABELS[3], moving=True), MOVING_EFFECT_STAGE_LABELS[3])
        self.assertIn("Nano Banana", image_progress_heading(MOVING_EFFECT_STAGE_LABELS[3], moving=True))
        self.assertNotIn("Nano Banana", image_progress_heading(MOVING_EFFECT_STAGE_LABELS[1], moving=True))
        self.assertEqual(image_progress_heading("Generating AI end frame", moving=False), NANO_BANANA_PROGRESS_LABEL)
        self.assertEqual(
            image_stage_for_status({"status": "awaiting_preview", "stageLabel": "Ready for review"}),
            "Ready for review",
        )
        self.assertEqual(image_progress_for_stage("Ready for review"), 100)
        self.assertEqual(image_progress_for_stage(MOVING_EFFECT_STAGE_LABELS[1]), 20)
        self.assertEqual(video_stage_for_status({"status": "downloading"}), "Downloading")
        self.assertEqual(
            video_stage_for_status({"stageLabel": "Remuxing & Importing to Resolve"}),
            "Remuxing & Importing to Resolve",
        )


if __name__ == "__main__":
    unittest.main()
