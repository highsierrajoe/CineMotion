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
const { buildCameraPrompt } = require('./prompts/cameraMoves');
const { buildTransitionPrompt, buildEndFramePrompt } = require('./prompts/transitions');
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

const MOVING_MOTIONS = new Set(['dolly-forward', 'orbit-counter']);

const STAGES = {
  1: { stage: 1, stageLabel: 'Generating daytime camera move', progress: 8 },
  2: { stage: 2, stageLabel: 'Extracting start & end frames', progress: 42 },
  3: { stage: 3, stageLabel: 'Converting end frame to twilight', progress: 54 },
  4: { stage: 4, stageLabel: 'Rendering moving twilight timelapse', progress: 70 },
};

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
  if (raw === 'none' || raw === 'static' || raw === 'static-no-motion') return 'none';
  if (raw === 'dolly-forward' || raw === 'dolly forward') return 'dolly-forward';
  if (raw === 'orbit-counter' || raw === 'orbit-left' || raw === 'orbit left') return 'orbit-counter';
  return null;
}

function requestedTimelapseMotion(body = {}) {
  return body.timelapseMotion != null && String(body.timelapseMotion).trim() !== ''
    ? body.timelapseMotion
    : body.baseMovement;
}

function isMovingTwilightRequest({ feature, transition, timelapseMotion, hasEndImage }) {
  return feature === 'transition'
    && String(transition || '') === 'day-to-night'
    && MOVING_MOTIONS.has(timelapseMotion)
    && !hasEndImage;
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

function errorDetails(error) {
  return {
    error: error?.message || 'Moving twilight timelapse failed',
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
    const stage = STAGES[stageNumber];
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

      const stage1 = selectStage1Settings(params.settings || {});
      const cameraPrompt = withNegativeCues(buildCameraPrompt({
        movement: params.timelapseMotion,
        duration: stage1.duration,
      }));
      setStage(jobId, 1, { stage1Model: stage1.model, stage1Resolution: stage1.resolution });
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
        transition: 'day-to-night',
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
      const twilightFrame = await prepareFromBuffer(generated.buffer);
      jobs.update(jobId, {
        endFrameProvider: generated.provider,
        progress: 64,
      });
      assertNotCancelled(jobId);

      const stage4 = selectStage4Settings(params.settings || {});
      const twilightPrompt = (params.prompt && String(params.prompt).trim())
        || buildTransitionPrompt({
          transition: 'day-to-night',
          duration: stage4.duration,
          customPrompt: params.customPrompt,
          hasEndFrame: true,
        });
      setStage(jobId, 4, {
        stage4Model: stage4.model,
        settings: {
          ...(jobs.get(jobId)?.settings || {}),
          ...stage4,
          model: stage4.model,
          endFrameProvider: generated.provider,
        },
      });
      const createdFinal = await kling.createImageToVideo({
        startImage: firstFrame.base64,
        endImage: twilightFrame.base64,
        prompt: twilightPrompt,
        feature: 'transition',
        movement: 'day-to-night',
        aspectRatio: params.settings?.aspectRatio,
        ...stage4,
      });
      jobs.update(jobId, {
        klingTaskId: createdFinal.taskId,
        klingModel: createdFinal.model || stage4.model,
      });
      const finalTask = await waitForKling(jobId, createdFinal.taskId, createdFinal.model || stage4.model, 70, 28);
      if (finalTask.status !== 'completed' || !finalTask.videoUrl) {
        throw new KlingError(finalTask.error || 'Moving twilight timelapse generation failed', { status: 502 });
      }
      assertNotCancelled(jobId);

      jobs.update(jobId, {
        status: 'completed',
        progress: 100,
        stage: 4,
        stageLabel: 'Rendering moving twilight timelapse',
        videoUrl: finalTask.videoUrl,
        error: null,
      });
    } catch (error) {
      const cancelled = error instanceof CancellationError || jobs.get(jobId)?.cancelled;
      const details = cancelled
        ? { error: 'Generation stopped', errorCode: 'cancelled', errorStatus: 499 }
        : errorDetails(error);
      jobs.update(jobId, {
        status: 'failed',
        progress: jobs.get(jobId)?.progress || 0,
        stageLabel: cancelled ? 'Stopped' : (jobs.get(jobId)?.stageLabel || 'Failed'),
        videoUrl: null,
        ...details,
      });
    } finally {
      await removeDir(workDir);
      jobs.update(jobId, { workDir: null, tempCleaned: true });
    }
  }

  function start(params) {
    const job = jobs.create({
      id: params.id || crypto.randomUUID(),
      provider: 'kling',
      pipeline: 'moving-twilight',
      status: 'processing',
      progress: 4,
      stage: 1,
      stageLabel: STAGES[1].stageLabel,
      prompt: params.prompt,
      feature: 'transition',
      movement: 'day-to-night',
      timelapseMotion: params.timelapseMotion,
      settings: params.settings || {},
      videoUrl: null,
      cancelled: false,
    });
    const pending = run(job.id, params);
    job.pending = pending;
    return job;
  }

  return {
    start,
    run,
    selectStage1Settings,
    selectStage4Settings,
  };
}

module.exports = {
  TIMELAPSE_MOTIONS,
  MOVING_MOTIONS,
  STAGES,
  CancellationError,
  FfmpegError,
  normalizeTimelapseMotion,
  requestedTimelapseMotion,
  isMovingTwilightRequest,
  selectStage1Settings,
  selectStage4Settings,
  createMovingTwilightOrchestrator,
};
