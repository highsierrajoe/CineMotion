import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.workflow import (
    TAB_CAMERA,
    TAB_EFFECTS,
    camera_motion_enabled,
    custom_prompt_required,
    image_progress_for_stage,
    image_stage_for_status,
    plan_generation,
    preview_html,
    season_enabled,
    uses_moving_twilight,
    video_stage_for_status,
)


STILL = {"kind": "media-pool", "type": "still", "still": True, "name": "hero.jpg"}
VIDEO = {"kind": "timeline-clip", "type": "video", "still": False, "name": "A001"}


class WorkflowStateTests(unittest.TestCase):
    def test_camera_motion_enabled_only_for_still_sunset(self):
        self.assertTrue(camera_motion_enabled(STILL, "Sunset / Twilight Timelapse"))
        self.assertFalse(camera_motion_enabled(VIDEO, "day-to-night"))
        self.assertFalse(camera_motion_enabled(STILL, "virtual-staging"))

    def test_season_dropdown_only_for_season_preset(self):
        self.assertTrue(season_enabled("Season Change"))
        self.assertFalse(season_enabled("Pond Fill"))

    def test_custom_prompt_required_for_custom_preset(self):
        self.assertTrue(custom_prompt_required("Custom"))
        self.assertFalse(custom_prompt_required("day-to-night"))

    def test_moving_twilight_skips_video_clips_that_already_have_motion(self):
        self.assertTrue(uses_moving_twilight(STILL, "day-to-night", "Dolly Forward"))
        self.assertFalse(uses_moving_twilight(VIDEO, "day-to-night", "Dolly Forward"))
        self.assertFalse(uses_moving_twilight(STILL, "day-to-night", "Static (No Motion)"))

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

    def test_image_and_video_stage_mapping(self):
        self.assertEqual(
            image_stage_for_status({"stage": 1, "stageLabel": "Generating daytime camera move"}, moving=True),
            "Base camera move",
        )
        self.assertEqual(
            image_stage_for_status({"status": "awaiting_preview", "stageLabel": "Ready for review"}),
            "Ready for review",
        )
        self.assertEqual(image_progress_for_stage("Ready for review"), 100)
        self.assertEqual(video_stage_for_status({"status": "downloading"}), "Downloading")
        self.assertEqual(
            video_stage_for_status({"stageLabel": "Remuxing & Importing to Resolve"}),
            "Remuxing & Importing to Resolve",
        )


if __name__ == "__main__":
    unittest.main()
