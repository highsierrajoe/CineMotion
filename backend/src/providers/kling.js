'use strict';

const { createTokenCache } = require('../auth/klingJwt');
const {
  normalizeModel,
  getModelCaps,
  normalizeDuration,
  normalizeResolution,
  normalizeMode,
} = require('../config');
const { stripDataUri } = require('../image');
const { planCameraRequest, legacyModelName, NEGATIVE_PROMPT } = require('../cameraControl');

class KlingError extends Error {
  constructor(message, details = {}) {
    super(message);
    this.name = 'KlingError';
    this.status = details.status || 502;
    this.code = details.code;
    this.requestId = details.requestId;
    this.body = details.body;
  }
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function createKlingClient(options = {}) {
  const fetchImpl = options.fetch || globalThis.fetch;
  const config = options.config || {};
  const tokenCache = createTokenCache();

  function authHeader() {
    if (config.apiKey) return `Bearer ${config.apiKey}`;
    if (config.accessKey && config.secretKey) {
      return `Bearer ${tokenCache.get(config.accessKey, config.secretKey)}`;
    }
    throw new KlingError('Kling credentials missing. Set KLING_API_KEY or KLING_ACCESS_KEY + KLING_SECRET_KEY.', { status: 500 });
  }

  function usesLegacy(model) {
    const style = String(config.apiStyle || 'auto').toLowerCase();
    if (style === 'legacy') return true;
    if (style === 'v2') return false;
    return /^kling-v/i.test(String(model || ''));
  }

  async function request(method, path, body) {
    const url = `${config.baseUrl}${path}`;
    const response = await fetchImpl(url, {
      method,
      headers: {
        Authorization: authHeader(),
        'Content-Type': 'application/json',
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    const text = await response.text();
    let json = {};
    try {
      json = text ? JSON.parse(text) : {};
    } catch (error) {
      throw new KlingError(`Kling returned non-JSON (${response.status}): ${text.slice(0, 240)}`, {
        status: response.status,
        body: text,
      });
    }
    if (!response.ok || (json.code != null && json.code !== 0)) {
      throw new KlingError(json.message || `Kling request failed (${response.status})`, {
        status: response.status >= 400 ? response.status : 502,
        code: json.code,
        requestId: json.request_id,
        body: json,
      });
    }
    return json;
  }

  function imagePayload(value) {
    if (!value) return '';
    const text = String(value);
    if (/^https?:\/\//i.test(text)) return text;
    return stripDataUri(text);
  }

  function buildModernBody(params) {
    const model = normalizeModel(params.model || config.model);
    const caps = getModelCaps(model);
    const hasEndFrame = Boolean(params.endImage);
    if (hasEndFrame && !caps.firstLast) {
      throw new KlingError(`${model} does not support start + end frame generation. Choose kling-4.0, kling-3.0, or kling-2.6.`, { status: 400 });
    }
    const duration = normalizeDuration(params.duration == null || params.duration === '' ? config.duration : params.duration, model);
    const resolution = normalizeResolution(
      params.resolution || config.resolution,
      params.mode || config.mode,
      model,
      hasEndFrame,
    );
    const prompt = String(params.prompt || '').slice(0, caps.maxPrompt);
    const contents = [];
    if (prompt) contents.push({ type: 'prompt', text: prompt });
    if (params.negativePrompt && contents[0] && !/avoid:/i.test(contents[0].text)) {
      contents[0].text = `${contents[0].text} Avoid: ${params.negativePrompt}`.trim();
    }
    contents.push({ type: 'first_frame', url: imagePayload(params.startImage), id: 'start' });
    if (hasEndFrame) {
      contents.push({ type: 'last_frame', url: imagePayload(params.endImage), id: 'end' });
    }
    const settings = {
      duration,
      resolution,
    };
    const audio = params.audio;
    if (audio != null && audio !== '' && String(audio).toLowerCase() !== 'off') {
      settings.audio = audio;
    }
    if (params.aspectRatio || config.aspectRatio) {
      settings.aspect_ratio = params.aspectRatio || config.aspectRatio;
    }
    return {
      path: `/image-to-video/${model}`,
      body: {
        contents,
        settings,
        options: { watermark_info: { enabled: false } },
      },
      meta: { model, duration, resolution, mode: normalizeMode(params.mode || config.mode), apiStyle: 'v2' },
    };
  }

  function buildLegacyBody(params) {
    const modelName = legacyModelName(params.model || 'kling-v2-6');
    const durationModel = modelName === 'kling-v3' ? 'kling-3.0' : 'kling-2.6';
    const duration = String(normalizeDuration(params.duration == null || params.duration === '' ? config.duration : params.duration, durationModel));
    const mode = normalizeMode(params.mode || config.mode) === 'standard' ? 'std' : 'pro';
    const body = {
      model_name: modelName,
      image: imagePayload(params.startImage),
      prompt: String(params.prompt || '').slice(0, 2500),
      negative_prompt: String(params.negativePrompt || NEGATIVE_PROMPT).slice(0, 2500),
      duration,
      mode,
      aspect_ratio: params.aspectRatio || config.aspectRatio || '16:9',
    };
    if (params.endImage) body.image_tail = imagePayload(params.endImage);
    if (params.cameraControl && !params.endImage) {
      body.camera_control = {
        type: params.cameraControl.type,
        ...(params.cameraControl.config ? { config: params.cameraControl.config } : {}),
      };
    }
    return {
      path: '/v1/videos/image2video',
      body,
      meta: {
        model: modelName,
        duration: Number(duration),
        resolution: mode === 'std' ? '720p' : '1080p',
        mode: normalizeMode(params.mode || config.mode),
        apiStyle: 'legacy',
        cameraControl: body.camera_control || null,
      },
    };
  }

  function isCameraControlRejection(error) {
    const message = String(error?.message || error?.body?.message || '').toLowerCase();
    return /camera_control|camera control|not supported/.test(message);
  }

  async function submitBuilt(built) {
    const json = await request('POST', built.path, built.body);
    const taskId = json.data?.id || json.data?.task_id;
    if (!taskId) {
      throw new KlingError('Kling did not return a task id.', { body: json });
    }
    return {
      taskId,
      status: json.data?.status || json.data?.task_status || 'submitted',
      ...built.meta,
      raw: json,
    };
  }

  async function createImageToVideo(params) {
    if (!params.startImage) {
      throw new KlingError('A start image is required for image-to-video.', { status: 400 });
    }
    const plan = planCameraRequest(params, config);
    const requestParams = {
      ...params,
      model: plan.model,
      prompt: plan.prompt,
      negativePrompt: plan.negativePrompt,
      cameraControl: plan.cameraControl,
      resolution: plan.resolution,
    };
    const useLegacy = plan.useCameraControl || usesLegacy(requestParams.model);
    const built = useLegacy ? buildLegacyBody(requestParams) : buildModernBody(requestParams);
    built.meta.motionMode = plan.motionMode;
    built.meta.cameraPlan = plan.reason;
    built.meta.requestedModel = plan.requestedModel;
    try {
      return await submitBuilt(built);
    } catch (error) {
      if (plan.useCameraControl && isCameraControlRejection(error)) {
        const fallbackParams = {
          ...params,
          prompt: plan.prompt,
          negativePrompt: plan.negativePrompt,
          cameraControl: null,
        };
        const fallback = usesLegacy(params.model || config.model)
          ? buildLegacyBody(fallbackParams)
          : buildModernBody(fallbackParams);
        fallback.meta.motionMode = 'prompt';
        fallback.meta.cameraPlan = `camera_control rejected; fell back to prompt motion (${error.message})`;
        fallback.meta.requestedModel = plan.requestedModel;
        return submitBuilt(fallback);
      }
      throw error;
    }
  }

  function extractVideoUrl(task) {
    const outputs = task.outputs || [];
    const video = outputs.find((item) => item.type === 'video') || outputs[0];
    if (video?.url) return video.url;
    const legacy = task.task_result?.videos?.[0];
    return legacy?.url || null;
  }

  function normalizeStatus(raw) {
    const value = String(raw || '').toLowerCase();
    if (['succeed', 'succeeded', 'success', 'completed'].includes(value)) return 'completed';
    if (['failed', 'fail', 'error'].includes(value)) return 'failed';
    if (['submitted', 'pending', 'queued'].includes(value)) return 'processing';
    return 'processing';
  }

  async function getTask(taskId, model) {
    if (usesLegacy(model || config.model)) {
      const json = await request('GET', `/v1/videos/image2video/${encodeURIComponent(taskId)}`);
      const data = json.data || {};
      const status = normalizeStatus(data.task_status);
      return {
        taskId,
        status,
        progress: status === 'completed' ? 100 : status === 'failed' ? 100 : 45,
        videoUrl: extractVideoUrl(data),
        error: status === 'failed' ? (data.task_status_msg || 'Kling generation failed') : null,
        raw: json,
      };
    }
    const json = await request('GET', `/tasks?task_ids=${encodeURIComponent(taskId)}`);
    const data = Array.isArray(json.data) ? json.data[0] : json.data;
    if (!data) {
      throw new KlingError(`Kling task ${taskId} was not found.`, { status: 404, body: json });
    }
    const status = normalizeStatus(data.status);
    return {
      taskId,
      status,
      progress: status === 'completed' ? 100 : status === 'failed' ? 100 : data.status === 'submitted' ? 15 : 55,
      videoUrl: extractVideoUrl(data),
      error: status === 'failed' ? (data.message || 'Kling generation failed') : null,
      raw: json,
    };
  }

  async function waitForTask(taskId, model, onProgress, shouldStop) {
    const started = Date.now();
    const timeout = config.pollTimeoutMs || 12 * 60 * 1000;
    const interval = config.pollIntervalMs || 4000;
    while (Date.now() - started < timeout) {
      if (typeof shouldStop === 'function' && shouldStop()) {
        throw new KlingError('Generation stopped', { status: 499, code: 'cancelled' });
      }
      const task = await getTask(taskId, model);
      if (onProgress) onProgress(task);
      if (task.status === 'completed' || task.status === 'failed') return task;
      await sleep(interval);
    }
    throw new KlingError(`Timed out waiting for Kling task ${taskId}.`, { status: 504 });
  }

  async function createEndFrameImage(params) {
    const imageModel = params.imageModel || config.imageModel || 'kling-4.0';
    const contents = [
      { type: 'prompt', text: params.prompt },
      { type: 'refer_image', url: imagePayload(params.startImage), id: 'source' },
    ];
    const json = await request('POST', `/image-generation/${imageModel}`, {
      contents,
      settings: {
        result_type: 'single',
        n: 1,
        resolution: '2k',
        aspect_ratio: params.aspectRatio || 'auto',
      },
      options: { watermark_info: { enabled: false } },
    });
    const taskId = json.data?.id;
    if (!taskId) throw new KlingError('Kling image generation did not return a task id.', { body: json });
    return { taskId, status: json.data?.status || 'submitted' };
  }

  async function getImageTask(taskId) {
    const json = await request('GET', `/tasks?task_ids=${encodeURIComponent(taskId)}`);
    const data = Array.isArray(json.data) ? json.data[0] : json.data;
    if (!data) throw new KlingError(`Kling image task ${taskId} was not found.`, { status: 404 });
    const status = normalizeStatus(data.status);
    const image = (data.outputs || []).find((item) => item.type === 'image') || (data.outputs || [])[0];
    return {
      taskId,
      status,
      imageUrl: image?.url || null,
      error: status === 'failed' ? (data.message || 'End-frame generation failed') : null,
      raw: json,
    };
  }

  async function waitForImage(taskId) {
    const started = Date.now();
    const timeout = config.pollTimeoutMs || 12 * 60 * 1000;
    const interval = config.pollIntervalMs || 4000;
    while (Date.now() - started < timeout) {
      const task = await getImageTask(taskId);
      if (task.status === 'completed' || task.status === 'failed') return task;
      await sleep(interval);
    }
    throw new KlingError(`Timed out waiting for Kling image task ${taskId}.`, { status: 504 });
  }

  return {
    createImageToVideo,
    getTask,
    waitForTask,
    createEndFrameImage,
    getImageTask,
    waitForImage,
    usesLegacy,
    buildModernBody,
    buildLegacyBody,
    planCameraRequest: (params) => planCameraRequest(params, config),
  };
}

module.exports = { createKlingClient, KlingError };
