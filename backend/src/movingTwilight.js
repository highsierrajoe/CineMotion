'use strict';

const crypto = require('crypto');
const fs = require('fs').promises;
const os = require('os');
const path = require('path');
const {
  getDurationBounds,
  normalizeDuration,
  normalizeMode,
  normalizeResolution,
} = require('./config');
const { prepareImage, prepareImageFromBuffer } = require('./image');
const { buildCameraPrompt, resolveMoveId, CAMERA_MOVES } = require('./prompts/cameraMoves');
const { buildMovingTransitionPrompt, buildEndFramePrompt, normalizeSeasonPair } = require('./prompts/transitions');
const { withNegativeCues } = require('./cameraControl');
const { extractFirstAndLastFrames, FfmpegError } = require('./ffmpeg');
const { KlingError } = require('./providers/kling');
const { GeminiError } = require('./providers/gemini');
const { EndFrameError } = require('./endFrame');

const TIMELAPSE_MOTIONS = [
  { id: 'none', name: 'Static (No Motion)' },
  { id: 'dolly-forward', name: 'Dolly Forward' },
  { id: 'orbit-counter', name: 'Orbit Left' },
];

const CAMERA_MOVE_IDS = new Set(CAMERA_MOVES.map((move) => move.id));
const MOVING_MOTIONS = new Set([...CAMERA_MOVE_IDS, 'orbit-left']);

const STAGES = {
  1: { stage: 1, stageLabel: 'Stage 1/4 · Camera Move Video (Kling)', progress: 8 },
  2: { stage: 2, stageLabel: 'Stage 2/4 · Extracting First & Last Frames', progress: 42 },
  3: { stage: 3, stageLabel: 'Stage 3/4 · AI End Frame (Nano Banana)', progress: 54 },
  4: { stage: 4, stageLabel: 'Stage 4/4 · Final AI Effect Video (Kling)', progress: 70 },
};

const GENERIC_STAGES = {
  1: { stage: 1, stageLabel: 'Stage 1/4 · Camera Move Video (Kling)', progress: 8 },
  2: { stage: 2, stageLabel: 'Stage 2/4 · Extracting First & Last Frames', progress: 42 },
  3: { stage: 3, stageLabel: 'Stage 3/4 · AI End Frame (Nano Banana)', progress: 54 },
  4: { stage: 4, stageLabel: 'Stage 4/4 · Final AI Effect Video (Kling)', progress: 70 },
};

const PREVIEW_STAGE = {
  stage: 3,
  stageLabel: 'Ready for review',
  progress: 64,
};

function truthyFlag(value) {
  if (value === true || value === 1) return true;
  const raw = String(value == null ? '' : value).trim().toLowerCase();
  return raw === 'true' || raw === '1' || raw === 'yes' || raw === 'on';
}

class CancellationError extends Error {
  constructor(message = 'Generation stopped') {
    super(message);
    this.name = 'CancellationError';
    this.status = 499;
    this.code = 'cancelled';
  }
}

function normalizeTimelapseMotion(value) {
  const raw = String(value == null ? '' : value).trim().toLowerCase();
  if (!raw) return 'none';
  if (raw === 'none' || raw === 'static' || raw === 'static-no-motion' || raw === 'static (no motion)') return 'none';
  if (raw === 'dolly-forward' || raw === 'dolly forward') return 'dolly-forward';
  if (raw === 'orbit-counter' || raw === 'orbit-left' || raw === 'orbit left') return 'orbit-counter';
  const resolved = resolveMoveId(raw.replace(/\s+/g, '-'));
  if (CAMERA_MOVE_IDS.has(resolved)) return resolved;
  return null;
}

function isMovingMotion(timelapseMotion) {
  return Boolean(timelapseMotion) && timelapseMotion !== 'none' && MOVING_MOTIONS.has(timelapseMotion);
}

function requestedTimelapseMotion(body = {}) {
  return body.timelapseMotion != null && String(body.timelapseMotion).trim() !== ''
    ? body.timelapseMotion
    : body.baseMovement;
}

function isMovingEffectRequest({ feature, timelapseMotion, hasEndImage }) {
  return feature === 'transition'
    && isMovingMotion(timelapseMotion)
    && !hasEndImage;
}

function isMovingTwilightRequest({ feature, transition, timelapseMotion, hasEndImage }) {
  return isMovingEffectRequest({ feature, timelapseMotion, hasEndImage })
    && String(transition || '') === 'day-to-night';
}

function stagesForTransition(transition) {
  return String(transition || '') === 'day-to-night' ? STAGES : GENERIC_STAGES;
}

function pipelineErrorMessage(transition) {
  return String(transition || '') === 'day-to-night'
    ? 'Moving twilight timelapse failed'
    : 'Camera-move AI effect failed';
}

function isDraftResolution(resolution, mode) {
  const requested = String(resolution || '').toLowerCase();
  if (requested === '480p' || requested === '360p' || requested === '540p') return true;
  return !requested && String(mode || '').toLowerCase() === 'standard';
}

function selectStage1Settings({ resolution, mode, duration } = {}) {
  if (isDraftResolution(resolution, mode)) {
    const model = 'kling-4.5-preview';
    return {
      model,
      mode: normalizeMode(mode),
      duration: normalizeDuration(duration, model),
      resolution: '480p',
    };
  }
  const requested = String(resolution || '').toLowerCase();
  if (!requested || requested === '720p') {
    const flashMax = getDurationBounds('kling-4.0-flash').max;
    const requestedDuration = Number.parseInt(duration, 10);
    const model = Number.isInteger(requestedDuration) && requestedDuration > flashMax
      ? 'kling-4.0'
      : 'kling-4.0-flash';
    return {
      model,
      mode: normalizeMode(mode),
      duration: normalizeDuration(duration, model),
      resolution: '720p',
    };
  }
  const model = 'kling-4.0';
  return {
    model,
    mode: normalizeMode(mode),
    duration: normalizeDuration(duration, model),
    resolution: normalizeResolution(requested === '4k' ? '1080p' : requested, mode, model, false),
  };
}

function selectStage4Settings({ resolution, mode, duration } = {}) {
  if (isDraftResolution(resolution, mode)) {
    const model = 'kling-4.5-preview';
    return {
      model,
      mode: normalizeMode(mode),
      duration: normalizeDuration(duration, model),
      resolution: '480p',
      hasEndFrame: true,
    };
  }
  const model = 'kling-4.0';
  const requested = String(resolution || '1080p').toLowerCase();
  return {
    model,
    mode: normalizeMode(mode),
    duration: normalizeDuration(duration, model),
    resolution: normalizeResolution(requested === '480p' ? '720p' : requested, mode, model, true),
    hasEndFrame: true,
  };
}

function errorDetails(error, fallback = 'Moving twilight timelapse failed') {
  return {
    error: error?.message || fallback,
    errorCode: error?.code || null,
    errorStatus: error?.status || 500,
    errorModel: error?.model || null,
    errorProvider: error?.provider || (error instanceof GeminiError ? 'gemini' : error instanceof KlingError ? 'kling' : null),
    errorRequestId: error?.requestId || null,
  };
}

async function downloadToFile(url, destPath, fetchImpl) {
  if (!url) throw new Error('Kling completed without a video URL');
  const response = await fetchImpl(url);
  if (!response.ok) throw new Error('Failed to download the daytime camera-move clip');
  const buffer = Buffer.from(await response.arrayBuffer());
  await fs.writeFile(destPath, buffer);
  return destPath;
}

async function removeDir(dir) {
  if (!dir) return;
  await fs.rm(dir, { recursive: true, force: true }).catch(() => {});
}

function createMovingTwilightOrchestrator(options = {}) {
  const jobs = options.jobs;
  const kling = options.kling;
  const endFrames = options.endFrames;
  const fetchImpl = options.fetch || globalThis.fetch;
  const extractFrames = options.extractFrames || extractFirstAndLastFrames;
  const prepareFromPath = options.prepareImage || prepareImage;
  const prepareFromBuffer = options.prepareImageFromBuffer || prepareImageFromBuffer;
  const workRoot = options.workRoot || path.join(os.tmpdir(), 'cinemotion-twilight');

  function assertNotCancelled(jobId) {
    const job = jobs.get(jobId);
    if (job?.cancelled) throw new CancellationError();
  }

  function setStage(jobId, stageNumber, extra = {}) {
    const job = jobs.get(jobId);
    const stages = stagesForTransition(job?.transition || extra.transition);
    const stage = stages[stageNumber];
    return jobs.update(jobId, {
      status: 'processing',
      stage: stage.stage,
      stageLabel: stage.stageLabel,
      progress: extra.progress != null ? extra.progress : stage.progress,
      ...extra,
    });
  }

  async function waitForKling(jobId, taskId, model, progressBase, progressSpan) {
    return kling.waitForTask(taskId, model, (task) => {
      assertNotCancelled(jobId);
      const inner = Number(task.progress);
      const mapped = Number.isFinite(inner)
        ? Math.min(progressBase + progressSpan - 1, progressBase + Math.round((Math.min(inner, 99) / 100) * progressSpan))
        : progressBase;
      jobs.update(jobId, {
        progress: mapped,
        klingTaskId: taskId,
        klingModel: model,
      });
    }, () => Boolean(jobs.get(jobId)?.cancelled));
  }

  async function run(jobId, params) {
    const workDir = path.join(workRoot, jobId);
    jobs.update(jobId, { workDir, cancelled: Boolean(jobs.get(jobId)?.cancelled) });
    try {
      await fs.mkdir(workDir, { recursive: true });
      assertNotCancelled(jobId);

      const transition = params.transition || jobs.get(jobId)?.transition || 'day-to-night';
      const seasonPair = normalizeSeasonPair(params.seasonPair || jobs.get(jobId)?.seasonPair);
      const stage1 = selectStage1Settings(params.settings || {});
      const cameraPrompt = withNegativeCues(buildCameraPrompt({
        movement: params.timelapseMotion,
        duration: stage1.duration,
      }));
      setStage(jobId, 1, {
        stage1Model: stage1.model,
        stage1Resolution: stage1.resolution,
        transition,
        seasonPair,
      });
      const createdMove = await kling.createImageToVideo({
        startImage: params.startImage.base64,
        prompt: cameraPrompt,
        feature: 'camera',
        movement: params.timelapseMotion,
        aspectRatio: params.settings?.aspectRatio,
        ...stage1,
      });
      jobs.update(jobId, { klingTaskId: createdMove.taskId, klingModel: createdMove.model || stage1.model });
      const moveTask = await waitForKling(jobId, createdMove.taskId, createdMove.model || stage1.model, 8, 32);
      if (moveTask.status !== 'completed' || !moveTask.videoUrl) {
        throw new KlingError(moveTask.error || 'Daytime camera-move generation failed', { status: 502 });
      }
      assertNotCancelled(jobId);

      setStage(jobId, 2);
      const videoPath = path.join(workDir, 'base.mp4');
      await downloadToFile(moveTask.videoUrl, videoPath, fetchImpl);
      const frames = await extractFrames(videoPath, workDir);
      const firstFrame = await prepareFromPath(frames.firstPath);
      const lastDayFrame = await prepareFromPath(frames.lastPath);
      assertNotCancelled(jobId);

      setStage(jobId, 3);
      const endPrompt = buildEndFramePrompt({
        transition,
        seasonPair,
        customPrompt: params.customPrompt,
      });
      const generated = await endFrames.generate({
        startImage: lastDayFrame,
        prompt: endPrompt,
        aspectRatio: params.settings?.aspectRatio,
        width: lastDayFrame.width,
        height: lastDayFrame.height,
      });
      if (!generated?.buffer) {
        throw new EndFrameError('Twilight end-frame generation returned no image.', {
          status: 502,
          provider: generated?.provider,
        });
      }
      const twilightPath = path.join(workDir, 'twilight.jpg');
      await fs.writeFile(twilightPath, generated.buffer);
      const startPreviewPath = path.join(workDir, 'preview-start.jpg');
      const endPreviewPath = path.join(workDir, 'preview-end.jpg');
      await fs.writeFile(startPreviewPath, firstFrame.buffer);
      await fs.writeFile(endPreviewPath, generated.buffer);
      const twilightFrame = await prepareFromBuffer(generated.buffer);
      jobs.update(jobId, {
        endFrameProvider: generated.provider,
        progress: 64,
        firstFramePath: frames.firstPath,
        lastDayFramePath: frames.lastPath,
        twilightFramePath: twilightPath,
        startPreviewPath,
        endPreviewPath,
        customPrompt: params.customPrompt || '',
        prompt: params.prompt,
        pauseParams: {
          prompt: params.prompt,
          customPrompt: params.customPrompt,
          settings: params.settings || {},
          transition,
          seasonPair,
        },
      });
      assertNotCancelled(jobId);

      if (params.pauseForPreview) {
        jobs.update(jobId, {
          status: 'awaiting_preview',
          previewReady: true,
          pausedForPreview: true,
          stage: PREVIEW_STAGE.stage,
          stageLabel: PREVIEW_STAGE.stageLabel,
          progress: PREVIEW_STAGE.progress,
        });
        return;
      }

      await finishStage4(jobId, {
        firstFrame,
        twilightFrame,
        prompt: params.prompt,
        customPrompt: params.customPrompt,
        settings: params.settings || {},
        endFrameProvider: generated.provider,
        transition,
        seasonPair,
      });
    } catch (error) {
      const cancelled = error instanceof CancellationError || jobs.get(jobId)?.cancelled;
      const details = cancelled
        ? { error: 'Generation stopped', errorCode: 'cancelled', errorStatus: 499 }
        : errorDetails(error, pipelineErrorMessage(params.transition));
      jobs.update(jobId, {
        status: 'failed',
        progress: jobs.get(jobId)?.progress || 0,
        stageLabel: cancelled ? 'Stopped' : (jobs.get(jobId)?.stageLabel || 'Failed'),
        videoUrl: null,
        previewReady: false,
        ...details,
      });
      await removeDir(workDir);
      jobs.update(jobId, { workDir: null, tempCleaned: true });
    } finally {
      const job = jobs.get(jobId);
      if (job?.status !== 'awaiting_preview') {
        await removeDir(workDir);
        jobs.update(jobId, { workDir: null, tempCleaned: true });
      }
    }
  }

  async function finishStage4(jobId, params) {
    const job = jobs.get(jobId);
    const workDir = job?.workDir;
    try {
      assertNotCancelled(jobId);
      const firstFrame = params.firstFrame
        || await prepareFromPath(job.firstFramePath);
      const twilightFrame = params.twilightFrame
        || await prepareFromPath(job.twilightFramePath);
      const settings = params.settings || job.pauseParams?.settings || job.settings || {};
      const stage4 = selectStage4Settings(settings);
      const transition = params.transition || job.transition || job.pauseParams?.transition || 'day-to-night';
      const seasonPair = normalizeSeasonPair(params.seasonPair || job.seasonPair || job.pauseParams?.seasonPair);
      const twilightPrompt = buildMovingTransitionPrompt({
        transition,
        timelapseMotion: params.timelapseMotion || job.timelapseMotion,
        duration: stage4.duration,
        seasonPair,
        customPrompt: params.customPrompt || job.customPrompt,
      });
      setStage(jobId, 4, {
        stage4Model: stage4.model,
        previewReady: false,
        pausedForPreview: false,
        settings: {
          ...(job.settings || {}),
          ...stage4,
          model: stage4.model,
          endFrameProvider: params.endFrameProvider || job.endFrameProvider,
        },
      });
      const createdFinal = await kling.createImageToVideo({
        startImage: firstFrame.base64,
        endImage: twilightFrame.base64,
        prompt: twilightPrompt,
        feature: 'transition',
        movement: transition,
        aspectRatio: settings.aspectRatio,
        ...stage4,
      });
      jobs.update(jobId, {
        klingTaskId: createdFinal.taskId,
        klingModel: createdFinal.model || stage4.model,
      });
      const finalTask = await waitForKling(jobId, createdFinal.taskId, createdFinal.model || stage4.model, 70, 28);
      if (finalTask.status !== 'completed' || !finalTask.videoUrl) {
        throw new KlingError(finalTask.error || `${pipelineErrorMessage(transition)}`, { status: 502 });
      }
      assertNotCancelled(jobId);

      jobs.update(jobId, {
        status: 'completed',
        progress: 100,
        stage: 4,
        stageLabel: stagesForTransition(transition)[4].stageLabel,
        videoUrl: finalTask.videoUrl,
        error: null,
        previewReady: false,
      });
    } catch (error) {
      const cancelled = error instanceof CancellationError || jobs.get(jobId)?.cancelled;
      const details = cancelled
        ? { error: 'Generation stopped', errorCode: 'cancelled', errorStatus: 499 }
        : errorDetails(error, pipelineErrorMessage(job?.transition));
      jobs.update(jobId, {
        status: 'failed',
        progress: jobs.get(jobId)?.progress || 0,
        stageLabel: cancelled ? 'Stopped' : (jobs.get(jobId)?.stageLabel || 'Failed'),
        videoUrl: null,
        previewReady: false,
        ...details,
      });
    } finally {
      await removeDir(workDir);
      jobs.update(jobId, { workDir: null, tempCleaned: true });
    }
  }

  async function regenerateEndFrame(jobId, customPrompt) {
    const job = jobs.get(jobId);
    if (!job || job.pipeline !== 'moving-twilight') {
      const error = new Error('Moving twilight job not found');
      error.status = 404;
      throw error;
    }
    if (job.status !== 'awaiting_preview') {
      const error = new Error('This job is not waiting for end-frame review');
      error.status = 409;
      throw error;
    }
    assertNotCancelled(jobId);
    const lastDayFrame = await prepareFromPath(job.lastDayFramePath);
    const nextCustom = customPrompt != null ? customPrompt : job.customPrompt;
    const endPrompt = buildEndFramePrompt({
      transition: job.transition || 'day-to-night',
      seasonPair: job.seasonPair,
      customPrompt: nextCustom,
    });
    setStage(jobId, 3);
    let generated;
    try {
      generated = await endFrames.generate({
        startImage: lastDayFrame,
        prompt: endPrompt,
        aspectRatio: job.pauseParams?.settings?.aspectRatio || job.settings?.aspectRatio,
        width: lastDayFrame.width,
        height: lastDayFrame.height,
      });
      if (!generated?.buffer) {
        throw new EndFrameError('Twilight end-frame generation returned no image.', {
          status: 502,
          provider: generated?.provider,
        });
      }
    } catch (error) {
      // Go back to the review, so the image already made can still be approved.
      if (jobs.get(jobId)?.status === 'processing') {
        jobs.update(jobId, {
          status: 'awaiting_preview',
          previewReady: true,
          stage: PREVIEW_STAGE.stage,
          stageLabel: PREVIEW_STAGE.stageLabel,
          progress: PREVIEW_STAGE.progress,
        });
      }
      throw error;
    }
    await fs.writeFile(job.twilightFramePath, generated.buffer);
    await fs.writeFile(job.endPreviewPath, generated.buffer);
    jobs.update(jobId, {
      status: 'awaiting_preview',
      previewReady: true,
      pausedForPreview: true,
      endFrameProvider: generated.provider,
      customPrompt: nextCustom || '',
      stage: PREVIEW_STAGE.stage,
      stageLabel: PREVIEW_STAGE.stageLabel,
      progress: PREVIEW_STAGE.progress,
    });
    return jobs.get(jobId);
  }

  function continueJob(jobId) {
    const job = jobs.get(jobId);
    if (!job || job.pipeline !== 'moving-twilight') {
      const error = new Error('Moving twilight job not found');
      error.status = 404;
      throw error;
    }
    if (job.status !== 'awaiting_preview') {
      const error = new Error('This job is not waiting for end-frame review');
      error.status = 409;
      throw error;
    }
    jobs.update(jobId, {
      status: 'processing',
      previewReady: false,
      pausedForPreview: false,
    });
    const pending = finishStage4(jobId, {
      prompt: job.prompt,
      customPrompt: job.customPrompt,
      settings: job.pauseParams?.settings || job.settings || {},
      endFrameProvider: job.endFrameProvider,
      transition: job.transition,
      seasonPair: job.seasonPair,
    });
    job.pending = pending;
    return jobs.get(jobId);
  }

  function previewPath(jobId, which) {
    const job = jobs.get(jobId);
    if (!job) return null;
    if (which === 'start') return job.startPreviewPath || null;
    if (which === 'end') return job.endPreviewPath || null;
    return null;
  }

  function start(params) {
    const transition = params.transition || 'day-to-night';
    const seasonPair = normalizeSeasonPair(params.seasonPair);
    const stages = stagesForTransition(transition);
    const job = jobs.create({
      id: params.id || crypto.randomUUID(),
      provider: 'kling',
      pipeline: 'moving-twilight',
      status: 'processing',
      progress: 4,
      stage: 1,
      stageLabel: stages[1].stageLabel,
      prompt: params.prompt,
      feature: 'transition',
      movement: transition,
      transition,
      seasonPair,
      timelapseMotion: params.timelapseMotion,
      settings: params.settings || {},
      videoUrl: null,
      cancelled: false,
      pauseForPreview: Boolean(params.pauseForPreview),
      previewReady: false,
    });
    const pending = run(job.id, params);
    job.pending = pending;
    return job;
  }

  return {
    start,
    run,
    continueJob,
    regenerateEndFrame,
    previewPath,
    selectStage1Settings,
    selectStage4Settings,
  };
}

module.exports = {
  TIMELAPSE_MOTIONS,
  MOVING_MOTIONS,
  CAMERA_MOVE_IDS,
  STAGES,
  GENERIC_STAGES,
  PREVIEW_STAGE,
  truthyFlag,
  CancellationError,
  FfmpegError,
  normalizeTimelapseMotion,
  requestedTimelapseMotion,
  isMovingMotion,
  isMovingEffectRequest,
  isMovingTwilightRequest,
  stagesForTransition,
  selectStage1Settings,
  selectStage4Settings,
  createMovingTwilightOrchestrator,
};
