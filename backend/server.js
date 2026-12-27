'use strict';

const express = require('express');
const multer = require('multer');
const cors = require('cors');
const fs = require('fs').promises;
const path = require('path');
require('dotenv').config();

const { loadConfig, normalizeDuration, normalizeResolution, normalizeMode, normalizeModel, resolveEndFrameProvider } = require('./src/config');
const { prepareImage, prepareImageFromBuffer } = require('./src/image');
const { createJobStore } = require('./src/jobs');
const { createKlingClient } = require('./src/providers/kling');
const { createClaudeClient, PromptModelError } = require('./src/providers/claude');
const { createGeminiClient } = require('./src/providers/gemini');
const { createEndFrameService } = require('./src/endFrame');
const {
  catalog,
  buildPromptForRequest,
  buildEndFramePrompt,
  claudeInstruction,
} = require('./src/prompts');

const config = loadConfig();
const jobs = createJobStore();
const kling = createKlingClient({ config: config.kling });
const gemini = createGeminiClient({ config: config.gemini });
const claude = createClaudeClient({
  apiKey: config.anthropicApiKey,
  model: config.promptModel,
  version: config.anthropicVersion,
});
const endFrames = createEndFrameService({ config, kling, gemini });

const app = express();
const upload = multer({ dest: path.join(__dirname, 'uploads') });

app.use(cors({ origin: config.corsOrigin === '*' ? true : config.corsOrigin.split(',') }));
app.use(express.json({ limit: '25mb' }));

function sendError(res, error) {
  const status = error.status || 500;
  res.status(status).json({
    error: error.message,
    code: error.code,
    model: error.model,
    requestId: error.requestId,
    provider: error.provider,
  });
}

function generationSettings(body = {}) {
  const model = normalizeModel(body.model || config.kling.model);
  const mode = normalizeMode(body.mode || config.kling.mode);
  const duration = normalizeDuration(body.duration || config.kling.duration, model);
  const hasEndFrame = Boolean(body.hasEndFrame);
  const resolution = normalizeResolution(body.resolution || config.kling.resolution, mode, model, hasEndFrame);
  return {
    model,
    mode,
    duration,
    resolution,
    aspectRatio: body.aspectRatio || config.kling.aspectRatio,
    hasEndFrame,
  };
}

async function readUpload(file) {
  if (!file) return null;
  return prepareImage(file.path);
}

async function startVideoJob({ startImage, endImage, prompt, settings, feature, movement }) {
  const created = await kling.createImageToVideo({
    startImage: startImage.base64,
    endImage: endImage ? endImage.base64 : undefined,
    prompt,
    feature,
    movement,
    ...settings,
  });
  const job = jobs.create({
    id: created.taskId,
    provider: 'kling',
    status: 'processing',
    progress: 10,
    prompt,
    feature,
    movement,
    settings: {
      ...settings,
      model: created.model || settings.model,
      motionMode: created.motionMode,
      cameraPlan: created.cameraPlan,
      cameraControl: created.cameraControl || null,
    },
    videoUrl: null,
  });
  job.created = created;
  return job;
}

app.get('/health', (req, res) => {
  res.json({
    status: 'ok',
    message: 'CineMotion API Server Running',
    provider: 'kling',
    promptModel: config.promptModel,
    videoModel: config.kling.model,
    endFrameProvider: resolveEndFrameProvider(config),
    endFrameProviderSetting: config.endFrameProvider,
    geminiImageModel: config.gemini.model,
  });
});

app.get('/api/catalog', (req, res) => {
  res.json({
    ...catalog(),
    defaults: {
      model: config.kling.model,
      mode: config.kling.mode,
      duration: config.kling.duration,
      resolution: config.kling.resolution,
      aspectRatio: config.kling.aspectRatio,
      promptModel: config.promptModel,
    },
    models: ['kling-4.0', 'kling-4.5-preview', 'kling-4.0-flash', 'kling-3.0', 'kling-2.6', 'kling-v3'],
    modelResolutions: {
      'kling-4.0': ['720p', '1080p', '4k'],
      'kling-4.5-preview': ['480p', '1080p'],
      'kling-4.0-flash': ['720p'],
      'kling-3.0': ['720p', '1080p', '4k'],
      'kling-2.6': ['720p', '1080p'],
      'kling-v3': ['720p', '1080p'],
    },
    cameraControl: {
      mode: config.kling.cameraControl,
      model: config.kling.cameraControlModel,
    },
  });
});

app.post('/api/generate-prompt', upload.single('image'), async (req, res) => {
  try {
    if (!req.file) return res.status(400).json({ error: 'No image file uploaded' });
    const image = await prepareImage(req.file.path);
    const duration = Number.parseInt(req.body.duration, 10) || 5;
    const feature = req.body.feature || 'camera';
    const instruction = claudeInstruction({
      feature,
      movement: req.body.movement,
      duration,
      transition: req.body.transition,
      seasonPair: req.body.seasonPair,
    });
    const result = await claude.generatePrompt({
      imageBase64: image.base64,
      mediaType: image.mediaType,
      instruction,
    });
    res.json({ prompt: result.prompt, model: result.model, source: 'claude' });
  } catch (error) {
    console.error('Error generating prompt:', error);
    if (error instanceof PromptModelError) return sendError(res, error);
    sendError(res, error);
  }
});

app.post('/api/template-prompt', (req, res) => {
  const prompt = buildPromptForRequest(req.body || {});
  res.json({ prompt, source: 'template' });
});

app.post('/api/generate-end-frame', upload.single('image'), async (req, res) => {
  try {
    if (!req.file) return res.status(400).json({ error: 'No image file uploaded' });
    const image = await prepareImage(req.file.path);
    const prompt = buildEndFramePrompt({
      transition: req.body.transition || 'day-to-night',
      seasonPair: req.body.seasonPair,
      customPrompt: req.body.customPrompt,
    });
    if (!prompt) {
      return res.status(400).json({ error: 'This transition needs a custom end-frame prompt or an uploaded after frame.' });
    }
    const generated = await endFrames.generate({
      startImage: image,
      prompt,
      aspectRatio: req.body.aspectRatio || config.kling.aspectRatio,
      width: image.width,
      height: image.height,
    });
    res.json({
      imageUrl: generated.imageUrl,
      prompt,
      taskId: generated.taskId,
      endFrameProvider: generated.provider,
      model: generated.model,
    });
  } catch (error) {
    console.error('Error generating end frame:', error);
    sendError(res, error);
  }
});

async function handleGenerateVideo(req, res) {
  try {
    const startFile = req.files?.image?.[0];
    if (!startFile) return res.status(400).json({ error: 'No image file uploaded' });

    const feature = req.body.feature || 'camera';
    const settings = generationSettings({
      ...req.body,
      hasEndFrame: Boolean(req.files?.endImage?.[0] || req.body.endImageUrl),
    });
    const prompt = (req.body.prompt && String(req.body.prompt).trim())
      || buildPromptForRequest({ ...req.body, duration: settings.duration, hasEndFrame: settings.hasEndFrame });

    const startImage = await readUpload(startFile);
    let endImage = await readUpload(req.files?.endImage?.[0]);

    if (!endImage && req.body.endImageUrl) {
      if (String(req.body.endImageUrl).startsWith('data:')) {
        const comma = String(req.body.endImageUrl).indexOf(',');
        const buffer = Buffer.from(String(req.body.endImageUrl).slice(comma + 1), 'base64');
        endImage = await prepareImageFromBuffer(buffer);
      } else {
        const fetched = await fetch(req.body.endImageUrl);
        if (!fetched.ok) throw new Error('Could not download generated end frame');
        const buffer = Buffer.from(await fetched.arrayBuffer());
        const tmp = path.join(__dirname, 'uploads', `end-${Date.now()}.jpg`);
        await fs.writeFile(tmp, buffer);
        endImage = await prepareImage(tmp);
      }
    }

    let endFrameProvider = null;
    if (feature === 'transition' && req.body.workflow === 'generated-end-frame' && !endImage) {
      const endPrompt = buildEndFramePrompt({
        transition: req.body.transition,
        seasonPair: req.body.seasonPair,
        customPrompt: req.body.customPrompt,
      });
      const generated = await endFrames.generate({
        startImage,
        prompt: endPrompt,
        aspectRatio: settings.aspectRatio,
        width: startImage.width,
        height: startImage.height,
      });
      endImage = await prepareImageFromBuffer(generated.buffer);
      endFrameProvider = generated.provider;
      settings.hasEndFrame = true;
      settings.resolution = normalizeResolution(settings.resolution, settings.mode, settings.model, true);
      settings.endFrameProvider = generated.provider;
    }

    const job = await startVideoJob({
      startImage,
      endImage,
      prompt,
      settings,
      feature,
      movement: req.body.movement || req.body.transition,
    });

    res.json({
      jobId: job.id,
      status: job.status,
      message: 'Video generation started',
      settings: job.settings,
      motionMode: job.settings.motionMode,
      cameraPlan: job.settings.cameraPlan,
      endFrameProvider,
    });
  } catch (error) {
    console.error('Error starting video generation:', error);
    sendError(res, error);
  }
}

const videoUpload = upload.fields([
  { name: 'image', maxCount: 1 },
  { name: 'endImage', maxCount: 1 },
]);

app.post('/api/generate-video', videoUpload, handleGenerateVideo);
app.post('/api/regenerate-video', videoUpload, handleGenerateVideo);

app.get('/api/status/:jobId', async (req, res) => {
  try {
    const job = jobs.get(req.params.jobId);
    if (!job) return res.status(404).json({ error: 'Job not found' });
    const task = await kling.getTask(job.id, job.settings?.model);
    jobs.update(job.id, {
      status: task.status,
      progress: task.progress,
      videoUrl: task.videoUrl,
      error: task.error,
    });
    res.json({
      jobId: job.id,
      status: task.status,
      videoUrl: task.videoUrl,
      error: task.error,
      progress: task.progress,
    });
  } catch (error) {
    console.error('Error checking status:', error);
    sendError(res, error);
  }
});

app.get('/api/download/:jobId', async (req, res) => {
  try {
    const job = jobs.get(req.params.jobId);
    if (!job || !job.videoUrl) return res.status(404).json({ error: 'Video not found' });
    const videoResponse = await fetch(job.videoUrl);
    if (!videoResponse.ok) throw new Error('Failed to download generated video');
    const videoBuffer = Buffer.from(await videoResponse.arrayBuffer());
    res.setHeader('Content-Type', 'video/mp4');
    res.setHeader('Content-Disposition', `attachment; filename="cinemotion-${job.id}.mp4"`);
    res.send(videoBuffer);
  } catch (error) {
    console.error('Error downloading video:', error);
    sendError(res, error);
  }
});

app.delete('/api/cleanup/:filename', async (req, res) => {
  try {
    const filename = path.basename(req.params.filename);
    const filePath = path.join(__dirname, 'uploads', filename);
    await fs.unlink(filePath).catch(() => {});
    res.json({ success: true });
  } catch (error) {
    sendError(res, error);
  }
});

if (require.main === module) {
  app.listen(config.port, () => {
    console.log(`CineMotion API Server running on port ${config.port}`);
    console.log(`Health check: http://localhost:${config.port}/health`);
    console.log(`Video provider: Kling (${config.kling.model})`);
    console.log(`Prompt model: ${config.promptModel}`);
    console.log(`End-frame provider: ${resolveEndFrameProvider(config)} (${config.endFrameProvider})`);
  });
}

module.exports = { app, jobs, kling, gemini, claude, endFrames, config };
