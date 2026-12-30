'use strict';

const { describe, it, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs').promises;
const os = require('os');
const path = require('path');
const http = require('node:http');
const sharp = require('sharp');
const { createJobStore } = require('../src/jobs');
const { extractFirstAndLastFrames, FfmpegError } = require('../src/ffmpeg');
const { KlingError } = require('../src/providers/kling');
const { GeminiError } = require('../src/providers/gemini');
const {
  createMovingTwilightOrchestrator,
  normalizeTimelapseMotion,
  isMovingTwilightRequest,
  isMovingEffectRequest,
  selectStage1Settings,
  selectStage4Settings,
  STAGES,
  GENERIC_STAGES,
} = require('../src/movingTwilight');
const { normalizeSeasonPair } = require('../src/prompts/transitions');
const { buildEndFramePrompt } = require('../src/prompts/transitions');

async function writeJpeg(filePath, color) {
  const buffer = await sharp({
    create: { width: 320, height: 240, channels: 3, background: color },
  }).jpeg().toBuffer();
  await fs.writeFile(filePath, buffer);
  return buffer;
}

function prepared(buffer) {
  return {
    buffer,
    base64: buffer.toString('base64'),
    mediaType: 'image/jpeg',
    width: 320,
    height: 240,
  };
}

describe('moving twilight helpers', () => {
  it('normalizes accepted camera-motion values and aliases', () => {
    assert.equal(normalizeTimelapseMotion(undefined), 'none');
    assert.equal(normalizeTimelapseMotion(''), 'none');
    assert.equal(normalizeTimelapseMotion('none'), 'none');
    assert.equal(normalizeTimelapseMotion('dolly-forward'), 'dolly-forward');
    assert.equal(normalizeTimelapseMotion('orbit-counter'), 'orbit-counter');
    assert.equal(normalizeTimelapseMotion('orbit-left'), 'orbit-counter');
    assert.equal(normalizeTimelapseMotion('crane-up'), 'crane-up');
    assert.equal(normalizeTimelapseMotion('ascending-dolly-push-in'), 'ascending-dolly-push-in');
    assert.equal(normalizeTimelapseMotion('spin-around'), null);
  });

  it('runs the pipeline only for day-to-night without an uploaded end frame', () => {
    assert.equal(isMovingTwilightRequest({
      feature: 'transition',
      transition: 'day-to-night',
      timelapseMotion: 'dolly-forward',
      hasEndImage: false,
    }), true);
    assert.equal(isMovingTwilightRequest({
      feature: 'transition',
      transition: 'day-to-night',
      timelapseMotion: 'none',
      hasEndImage: false,
    }), false);
    assert.equal(isMovingTwilightRequest({
      feature: 'transition',
      transition: 'day-to-night',
      timelapseMotion: 'orbit-counter',
      hasEndImage: true,
    }), false);
    assert.equal(isMovingTwilightRequest({
      feature: 'transition',
      transition: 'virtual-staging',
      timelapseMotion: 'dolly-forward',
      hasEndImage: false,
    }), false);
  });

  it('runs the four-stage camera-move pipeline for every AI effect preset', () => {
    for (const transition of ['day-to-night', 'interior-shadow', 'virtual-staging', 'seasons', 'weather-sky', 'pond-fill', 'custom']) {
      assert.equal(isMovingEffectRequest({
        feature: 'transition',
        transition,
        timelapseMotion: 'crane-up',
        hasEndImage: false,
      }), true, transition);
    }
    assert.equal(isMovingEffectRequest({
      feature: 'transition',
      timelapseMotion: 'none',
      hasEndImage: false,
    }), false);
    assert.equal(normalizeSeasonPair('summer-to-autumn'), 'summer-autumn');
    assert.equal(normalizeSeasonPair('autumn-to-winter'), 'autumn-winter');
  });

  it('selects flash or preview for the daytime move and a first-last model for stage 4', () => {
    assert.equal(selectStage1Settings({ resolution: '720p', duration: 5 }).model, 'kling-4.0-flash');
    assert.equal(selectStage1Settings({ resolution: '480p', duration: 5 }).model, 'kling-4.5-preview');
    assert.equal(selectStage1Settings({ resolution: '1080p', duration: 5 }).model, 'kling-4.0');
    assert.equal(selectStage4Settings({ resolution: '720p', duration: 5 }).model, 'kling-4.0');
    assert.equal(selectStage4Settings({ resolution: '1080p', duration: 5 }).model, 'kling-4.0');
    assert.equal(selectStage4Settings({ resolution: '480p', duration: 5 }).model, 'kling-4.5-preview');
    assert.notEqual(selectStage4Settings({ resolution: '720p', duration: 5 }).model, 'kling-4.0-flash');
  });

  it('appends a custom end-frame prompt onto day-to-night', () => {
    const prompt = buildEndFramePrompt({
      transition: 'day-to-night',
      customPrompt: 'Keep the porch lights slightly warmer.',
    });
    assert.match(prompt, /twilight/i);
    assert.match(prompt, /porch lights slightly warmer/i);
    assert.equal(
      buildEndFramePrompt({ transition: 'custom', customPrompt: 'Make it snowy dusk.' }),
      'Make it snowy dusk.',
    );
  });
});

describe('ffmpeg frame extraction', () => {
  it('extracts the first and last frames from a short clip', async () => {
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cinemotion-ffmpeg-'));
    const videoPath = path.join(dir, 'clip.mp4');
    const { spawn } = require('child_process');
    await new Promise((resolve, reject) => {
      const child = spawn('ffmpeg', [
        '-y', '-f', 'lavfi', '-i', 'color=c=red:s=320x240:d=0.3:r=10',
        '-f', 'lavfi', '-i', 'color=c=blue:s=320x240:d=0.3:r=10',
        '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0',
        '-pix_fmt', 'yuv420p',
        videoPath,
      ], { stdio: 'ignore' });
      child.on('error', reject);
      child.on('close', (code) => (code === 0 ? resolve() : reject(new Error(`ffmpeg concat failed (${code})`))));
    });
    const frames = await extractFirstAndLastFrames(videoPath, dir);
    const first = await sharp(frames.firstPath).stats();
    const last = await sharp(frames.lastPath).stats();
    assert.ok(first.channels[0].mean > first.channels[2].mean, 'first frame should be red');
    assert.ok(last.channels[2].mean > last.channels[0].mean, 'last frame should be blue');
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('reports a clear error when ffmpeg is missing', async () => {
    await assert.rejects(
      () => extractFirstAndLastFrames('/tmp/missing.mp4', os.tmpdir(), { ffmpegPath: 'cinemotion-missing-ffmpeg' }),
      (error) => error instanceof FfmpegError
        && error.code === 'FFMPEG_MISSING'
        && /ffmpeg is required/i.test(error.message),
    );
  });
});

describe('moving twilight orchestrator', () => {
  async function runPipeline(overrides = {}) {
    const jobs = createJobStore();
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cinemotion-orch-'));
    const startBuffer = await writeJpeg(path.join(dir, 'start.jpg'), { r: 180, g: 180, b: 40 });
    const firstBuffer = await writeJpeg(path.join(dir, 'extracted-first.jpg'), { r: 200, g: 40, b: 40 });
    const lastBuffer = await writeJpeg(path.join(dir, 'extracted-last.jpg'), { r: 40, g: 40, b: 200 });
    const twilightBuffer = await writeJpeg(path.join(dir, 'twilight.jpg'), { r: 20, g: 20, b: 80 });
    const calls = [];
    const kling = {
      async createImageToVideo(params) {
        calls.push({ type: 'create', params });
        const taskId = params.endImage ? 'final-task' : 'move-task';
        return { taskId, model: params.model, status: 'submitted' };
      },
      async waitForTask(taskId, model, onProgress) {
        calls.push({ type: 'wait', taskId, model });
        if (onProgress) onProgress({ status: 'processing', progress: 40 });
        if (overrides.failMove && taskId === 'move-task') {
          return { status: 'failed', error: 'Kling quota exceeded', videoUrl: null };
        }
        return {
          status: 'completed',
          videoUrl: taskId === 'move-task' ? 'https://cdn.test/base.mp4' : 'https://cdn.test/final.mp4',
        };
      },
    };
    const endFrames = {
      async generate(params) {
        calls.push({ type: 'endFrame', params });
        if (overrides.failEndFrame) {
          throw new GeminiError('Gemini quota or rate limit exceeded.', { status: 429, provider: 'gemini' });
        }
        return { provider: 'gemini', buffer: twilightBuffer, model: 'gemini-nano-banana-2.1' };
      },
    };
    const orchestrator = createMovingTwilightOrchestrator({
      jobs,
      kling,
      endFrames,
      workRoot: dir,
      fetch: async () => ({
        ok: true,
        async arrayBuffer() { return startBuffer; },
      }),
      extractFrames: overrides.extractFrames || (async (_video, destDir) => {
        calls.push({ type: 'extract' });
        if (overrides.failExtract) {
          throw new FfmpegError('ffmpeg is required to extract start and end frames from the daytime camera-move clip. Install ffmpeg and ensure it is on PATH.', {
            code: 'FFMPEG_MISSING',
          });
        }
        const firstPath = path.join(destDir, 'first.jpg');
        const lastPath = path.join(destDir, 'last.jpg');
        await fs.mkdir(destDir, { recursive: true });
        await fs.writeFile(firstPath, firstBuffer);
        await fs.writeFile(lastPath, lastBuffer);
        return { firstPath, lastPath };
      }),
      prepareImage: async (filePath) => prepared(await fs.readFile(filePath)),
      prepareImageFromBuffer: async (buffer) => prepared(buffer),
    });

    const job = orchestrator.start({
      startImage: prepared(startBuffer),
      prompt: overrides.prompt || 'day to twilight with camera motion',
      customPrompt: overrides.customPrompt,
      timelapseMotion: overrides.timelapseMotion || 'dolly-forward',
      transition: overrides.transition || 'day-to-night',
      seasonPair: overrides.seasonPair,
      pauseForPreview: Boolean(overrides.pauseForPreview),
      settings: {
        duration: overrides.duration || 5,
        resolution: overrides.resolution || '720p',
        mode: 'pro',
        aspectRatio: '16:9',
        model: 'kling-4.0-flash',
      },
    });
    await job.pending;
    return { jobs, job: jobs.get(job.id), calls, dir, orchestrator };
  }

  it('runs all four stages and selects kling-4.0 for the final interpolation', async () => {
    const { job, calls, dir } = await runPipeline({ resolution: '720p' });
    assert.equal(job.status, 'completed');
    assert.equal(job.progress, 100);
    assert.equal(job.videoUrl, 'https://cdn.test/final.mp4');
    assert.equal(job.stageLabel, STAGES[4].stageLabel);
    assert.equal(job.endFrameProvider, 'gemini');
    assert.equal(job.tempCleaned, true);

    const creates = calls.filter((item) => item.type === 'create');
    assert.equal(creates.length, 2);
    assert.equal(creates[0].params.model, 'kling-4.0-flash');
    assert.equal(creates[0].params.movement, 'dolly-forward');
    assert.equal(creates[0].params.endImage, undefined);
    assert.equal(creates[1].params.model, 'kling-4.0');
    assert.ok(creates[1].params.endImage);
    assert.ok(creates[1].params.startImage);
    assert.equal(calls.some((item) => item.type === 'extract'), true);
    const endFrame = calls.find((item) => item.type === 'endFrame');
    assert.match(endFrame.params.prompt, /twilight/i);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('builds a moving Stage 4 prompt even when the client sends a static prompt', async () => {
    const { job, calls, dir } = await runPipeline({
      prompt: 'Keep camera position, framing, architecture, and object placement locked. No camera drift.',
      timelapseMotion: 'dolly-forward',
      customPrompt: 'Keep the oak tree unchanged.',
    });
    assert.equal(job.status, 'completed');
    const creates = calls.filter((item) => item.type === 'create');
    const stage4Prompt = creates[1].params.prompt;
    assert.match(stage4Prompt, /dolly push-in/i);
    assert.match(stage4Prompt, /smoothly glide the camera continuously/i);
    assert.match(stage4Prompt, /oak tree unchanged/i);
    assert.doesNotMatch(stage4Prompt, /Keep camera position, framing/);
    assert.doesNotMatch(stage4Prompt, /locked/i);
    assert.doesNotMatch(stage4Prompt, /no camera drift/i);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('sends the extracted last day frame to Nano Banana and interpolates first frame to the AI end frame', async () => {
    const { job, calls, dir } = await runPipeline({
      prompt: 'Keep camera position, framing locked.',
      timelapseMotion: 'orbit-counter',
    });
    assert.equal(job.status, 'completed');

    const sequence = calls.map((item) => {
      if (item.type === 'create') return item.params.endImage ? 'create-final' : 'create-move';
      return item.type;
    });
    assert.deepEqual(sequence, ['create-move', 'wait', 'extract', 'endFrame', 'create-final', 'wait']);

    const startB64 = (await fs.readFile(path.join(dir, 'start.jpg'))).toString('base64');
    const firstB64 = (await fs.readFile(path.join(dir, 'extracted-first.jpg'))).toString('base64');
    const lastB64 = (await fs.readFile(path.join(dir, 'extracted-last.jpg'))).toString('base64');
    const twilightB64 = (await fs.readFile(path.join(dir, 'twilight.jpg'))).toString('base64');

    const creates = calls.filter((item) => item.type === 'create');
    assert.equal(creates[0].params.startImage, startB64);
    assert.equal(creates[0].params.endImage, undefined);

    const endFrame = calls.find((item) => item.type === 'endFrame');
    assert.equal(endFrame.params.startImage.base64, lastB64);
    assert.notEqual(endFrame.params.startImage.base64, startB64);

    assert.equal(creates[1].params.startImage, firstB64);
    assert.equal(creates[1].params.endImage, twilightB64);
    assert.match(creates[1].params.prompt, /orbit|counter-clockwise/i);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('forwards a custom duration to both Kling stages', async () => {
    const { job, calls, dir } = await runPipeline({ resolution: '720p', duration: 7 });
    const creates = calls.filter((item) => item.type === 'create');
    assert.equal(job.status, 'completed');
    assert.equal(creates[0].params.duration, 7);
    assert.equal(creates[1].params.duration, 7);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('uses kling-4.5-preview for both stages in 480p draft mode', async () => {
    const { job, calls, dir } = await runPipeline({ resolution: '480p', timelapseMotion: 'orbit-counter' });
    const creates = calls.filter((item) => item.type === 'create');
    assert.equal(job.status, 'completed');
    assert.equal(creates[0].params.model, 'kling-4.5-preview');
    assert.equal(creates[0].params.movement, 'orbit-counter');
    assert.equal(creates[1].params.model, 'kling-4.5-preview');
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('propagates Kling quota errors from the daytime camera move', async () => {
    const { job, dir } = await runPipeline({ failMove: true });
    assert.equal(job.status, 'failed');
    assert.match(job.error, /quota exceeded/i);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('propagates Gemini quota errors from twilight conversion', async () => {
    const { job, dir } = await runPipeline({ failEndFrame: true });
    assert.equal(job.status, 'failed');
    assert.match(job.error, /Gemini quota/i);
    assert.equal(job.errorProvider, 'gemini');
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('fails clearly when ffmpeg extraction is unavailable', async () => {
    const { job, dir } = await runPipeline({ failExtract: true });
    assert.equal(job.status, 'failed');
    assert.match(job.error, /ffmpeg is required/i);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('honors customPrompt when converting the moved last frame', async () => {
    const { calls, dir } = await runPipeline({ customPrompt: 'Add a faint moon above the ridge.' });
    const endFrame = calls.find((item) => item.type === 'endFrame');
    assert.match(endFrame.params.prompt, /faint moon above the ridge/i);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('pauses after the twilight end frame when pauseForPreview is set', async () => {
    const { jobs, job, calls, dir, orchestrator } = await runPipeline({ pauseForPreview: true });
    assert.equal(job.status, 'awaiting_preview');
    assert.equal(job.previewReady, true);
    assert.equal(job.stageLabel, 'Ready for review');
    assert.equal(job.videoUrl, null);
    assert.equal(job.tempCleaned, undefined);
    assert.equal(calls.filter((item) => item.type === 'create').length, 1);
    assert.ok(orchestrator.previewPath(job.id, 'start'));
    assert.ok(orchestrator.previewPath(job.id, 'end'));
    await fs.access(orchestrator.previewPath(job.id, 'start'));
    await fs.access(orchestrator.previewPath(job.id, 'end'));

    const continued = orchestrator.continueJob(job.id);
    await continued.pending;
    const finished = jobs.get(job.id);
    assert.equal(finished.status, 'completed');
    assert.equal(finished.videoUrl, 'https://cdn.test/final.mp4');
    assert.equal(calls.filter((item) => item.type === 'create').length, 2);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('regenerates the paused twilight end frame with an updated custom prompt', async () => {
    const { jobs, job, calls, dir, orchestrator } = await runPipeline({
      pauseForPreview: true,
      customPrompt: 'Keep the porch lights warm.',
    });
    assert.equal(job.status, 'awaiting_preview');
    await orchestrator.regenerateEndFrame(job.id, 'Add a faint moon above the ridge.');
    const endFrames = calls.filter((item) => item.type === 'endFrame');
    assert.equal(endFrames.length, 2);
    assert.match(endFrames[1].params.prompt, /faint moon above the ridge/i);
    assert.equal(jobs.get(job.id).status, 'awaiting_preview');
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('keeps the earlier end frame ready to approve when regenerating fails', async () => {
    const overrides = { pauseForPreview: true };
    const { jobs, job, dir, orchestrator } = await runPipeline(overrides);
    overrides.failEndFrame = true;
    await assert.rejects(orchestrator.regenerateEndFrame(job.id, 'Add a moon.'), /quota/i);
    assert.equal(jobs.get(job.id).status, 'awaiting_preview');
    assert.equal(jobs.get(job.id).previewReady, true);
    orchestrator.continueJob(job.id);
    await jobs.get(job.id).pending;
    assert.equal(jobs.get(job.id).status, 'completed');
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('runs the four-stage pipeline for virtual staging and other effect presets', async () => {
    const { job, calls, dir } = await runPipeline({
      transition: 'virtual-staging',
      timelapseMotion: 'crane-up',
      prompt: 'stage the empty living room',
    });
    assert.equal(job.status, 'completed');
    assert.equal(job.transition, 'virtual-staging');
    assert.equal(job.stageLabel, GENERIC_STAGES[4].stageLabel);
    const creates = calls.filter((item) => item.type === 'create');
    assert.equal(creates[0].params.movement, 'crane-up');
    assert.equal(creates[1].params.movement, 'virtual-staging');
    const endFrame = calls.find((item) => item.type === 'endFrame');
    assert.match(endFrame.params.prompt, /staged/i);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('maps season preset pairs onto the seasons end-frame prompt', async () => {
    const { job, calls, dir } = await runPipeline({
      transition: 'seasons',
      seasonPair: 'winter-to-spring',
      timelapseMotion: 'dolly-left',
    });
    assert.equal(job.status, 'completed');
    assert.equal(job.seasonPair, 'winter-spring');
    const endFrame = calls.find((item) => item.type === 'endFrame');
    assert.match(endFrame.params.prompt, /winter to spring/i);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('pauses a non-twilight camera-move effect for preview and continues to Kling', async () => {
    const { jobs, job, calls, dir, orchestrator } = await runPipeline({
      transition: 'pond-fill',
      timelapseMotion: 'dolly-forward',
      pauseForPreview: true,
    });
    assert.equal(job.status, 'awaiting_preview');
    assert.equal(job.previewReady, true);
    const continued = orchestrator.continueJob(job.id);
    await continued.pending;
    const finished = jobs.get(job.id);
    assert.equal(finished.status, 'completed');
    assert.equal(calls.filter((item) => item.type === 'create').length, 2);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('stops cleanly when the job is cancelled', async () => {
    const jobs = createJobStore();
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cinemotion-cancel-'));
    const startBuffer = await writeJpeg(path.join(dir, 'start.jpg'), { r: 10, g: 10, b: 10 });
    const orchestrator = createMovingTwilightOrchestrator({
      jobs,
      workRoot: dir,
      kling: {
        async createImageToVideo() {
          return { taskId: 'move-task', model: 'kling-4.0-flash' };
        },
        async waitForTask(_taskId, _model, _onProgress, shouldStop) {
          const id = [...jobs.jobs.keys()][0];
          jobs.cancel(id);
          if (shouldStop && shouldStop()) {
            throw new KlingError('Generation stopped', { status: 499, code: 'cancelled' });
          }
          return { status: 'completed', videoUrl: 'https://cdn.test/base.mp4' };
        },
      },
      endFrames: { async generate() { throw new Error('should not convert after cancel'); } },
      extractFrames: async () => { throw new Error('should not extract after cancel'); },
    });
    const job = orchestrator.start({
      startImage: prepared(startBuffer),
      timelapseMotion: 'dolly-forward',
      settings: { duration: 5, resolution: '720p', mode: 'pro' },
    });
    await job.pending;
    const stored = jobs.get(job.id);
    assert.equal(stored.status, 'failed');
    assert.equal(stored.error, 'Generation stopped');
    await fs.rm(dir, { recursive: true, force: true });
  });
});

describe('moving twilight HTTP status', () => {
  let server;
  let port;
  let jobs;

  before(async () => {
    const loaded = require('../server');
    jobs = loaded.jobs;
    server = http.createServer(loaded.app);
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    port = server.address().port;
  });

  after(async () => {
    await new Promise((resolve, reject) => server.close((error) => (error ? reject(error) : resolve())));
  });

  it('returns live stage labels for a pipeline job without polling Kling', async () => {
    const job = jobs.create({
      id: 'twilight-job-1',
      pipeline: 'moving-twilight',
      status: 'processing',
      progress: 54,
      stage: 3,
      stageLabel: 'Converting end frame to twilight',
      timelapseMotion: 'dolly-forward',
    });
    const response = await fetch(`http://127.0.0.1:${port}/api/status/${job.id}`);
    const body = await response.json();
    assert.equal(response.status, 200);
    assert.equal(body.stage, 3);
    assert.equal(body.stageLabel, 'Converting end frame to twilight');
    assert.equal(body.progress, 54);
    assert.equal(body.pipeline, 'moving-twilight');
  });

  it('exposes preview URLs when a moving twilight job is awaiting review', async () => {
    const job = jobs.create({
      id: 'twilight-job-preview',
      pipeline: 'moving-twilight',
      status: 'awaiting_preview',
      progress: 64,
      stage: 3,
      stageLabel: 'Ready for review',
      previewReady: true,
      pauseForPreview: true,
      timelapseMotion: 'dolly-forward',
    });
    const response = await fetch(`http://127.0.0.1:${port}/api/status/${job.id}`);
    const body = await response.json();
    assert.equal(response.status, 200);
    assert.equal(body.status, 'awaiting_preview');
    assert.equal(body.previewReady, true);
    assert.equal(body.startFrameUrl, `/api/moving-twilight/${job.id}/preview/start`);
    assert.equal(body.endFrameUrl, `/api/moving-twilight/${job.id}/preview/end`);
  });

  it('rejects continue when the job is not waiting for review', async () => {
    jobs.create({
      id: 'twilight-job-continue-miss',
      pipeline: 'moving-twilight',
      status: 'processing',
    });
    const response = await fetch(`http://127.0.0.1:${port}/api/moving-twilight/twilight-job-continue-miss/continue`, {
      method: 'POST',
    });
    assert.equal(response.status, 409);
  });

  it('cancels a pipeline job through POST /api/cancel/:jobId', async () => {
    jobs.create({
      id: 'twilight-job-cancel',
      pipeline: 'moving-twilight',
      status: 'processing',
      stageLabel: 'Generating daytime camera move',
    });
    const response = await fetch(`http://127.0.0.1:${port}/api/cancel/twilight-job-cancel`, { method: 'POST' });
    const body = await response.json();
    assert.equal(response.status, 200);
    assert.equal(body.cancelled, true);
    assert.equal(jobs.get('twilight-job-cancel').cancelled, true);
  });
});
