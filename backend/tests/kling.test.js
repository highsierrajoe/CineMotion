'use strict';

const { describe, it } = require('node:test');
const assert = require('node:assert/strict');
const { createKlingClient, KlingError } = require('../src/providers/kling');
const { encodeKlingJwt } = require('../src/auth/klingJwt');
const { normalizeDuration, normalizeResolution, loadConfig } = require('../src/config');

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async text() { return JSON.stringify(body); },
    async json() { return body; },
  };
}

describe('Kling client', () => {
  it('creates a single-frame image-to-video task with duration and resolution', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://api-singapore.klingai.com',
        model: 'kling-4.0',
        mode: 'pro',
        duration: 5,
        resolution: '1080p',
        aspectRatio: '16:9',
        apiStyle: 'v2',
      },
      fetch: async (url, options) => {
        calls.push({ url, options, body: JSON.parse(options.body) });
        return jsonResponse({ code: 0, data: { id: 'task-1', status: 'submitted' } });
      },
    });

    const result = await client.createImageToVideo({
      startImage: 'abc123',
      prompt: 'slow dolly in',
      duration: 10,
      resolution: '720p',
      mode: 'standard',
    });

    assert.equal(result.taskId, 'task-1');
    assert.equal(calls[0].url, 'https://api-singapore.klingai.com/image-to-video/kling-4.0');
    assert.equal(calls[0].options.headers.Authorization, 'Bearer test-key');
    assert.equal(calls[0].body.settings.duration, 10);
    assert.equal(calls[0].body.settings.resolution, '720p');
    assert.equal(calls[0].body.settings.audio, undefined);
    assert.equal(calls[0].body.contents[1].type, 'first_frame');
    assert.equal(calls[0].body.contents.length, 2);
  });

  it('omits settings.audio by default and only sends an explicit non-off value', () => {
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-4.0',
        apiStyle: 'v2',
      },
    });

    const defaults = client.buildModernBody({
      startImage: 'abc123',
      prompt: 'slow dolly in',
      duration: 5,
      resolution: '1080p',
    });
    assert.equal(Object.prototype.hasOwnProperty.call(defaults.body.settings, 'audio'), false);

    const explicitOff = client.buildModernBody({
      startImage: 'abc123',
      prompt: 'slow dolly in',
      duration: 5,
      resolution: '1080p',
      audio: 'off',
    });
    assert.equal(Object.prototype.hasOwnProperty.call(explicitOff.body.settings, 'audio'), false);

    const explicitOn = client.buildModernBody({
      startImage: 'abc123',
      prompt: 'slow dolly in',
      duration: 5,
      resolution: '1080p',
      audio: 'on',
    });
    assert.equal(explicitOn.body.settings.audio, 'on');
  });

  it('sends start and end frames for interpolation', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-4.0',
        apiStyle: 'v2',
      },
      fetch: async (url, options) => {
        calls.push(JSON.parse(options.body));
        return jsonResponse({ code: 0, data: { id: 'task-2', status: 'submitted' } });
      },
    });

    await client.createImageToVideo({
      startImage: 'start-bytes',
      endImage: 'end-bytes',
      prompt: 'day to night',
      duration: 5,
      resolution: '1080p',
    });

    assert.equal(calls[0].contents[1].type, 'first_frame');
    assert.equal(calls[0].contents[2].type, 'last_frame');
    assert.equal(calls[0].contents[2].url, 'end-bytes');
  });

  it('maps legacy image and image_tail fields', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-v2-6',
        apiStyle: 'legacy',
        mode: 'pro',
      },
      fetch: async (url, options) => {
        calls.push({ url, body: JSON.parse(options.body) });
        return jsonResponse({ code: 0, data: { task_id: 'legacy-1', task_status: 'submitted' } });
      },
    });

    const result = await client.createImageToVideo({
      startImage: 'start',
      endImage: 'end',
      prompt: 'transition',
      duration: 5,
      model: 'kling-v2-6',
    });

    assert.equal(result.taskId, 'legacy-1');
    assert.equal(calls[0].url, 'https://example.test/v1/videos/image2video');
    assert.equal(calls[0].body.image, 'start');
    assert.equal(calls[0].body.image_tail, 'end');
    assert.equal(calls[0].body.duration, '5');
  });

  it('polls modern task status and extracts the video url', async () => {
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-4.0',
        apiStyle: 'v2',
      },
      fetch: async () => jsonResponse({
        code: 0,
        data: [{
          id: 'task-9',
          status: 'succeeded',
          outputs: [{ type: 'video', url: 'https://cdn.example/video.mp4' }],
        }],
      }),
    });

    const task = await client.getTask('task-9', 'kling-4.0');
    assert.equal(task.status, 'completed');
    assert.equal(task.videoUrl, 'https://cdn.example/video.mp4');
    assert.equal(task.progress, 100);
  });

  it('surfaces Kling API errors instead of swallowing them', async () => {
    const client = createKlingClient({
      config: { apiKey: 'bad', baseUrl: 'https://example.test', model: 'kling-4.0', apiStyle: 'v2' },
      fetch: async () => jsonResponse({ code: 1001, message: 'Invalid API key' }, 401),
    });

    await assert.rejects(
      () => client.createImageToVideo({ startImage: 'abc', prompt: 'x' }),
      (error) => error instanceof KlingError && /Invalid API key/.test(error.message),
    );
  });

  it('builds a JWT for access/secret credentials', () => {
    const token = encodeKlingJwt('ak-test', 'sk-test', 1_700_000_000);
    const parts = token.split('.');
    assert.equal(parts.length, 3);
    const payload = JSON.parse(Buffer.from(parts[1], 'base64url').toString());
    assert.equal(payload.iss, 'ak-test');
    assert.equal(payload.exp, 1_700_001_800);
  });

  it('keeps camera moves on the selected Flagship model when camera control is off', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-4.0',
        cameraControl: 'off',
        cameraControlModel: 'kling-v3',
        mode: 'pro',
      },
      fetch: async (url, options) => {
        calls.push({ url, body: JSON.parse(options.body) });
        return jsonResponse({ code: 0, data: { id: 'flagship-1', status: 'submitted' } });
      },
    });

    const result = await client.createImageToVideo({
      startImage: 'start',
      prompt: 'slow slider left',
      feature: 'camera',
      movement: 'dolly-left',
      duration: 5,
      resolution: '1080p',
      model: 'kling-4.0',
    });

    assert.equal(result.taskId, 'flagship-1');
    assert.equal(result.motionMode, 'prompt');
    assert.equal(calls[0].url, 'https://example.test/image-to-video/kling-4.0');
    assert.equal(calls[0].body.camera_control, undefined);
    assert.match(calls[0].body.contents[0].text, /Avoid:/);
  });

  it('sends 480p draft resolution for kling-4.5-preview', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-4.5-preview',
        cameraControl: 'off',
      },
      fetch: async (url, options) => {
        calls.push({ url, body: JSON.parse(options.body) });
        return jsonResponse({ code: 0, data: { id: 'draft-1', status: 'submitted' } });
      },
    });

    const result = await client.createImageToVideo({
      startImage: 'start',
      prompt: 'slow dolly in',
      feature: 'camera',
      movement: 'dolly-forward',
      duration: 5,
      resolution: '480p',
      model: 'kling-4.5-preview',
    });

    assert.equal(result.resolution, '480p');
    assert.equal(calls[0].url, 'https://example.test/image-to-video/kling-4.5-preview');
    assert.equal(calls[0].body.settings.resolution, '480p');
  });

  it('sends structured camera_control for a lateral slider on kling-v3', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-4.0',
        cameraControl: 'auto',
        cameraControlModel: 'kling-v3',
        mode: 'pro',
      },
      fetch: async (url, options) => {
        calls.push({ url, body: JSON.parse(options.body) });
        return jsonResponse({ code: 0, data: { task_id: 'cam-1', task_status: 'submitted' } });
      },
    });

    const result = await client.createImageToVideo({
      startImage: 'start',
      prompt: 'slow slider left',
      feature: 'camera',
      movement: 'dolly-left',
      duration: 5,
      model: 'kling-4.0',
    });

    assert.equal(result.taskId, 'cam-1');
    assert.equal(result.motionMode, 'camera_control');
    assert.equal(calls[0].url, 'https://example.test/v1/videos/image2video');
    assert.equal(calls[0].body.model_name, 'kling-v3');
    assert.equal(calls[0].body.camera_control.type, 'simple');
    assert.equal(calls[0].body.camera_control.config.horizontal, -4);
    assert.match(calls[0].body.negative_prompt, /warped walls/);
  });

  it('sends the forward_up camera_control preset for ascending dolly push-in', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-4.0',
        cameraControl: 'auto',
        cameraControlModel: 'kling-v3',
        mode: 'pro',
      },
      fetch: async (url, options) => {
        calls.push({ url, body: JSON.parse(options.body) });
        return jsonResponse({ code: 0, data: { task_id: 'rise-1', task_status: 'submitted' } });
      },
    });

    const result = await client.createImageToVideo({
      startImage: 'start',
      prompt: 'ascending dolly push-in',
      feature: 'camera',
      movement: 'ascending-dolly-push-in',
      duration: 5,
      model: 'kling-4.0',
    });

    assert.equal(result.taskId, 'rise-1');
    assert.equal(result.motionMode, 'camera_control');
    assert.equal(calls[0].body.camera_control.type, 'forward_up');
    assert.equal(calls[0].body.camera_control.config, undefined);
  });

  it('falls back to prompt motion for two-frame transitions', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-4.0',
        cameraControl: 'auto',
        apiStyle: 'v2',
      },
      fetch: async (url, options) => {
        calls.push({ url, body: JSON.parse(options.body) });
        return jsonResponse({ code: 0, data: { id: 'tr-1', status: 'submitted' } });
      },
    });

    const result = await client.createImageToVideo({
      startImage: 'start',
      endImage: 'end',
      prompt: 'day to night',
      feature: 'transition',
      movement: 'day-to-night',
      duration: 5,
      model: 'kling-4.0',
    });

    assert.equal(result.motionMode, 'prompt');
    assert.equal(calls[0].url, 'https://example.test/image-to-video/kling-4.0');
    assert.equal(calls[0].body.contents[2].type, 'last_frame');
    assert.equal(calls[0].body.camera_control, undefined);
  });

  it('retries with prompt motion if camera_control is rejected', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-v3',
        cameraControl: 'on',
        cameraControlModel: 'kling-v3',
      },
      fetch: async (url, options) => {
        const body = JSON.parse(options.body);
        calls.push({ url, body });
        if (body.camera_control) {
          return jsonResponse({ code: 1200, message: 'camera_control is not supported' }, 400);
        }
        return jsonResponse({ code: 0, data: { id: 'fallback-1', status: 'submitted' } });
      },
    });

    const result = await client.createImageToVideo({
      startImage: 'start',
      prompt: 'tilt up the ceiling',
      feature: 'camera',
      movement: 'tilt-up-ceiling',
      duration: 5,
      model: 'kling-4.0',
    });

    assert.equal(result.taskId, 'fallback-1');
    assert.equal(result.motionMode, 'prompt');
    assert.equal(calls.length, 2);
    assert.equal(calls[1].body.camera_control, undefined);
  });

  it('honors duration and resolution normalization', () => {
    assert.equal(normalizeDuration(10, 'kling-4.0'), 10);
    assert.equal(normalizeDuration(7, 'kling-4.0'), 7);
    assert.equal(normalizeDuration(3, 'kling-4.0'), 3);
    assert.equal(normalizeDuration(7, 'kling-2.6'), 5);
    assert.equal(normalizeDuration(9, 'kling-2.6'), 10);
    assert.equal(normalizeResolution('360p', 'pro', 'kling-4.0', false), '720p');
    assert.equal(normalizeResolution('720p', 'pro', 'kling-2.6', true), '1080p');
    assert.equal(normalizeResolution('480p', 'pro', 'kling-4.5-preview', false), '480p');
    assert.equal(normalizeResolution('720p', 'pro', 'kling-4.5-preview', false), '480p');
    assert.equal(normalizeResolution('1080p', 'pro', 'kling-4.0-flash', false), '720p');
    assert.equal(normalizeResolution('480p', 'pro', 'kling-4.0', false), '720p');
  });

  it('defaults KLING_CAMERA_CONTROL to off', () => {
    const previous = process.env.KLING_CAMERA_CONTROL;
    delete process.env.KLING_CAMERA_CONTROL;
    try {
      assert.equal(loadConfig().kling.cameraControl, 'off');
    } finally {
      if (previous == null) delete process.env.KLING_CAMERA_CONTROL;
      else process.env.KLING_CAMERA_CONTROL = previous;
    }
  });
});
