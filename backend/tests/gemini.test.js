'use strict';

const { describe, it } = require('node:test');
const assert = require('node:assert/strict');
const {
  createGeminiClient,
  GeminiError,
  closestGeminiAspectRatio,
  extractInlineImage,
} = require('../src/providers/gemini');
const { loadConfig, resolveEndFrameProvider } = require('../src/config');
const { createEndFrameService, EndFrameError } = require('../src/endFrame');

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async text() { return JSON.stringify(body); },
    async json() { return body; },
  };
}

const TINY_PNG_BASE64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';

describe('Gemini image client', () => {
  it('sends a native generateContent image-edit request and parses inline image data', async () => {
    const calls = [];
    const client = createGeminiClient({
      config: {
        apiKey: 'gemini-test-key',
        model: 'gemini-nano-banana-2.1',
        baseUrl: 'https://generativelanguage.googleapis.com/v1',
        imageSize: '2K',
      },
      fetch: async (url, options) => {
        calls.push({ url, options, body: JSON.parse(options.body) });
        return jsonResponse({
          candidates: [{
            content: {
              parts: [
                { text: 'Edited the photo to twilight.' },
                { inlineData: { mimeType: 'image/png', data: TINY_PNG_BASE64 } },
              ],
            },
          }],
        });
      },
    });

    const result = await client.editImage({
      imageBase64: 'abc123',
      mediaType: 'image/jpeg',
      prompt: 'Convert to twilight',
      width: 1920,
      height: 1080,
    });

    assert.equal(calls[0].url, 'https://generativelanguage.googleapis.com/v1/models/gemini-nano-banana-2.1:generateContent');
    assert.equal(calls[0].options.headers['x-goog-api-key'], 'gemini-test-key');
    assert.equal(calls[0].body.contents[0].parts[1].inlineData.data, 'abc123');
    assert.equal(calls[0].body.generationConfig.imageConfig.aspectRatio, '16:9');
    assert.equal(calls[0].body.generationConfig.imageConfig.imageSize, '2K');
    assert.match(calls[0].body.contents[0].parts[0].text, /architecture/);
    assert.equal(result.base64, TINY_PNG_BASE64);
    assert.equal(result.mediaType, 'image/png');
    assert.ok(result.buffer.length > 0);
  });

  it('parses snake_case inline_data responses', () => {
    const image = extractInlineImage({
      candidates: [{
        content: {
          parts: [{ inline_data: { mime_type: 'image/jpeg', data: 'xyz' } }],
        },
      }],
    });
    assert.equal(image.base64, 'xyz');
    assert.equal(image.mediaType, 'image/jpeg');
  });

  it('maps source dimensions to the closest Gemini aspect ratio', () => {
    assert.equal(closestGeminiAspectRatio(1920, 1080), '16:9');
    assert.equal(closestGeminiAspectRatio(1200, 800), '3:2');
    assert.equal(closestGeminiAspectRatio(800, 1000), '4:5');
    assert.equal(closestGeminiAspectRatio(1000, 1000, 'auto'), '1:1');
  });

  it('surfaces invalid key, billing, and quota errors', async () => {
    const cases = [
      [{ error: { message: 'API key not valid. Please pass a valid API key.', status: 'INVALID_ARGUMENT' } }, 400, /API key is invalid/],
      [{ error: { message: 'Billing has not been enabled for this project.', status: 'PERMISSION_DENIED' } }, 403, /billing or permission/],
      [{ error: { message: 'Quota exceeded for quota metric.', status: 'RESOURCE_EXHAUSTED' } }, 429, /quota or rate limit/],
    ];

    for (const [body, status, pattern] of cases) {
      const client = createGeminiClient({
        config: { apiKey: 'bad', model: 'gemini-nano-banana-2.1', baseUrl: 'https://example.test' },
        fetch: async () => jsonResponse(body, status),
      });
      await assert.rejects(
        () => client.editImage({ imageBase64: 'abc', prompt: 'night' }),
        (error) => error instanceof GeminiError && pattern.test(error.message),
      );
    }
  });

  it('requires GEMINI_API_KEY', async () => {
    const client = createGeminiClient({ config: { apiKey: '', model: 'gemini-nano-banana-2.1' } });
    await assert.rejects(
      () => client.editImage({ imageBase64: 'abc', prompt: 'night' }),
      (error) => error instanceof GeminiError && /GEMINI_API_KEY is not configured/.test(error.message),
    );
  });
});

describe('end-frame provider selection', () => {
  it('defaults END_FRAME_PROVIDER to auto and GEMINI_IMAGE_MODEL to Nano Banana 2.1', () => {
    const previousProvider = process.env.END_FRAME_PROVIDER;
    const previousModel = process.env.GEMINI_IMAGE_MODEL;
    delete process.env.END_FRAME_PROVIDER;
    delete process.env.GEMINI_IMAGE_MODEL;
    try {
      const config = loadConfig();
      assert.equal(config.endFrameProvider, 'auto');
      assert.equal(config.gemini.model, 'gemini-nano-banana-2.1');
    } finally {
      if (previousProvider == null) delete process.env.END_FRAME_PROVIDER;
      else process.env.END_FRAME_PROVIDER = previousProvider;
      if (previousModel == null) delete process.env.GEMINI_IMAGE_MODEL;
      else process.env.GEMINI_IMAGE_MODEL = previousModel;
    }
  });

  it('uses Gemini in auto mode when GEMINI_API_KEY is set, otherwise Kling', () => {
    assert.equal(resolveEndFrameProvider({ endFrameProvider: 'auto', gemini: { apiKey: 'g-key' } }), 'gemini');
    assert.equal(resolveEndFrameProvider({ endFrameProvider: 'auto', gemini: { apiKey: '' } }), 'kling');
    assert.equal(resolveEndFrameProvider({ endFrameProvider: 'gemini', gemini: { apiKey: '' } }), 'gemini');
    assert.equal(resolveEndFrameProvider({ endFrameProvider: 'kling', gemini: { apiKey: 'g-key' } }), 'kling');
  });

  it('returns a clear error when gemini is selected without a key', async () => {
    const service = createEndFrameService({
      config: {
        endFrameProvider: 'gemini',
        gemini: { apiKey: '' },
        kling: { apiKey: 'kling-key' },
      },
      gemini: { editImage: async () => { throw new Error('should not run'); } },
      kling: { createEndFrameImage: async () => { throw new Error('should not run'); } },
    });
    await assert.rejects(
      () => service.generate({ startImage: { base64: 'abc' }, prompt: 'night' }),
      (error) => error instanceof EndFrameError && /GEMINI_API_KEY is not configured/.test(error.message),
    );
  });

  it('returns a clear error when kling is selected without credentials', async () => {
    const service = createEndFrameService({
      config: {
        endFrameProvider: 'kling',
        gemini: { apiKey: 'g-key' },
        kling: { apiKey: '', accessKey: '', secretKey: '' },
      },
      gemini: { editImage: async () => { throw new Error('should not run'); } },
      kling: { createEndFrameImage: async () => { throw new Error('should not run'); } },
    });
    await assert.rejects(
      () => service.generate({ startImage: { base64: 'abc' }, prompt: 'night' }),
      (error) => error instanceof EndFrameError && /Kling credentials missing/.test(error.message),
    );
  });

  it('uses Gemini for end-frame generation and returns a JPEG buffer Kling can consume', async () => {
    const sharp = require('sharp');
    const source = await sharp({
      create: { width: 320, height: 180, channels: 3, background: { r: 40, g: 80, b: 120 } },
    }).jpeg().toBuffer();
    const edited = await sharp({
      create: { width: 640, height: 360, channels: 3, background: { r: 10, g: 16, b: 40 } },
    }).png().toBuffer();

    const service = createEndFrameService({
      config: {
        endFrameProvider: 'auto',
        gemini: { apiKey: 'g-key', model: 'gemini-nano-banana-2.1' },
        kling: { apiKey: 'kling-key' },
      },
      gemini: {
        editImage: async (params) => {
          assert.equal(params.imageBase64, source.toString('base64'));
          assert.equal(params.width, 320);
          assert.equal(params.height, 180);
          return {
            buffer: edited,
            model: 'gemini-nano-banana-2.1',
            aspectRatio: '16:9',
          };
        },
      },
      kling: { createEndFrameImage: async () => { throw new Error('kling should not run'); } },
    });

    const result = await service.generate({
      startImage: {
        base64: source.toString('base64'),
        mediaType: 'image/jpeg',
        width: 320,
        height: 180,
      },
      prompt: 'twilight',
      aspectRatio: '16:9',
    });

    assert.equal(result.provider, 'gemini');
    assert.equal(result.model, 'gemini-nano-banana-2.1');
    assert.match(result.imageUrl, /^data:image\/jpeg;base64,/);
    const metadata = await sharp(result.buffer).metadata();
    assert.equal(metadata.format, 'jpeg');
    assert.equal(metadata.width, 320);
    assert.equal(metadata.height, 180);
  });

  it('falls back to Kling in auto mode when Gemini is not configured', async () => {
    const calls = [];
    const jpeg = Buffer.from(
      '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=',
      'base64',
    );
    const service = createEndFrameService({
      config: {
        endFrameProvider: 'auto',
        gemini: { apiKey: '' },
        kling: { apiKey: 'kling-key', imageModel: 'kling-4.0' },
      },
      gemini: { editImage: async () => { throw new Error('gemini should not run'); } },
      kling: {
        createEndFrameImage: async (params) => {
          calls.push(params);
          return { taskId: 'img-1' };
        },
        waitForImage: async () => ({ status: 'completed', imageUrl: 'https://cdn.example/end.jpg' }),
      },
      fetch: async () => ({
        ok: true,
        async arrayBuffer() { return jpeg; },
      }),
    });

    const result = await service.generate({
      startImage: { base64: 'start-bytes' },
      prompt: 'twilight',
      aspectRatio: '16:9',
    });
    assert.equal(result.provider, 'kling');
    assert.equal(result.imageUrl, 'https://cdn.example/end.jpg');
    assert.equal(result.taskId, 'img-1');
    assert.equal(calls[0].startImage, 'start-bytes');
  });
});
