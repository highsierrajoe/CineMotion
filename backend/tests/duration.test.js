'use strict';

const { describe, it, before, after } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const sharp = require('sharp');
const {
  DEFAULT_DURATION,
  getDurationBounds,
  normalizeDuration,
  validateDuration,
  loadConfig,
  modelDurationCaps,
} = require('../src/config');
const { createKlingClient } = require('../src/providers/kling');
const { selectStage1Settings, selectStage4Settings } = require('../src/movingTwilight');

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async text() { return JSON.stringify(body); },
    async json() { return body; },
  };
}

describe('duration bounds', () => {
  it('defaults to 3 seconds on models that allow it', () => {
    assert.equal(DEFAULT_DURATION, 3);
    assert.equal(getDurationBounds('kling-4.0').defaultDuration, 3);
    assert.equal(getDurationBounds('kling-4.0').min, 3);
    assert.equal(getDurationBounds('kling-4.0').max, 30);
    assert.equal(getDurationBounds('kling-4.5-preview').max, 45);
    assert.equal(getDurationBounds('kling-4.0-flash').max, 20);
    assert.equal(getDurationBounds('kling-3.0').max, 15);
    assert.equal(getDurationBounds('kling-v3').max, 15);
    assert.equal(getDurationBounds('kling-2.6').min, 5);
    assert.equal(getDurationBounds('kling-2.6').defaultDuration, 5);
    assert.deepEqual(getDurationBounds('kling-2.6').allowed, [5, 10]);
  });

  it('accepts every integer in the model range and rejects values outside it', () => {
    for (const duration of [3, 4, 6, 7, 8, 10, 15, 20, 30]) {
      assert.equal(validateDuration(duration, 'kling-4.0').ok, true);
      assert.equal(validateDuration(duration, 'kling-4.0').duration, duration);
    }
    assert.equal(validateDuration(31, 'kling-4.0').ok, false);
    assert.equal(validateDuration(2, 'kling-4.0').ok, false);
    assert.equal(validateDuration(21, 'kling-4.0-flash').ok, false);
    assert.equal(validateDuration(16, 'kling-3.0').ok, false);
    assert.equal(validateDuration(7, 'kling-2.6').ok, false);
    assert.equal(validateDuration('3.5', 'kling-4.0').ok, false);
    assert.equal(validateDuration('abc', 'kling-4.0').ok, false);
    assert.equal(validateDuration(undefined, 'kling-4.0').duration, 3);
    assert.equal(validateDuration('', 'kling-4.0').duration, 3);
  });

  it('clamps provider durations instead of sending out-of-range values to Kling', () => {
    assert.equal(normalizeDuration(18, 'kling-4.0'), 18);
    assert.equal(normalizeDuration(45, 'kling-4.5-preview'), 45);
    assert.equal(normalizeDuration(45, 'kling-4.0'), 30);
    assert.equal(normalizeDuration(3, 'kling-2.6'), 5);
  });

  it('loads KLING_DURATION default as 3 when unset', () => {
    const previousDuration = process.env.KLING_DURATION;
    const previousModel = process.env.KLING_MODEL;
    delete process.env.KLING_DURATION;
    process.env.KLING_MODEL = 'kling-4.0';
    try {
      assert.equal(loadConfig().kling.duration, 3);
    } finally {
      if (previousDuration == null) delete process.env.KLING_DURATION;
      else process.env.KLING_DURATION = previousDuration;
      if (previousModel == null) delete process.env.KLING_MODEL;
      else process.env.KLING_MODEL = previousModel;
    }
  });

  it('exposes per-model caps for catalog consumers', () => {
    const caps = modelDurationCaps();
    assert.equal(caps['kling-4.0'].label, '3–30s');
    assert.equal(caps['kling-2.6'].continuous, false);
    assert.ok(caps['kling-4.0'].allowedDurations.includes(7));
  });
});

describe('Kling duration forwarding', () => {
  it('forwards arbitrary valid durations to Kling settings', async () => {
    for (const duration of [3, 4, 6, 7, 8, 10, 18, 30]) {
      const calls = [];
      const client = createKlingClient({
        config: {
          apiKey: 'test-key',
          baseUrl: 'https://example.test',
          model: 'kling-4.0',
          duration: 3,
          apiStyle: 'v2',
        },
        fetch: async (_url, options) => {
          calls.push(JSON.parse(options.body));
          return jsonResponse({ code: 0, data: { id: `task-${duration}`, status: 'submitted' } });
        },
      });
      const result = await client.createImageToVideo({
        startImage: 'abc123',
        prompt: 'slow dolly in',
        duration,
        resolution: '1080p',
      });
      assert.equal(result.duration, duration);
      assert.equal(calls[0].settings.duration, duration);
    }
  });

  it('uses the 3 second default when duration is omitted', async () => {
    const calls = [];
    const client = createKlingClient({
      config: {
        apiKey: 'test-key',
        baseUrl: 'https://example.test',
        model: 'kling-4.0',
        duration: 3,
        apiStyle: 'v2',
      },
      fetch: async (_url, options) => {
        calls.push(JSON.parse(options.body));
        return jsonResponse({ code: 0, data: { id: 'task-default', status: 'submitted' } });
      },
    });
    await client.createImageToVideo({
      startImage: 'abc123',
      prompt: 'slow dolly in',
      resolution: '1080p',
    });
    assert.equal(calls[0].settings.duration, 3);
  });
});

describe('moving twilight custom durations', () => {
  it('honors a custom duration on both pipeline stages', () => {
    assert.equal(selectStage1Settings({ resolution: '720p', duration: 7 }).duration, 7);
    assert.equal(selectStage1Settings({ resolution: '720p', duration: 7 }).model, 'kling-4.0-flash');
    assert.equal(selectStage4Settings({ resolution: '720p', duration: 7 }).duration, 7);
    assert.equal(selectStage1Settings({ resolution: '1080p', duration: 3 }).duration, 3);
    assert.equal(selectStage4Settings({ resolution: '1080p', duration: 3 }).duration, 3);
    assert.equal(selectStage1Settings({ resolution: '480p', duration: 12 }).duration, 12);
    assert.equal(selectStage4Settings({ resolution: '480p', duration: 12 }).duration, 12);
  });

  it('routes a 720p daytime move to kling-4.0 when duration exceeds flash max', () => {
    const stage1 = selectStage1Settings({ resolution: '720p', duration: 25 });
    assert.equal(stage1.model, 'kling-4.0');
    assert.equal(stage1.duration, 25);
    assert.equal(stage1.resolution, '720p');
  });
});

describe('duration HTTP validation', () => {
  let server;
  let port;
  let jpeg;

  before(async () => {
    jpeg = await sharp({
      create: { width: 32, height: 24, channels: 3, background: { r: 20, g: 40, b: 60 } },
    }).jpeg().toBuffer();
    const { app } = require('../server');
    server = http.createServer(app);
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    port = server.address().port;
  });

  after(async () => {
    await new Promise((resolve, reject) => server.close((error) => (error ? reject(error) : resolve())));
  });

  async function postVideo(fields) {
    const form = new FormData();
    form.append('image', new Blob([jpeg], { type: 'image/jpeg' }), 'start.jpg');
    for (const [key, value] of Object.entries(fields)) form.append(key, String(value));
    const response = await fetch(`http://127.0.0.1:${port}/api/generate-video`, {
      method: 'POST',
      body: form,
    });
    return { status: response.status, body: await response.json() };
  }

  it('rejects out-of-range and non-integer durations with 400', async () => {
    const tooLong = await postVideo({ duration: 31, model: 'kling-4.0', prompt: 'dolly' });
    assert.equal(tooLong.status, 400);
    assert.match(tooLong.body.error, /outside the kling-4.0 range of 3–30s/);

    const tooShort = await postVideo({ duration: 2, model: 'kling-4.0', prompt: 'dolly' });
    assert.equal(tooShort.status, 400);

    const fractional = await postVideo({ duration: '3.5', model: 'kling-4.0', prompt: 'dolly' });
    assert.equal(fractional.status, 400);
    assert.match(fractional.body.error, /integer/);

    const discrete = await postVideo({ duration: 7, model: 'kling-2.6', prompt: 'dolly' });
    assert.equal(discrete.status, 400);
    assert.match(discrete.body.error, /5 or 10s/);
  });

  it('lists duration caps on the catalog endpoint', async () => {
    const response = await fetch(`http://127.0.0.1:${port}/api/catalog`);
    const body = await response.json();
    assert.equal(response.status, 200);
    assert.equal(body.defaults.defaultDuration, 3);
    assert.equal(body.modelDurations['kling-4.0'].minDuration, 3);
    assert.equal(body.modelDurations['kling-4.0'].maxDuration, 30);
    assert.equal(body.modelDurations['kling-v3'].maxDuration, 15);
  });
});
