'use strict';

const { resolveEndFrameProvider } = require('./config');
const { matchSourceFrame } = require('./image');
const { GeminiError } = require('./providers/gemini');
const { KlingError } = require('./providers/kling');

class EndFrameError extends Error {
  constructor(message, details = {}) {
    super(message);
    this.name = 'EndFrameError';
    this.status = details.status || 502;
    this.code = details.code;
    this.model = details.model;
    this.requestId = details.requestId;
    this.body = details.body;
    this.provider = details.provider;
  }
}

function klingCredentialsPresent(klingConfig = {}) {
  return Boolean(klingConfig.apiKey || (klingConfig.accessKey && klingConfig.secretKey));
}

function assertProviderReady(provider, config) {
  if (provider === 'gemini' && !config.gemini?.apiKey) {
    throw new EndFrameError(
      'GEMINI_API_KEY is not configured. Set GEMINI_API_KEY or set END_FRAME_PROVIDER=kling.',
      { status: 500, provider: 'gemini' },
    );
  }
  if (provider === 'kling' && !klingCredentialsPresent(config.kling)) {
    throw new EndFrameError(
      'Kling credentials missing. Set KLING_API_KEY or KLING_ACCESS_KEY + KLING_SECRET_KEY, or configure GEMINI_API_KEY with END_FRAME_PROVIDER=auto.',
      { status: 500, provider: 'kling' },
    );
  }
}

async function downloadImage(url, fetchImpl) {
  if (!url) throw new EndFrameError('End-frame generation returned no image URL.');
  if (String(url).startsWith('data:')) {
    const comma = url.indexOf(',');
    const buffer = Buffer.from(url.slice(comma + 1), 'base64');
    return buffer;
  }
  const fetched = await fetchImpl(url);
  if (!fetched.ok) {
    throw new EndFrameError('Could not download generated end frame', { status: 502 });
  }
  return Buffer.from(await fetched.arrayBuffer());
}

function createEndFrameService(options = {}) {
  const config = options.config;
  const kling = options.kling;
  const gemini = options.gemini;
  const fetchImpl = options.fetch || globalThis.fetch;

  function activeProvider() {
    return resolveEndFrameProvider(config);
  }

  async function generate({ startImage, prompt, aspectRatio, width, height }) {
    const provider = activeProvider();
    assertProviderReady(provider, config);

    if (provider === 'gemini') {
      try {
        const edited = await gemini.editImage({
          imageBase64: startImage.base64 || startImage,
          mediaType: startImage.mediaType || 'image/jpeg',
          prompt,
          aspectRatio,
          width: width || startImage.width,
          height: height || startImage.height,
        });
        const matched = await matchSourceFrame(
          edited.buffer,
          width || startImage.width,
          height || startImage.height,
        );
        return {
          provider: 'gemini',
          model: edited.model,
          buffer: matched.buffer,
          base64: matched.base64,
          mediaType: matched.mediaType,
          imageUrl: matched.dataUri,
          taskId: null,
          aspectRatio: edited.aspectRatio,
        };
      } catch (error) {
        if (error instanceof GeminiError || error instanceof EndFrameError) throw error;
        throw new EndFrameError(error.message || 'Gemini end-frame generation failed', {
          status: error.status || 502,
          provider: 'gemini',
        });
      }
    }

    try {
      const created = await kling.createEndFrameImage({
        startImage: startImage.base64 || startImage,
        prompt,
        aspectRatio: aspectRatio || 'auto',
      });
      const finished = await kling.waitForImage(created.taskId);
      if (finished.status !== 'completed' || !finished.imageUrl) {
        throw new KlingError(finished.error || 'End-frame generation failed');
      }
      const buffer = await downloadImage(finished.imageUrl, fetchImpl);
      return {
        provider: 'kling',
        model: config.kling?.imageModel || 'kling-4.0',
        buffer,
        imageUrl: finished.imageUrl,
        taskId: created.taskId,
      };
    } catch (error) {
      if (error instanceof KlingError || error instanceof EndFrameError) throw error;
      throw new EndFrameError(error.message || 'Kling end-frame generation failed', {
        status: error.status || 502,
        provider: 'kling',
      });
    }
  }

  return { generate, activeProvider };
}

module.exports = {
  createEndFrameService,
  EndFrameError,
  klingCredentialsPresent,
  assertProviderReady,
};
