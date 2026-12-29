import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.workflow import (
    MOVING_EFFECT_STAGE_LABELS,
    apply_progress_task,
    consume_end_frame_provider_log,
    image_progress_heading,
    image_stage_for_status,
    new_run_progress_tracker,
    stabilize_moving_effect_stage,
)


STAGE1 = MOVING_EFFECT_STAGE_LABELS[1]
STAGE2 = MOVING_EFFECT_STAGE_LABELS[2]
STAGE3 = MOVING_EFFECT_STAGE_LABELS[3]
STAGE4 = MOVING_EFFECT_STAGE_LABELS[4]


def _run_moving_polls(tasks):
    tracker = new_run_progress_tracker()
    previous = None
    logs = []
    stages = []
    for task in tasks:
        applied = apply_progress_task(
            task,
            tracker,
            moving=True,
            previous_stage=previous,
            include_stage_log=True,
        )
        tracker = applied["tracker"]
        previous = applied["stage"]
        stages.append(previous)
        logs.extend(applied["logs"])
    return stages, logs, tracker


class EndFrameProviderLogTests(unittest.TestCase):
    def test_repeated_gemini_polls_log_end_frame_once(self):
        tasks = [
            {"status": "processing", "stage": 3, "stageLabel": STAGE3, "endFrameProvider": "gemini", "jobId": "job-1"},
            {"status": "processing", "stage": 3, "stageLabel": STAGE3, "endFrameProvider": "gemini", "jobId": "job-1"},
            {"status": "processing", "stage": 4, "stageLabel": STAGE4, "endFrameProvider": "gemini", "jobId": "job-1"},
            {"status": "processing", "stage": 4, "stageLabel": STAGE4, "endFrameProvider": "gemini", "jobId": "job-1"},
            {
                "status": "completed",
                "stage": 4,
                "stageLabel": STAGE4,
                "endFrameProvider": "gemini",
                "videoUrl": "https://cdn/video.mp4",
                "jobId": "job-1",
            },
        ]
        _stages, logs, _tracker = _run_moving_polls(tasks)
        gemini_logs = [line for line in logs if line == "End frame generated with gemini"]
        self.assertEqual(gemini_logs, ["End frame generated with gemini"])

    def test_provider_change_can_log_again_for_the_same_job(self):
        tracker = new_run_progress_tracker()
        first = consume_end_frame_provider_log("gemini", tracker)
        repeat = consume_end_frame_provider_log("gemini", tracker)
        changed = consume_end_frame_provider_log("kling", tracker)
        self.assertEqual(first, "End frame generated with gemini")
        self.assertIsNone(repeat)
        self.assertEqual(changed, "End frame generated with kling")

    def test_batch_job_change_logs_end_frame_once_per_job(self):
        tracker = new_run_progress_tracker()
        logs = []
        for task in (
            {"jobId": "job-a", "endFrameProvider": "gemini", "status": "processing", "stage": 3},
            {"jobId": "job-a", "endFrameProvider": "gemini", "status": "processing", "stage": 4},
            {"jobId": "job-b", "endFrameProvider": "gemini", "status": "processing", "stage": 3},
            {"jobId": "job-b", "endFrameProvider": "gemini", "status": "processing", "stage": 4},
        ):
            applied = apply_progress_task(task, tracker, moving=False, include_stage_log=False)
            tracker = applied["tracker"]
            logs.extend(applied["logs"])
        self.assertEqual(logs, ["End frame generated with gemini", "End frame generated with gemini"])


class MovingStageProgressTests(unittest.TestCase):
    def test_completed_and_downloading_never_regress_to_stage_one(self):
        tasks = [
            {"status": "processing", "stage": 1, "stageLabel": STAGE1, "jobId": "job-1", "progress": 8},
            {"status": "processing", "stage": 2, "stageLabel": STAGE2, "jobId": "job-1", "progress": 42},
            {
                "status": "processing",
                "stage": 3,
                "stageLabel": STAGE3,
                "endFrameProvider": "gemini",
                "jobId": "job-1",
                "progress": 54,
            },
            {"status": "processing", "stage": 4, "stageLabel": STAGE4, "jobId": "job-1", "progress": 70},
            {
                "status": "completed",
                "stage": 4,
                "stageLabel": STAGE4,
                "videoUrl": "https://cdn/video.mp4",
                "endFrameProvider": "gemini",
                "jobId": "job-1",
                "progress": 100,
            },
            {"status": "downloading", "progress": 96, "stageLabel": "Downloading"},
            {"status": "downloading", "progress": 96},
            {"status": "completed", "progress": 100},
        ]
        stages, logs, _tracker = _run_moving_polls(tasks)
        self.assertEqual(stages[0], STAGE1)
        self.assertEqual(stages[3], STAGE4)
        self.assertEqual(stages[4], STAGE4)
        for stage in stages[3:7]:
            self.assertNotEqual(stage, STAGE1)
            self.assertNotIn("Stage 1/4", str(stage))
        self.assertEqual(stages[5], STAGE4)
        self.assertEqual(stages[6], STAGE4)
        self.assertEqual(stages[7], "Done")
        stage_logs = [line for line in logs if str(line).startswith("Stage ")]
        self.assertEqual(stage_logs, [STAGE1, STAGE2, STAGE3, STAGE4])
        self.assertEqual(logs.count(STAGE1), 1)
        self.assertNotIn(STAGE1, logs[logs.index(STAGE4) + 1 :])

    def test_completed_without_stage_stays_on_stage_four(self):
        previous = STAGE4
        completed = image_stage_for_status(
            {"status": "completed", "videoUrl": "https://cdn/video.mp4", "endFrameProvider": "gemini"},
            moving=True,
            previous_stage=previous,
        )
        downloading = image_stage_for_status(
            {"status": "downloading", "stageLabel": "Downloading"},
            moving=True,
            previous_stage=completed,
        )
        missing = image_stage_for_status(
            {"status": "completed", "videoUrl": "https://cdn/video.mp4"},
            moving=True,
            previous_stage=STAGE4,
        )
        self.assertEqual(completed, STAGE4)
        self.assertEqual(downloading, STAGE4)
        self.assertEqual(missing, STAGE4)
        self.assertEqual(
            stabilize_moving_effect_stage(
                STAGE1,
                previous_stage=STAGE4,
                highest_stage=4,
                task={"status": "downloading"},
                moving=True,
            ),
            STAGE4,
        )
        self.assertEqual(image_progress_heading("Downloading", moving=True), STAGE4)

    def test_unknown_stage_does_not_fall_back_to_stage_one_after_progress(self):
        held = image_stage_for_status(
            {"status": "processing", "progress": 80},
            moving=True,
            previous_stage=STAGE4,
        )
        self.assertEqual(held, STAGE4)
        self.assertEqual(
            image_stage_for_status({"status": "processing"}, moving=True),
            STAGE1,
        )


if __name__ == "__main__":
    unittest.main()
