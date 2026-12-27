'use strict';

const { stripDataUri } = require('../image');

const GEMINI_ASPECT_RATIOS = [
  ['1:1', 1],
  ['5:4', 5 / 4],
  ['4:3', 4 / 3],
  ['3:2', 3 / 2],
  ['16:9', 16 / 9],
  ['21:9', 21 / 9],
  ['4:1', 4],
  ['8:1', 8],
  ['4:5', 4 / 5],
  ['3:4', 3 / 4],
  ['2:3', 2 / 3],
  ['9:16', 9 / 16],
  ['1:4', 1 / 4],
  ['1:8', 1 / 8],
];

class GeminiError extends Error {
  constructor(message, details = {}) {
    super(message);
    this.name = 'GeminiError';
    this.status = details.status || 502;
    this.code = details.code;
    this.model = details.model;
    this.requestId = details.requestId;
    this.body = details.body;
  }
}

function closestGeminiAspectRatio(width, height, requested) {
  const explicit = String(requested || '').trim();
  if (explicit && explicit.toLowerCase() !== 'auto') {
    const match = GEMINI_ASPECT_RATIOS.find(([label]) => label === explicit);
    if (match) return match[0];
  }
  const w = Number(width);
  const h = Number(height);
  if (!Number.isFinite(w) || !Number.isFinite(h) || w <= 0 || h <= 0) {
    return '16:9';
  }
  const ratio = w / h;
  return GEMINI_ASPECT_RATIOS.slice().sort((a, b) => Math.abs(a[1] - ratio) - Math.abs(b[1] - ratio))[0][0];
}

function supportsImageSize(model) {
  return !/^gemini-2\.5-flash-image$/i.test(String(model || ''));
}

function fidelityPrompt(prompt) {
  return [
    'Edit this real-estate photograph in place.',
    'Keep the same camera position, lens, framing, architecture, materials, landscaping, and object placement.',
    'Do not crop, reframe, restyle the building, or change the viewpoint.',
    String(prompt || '').trim(),
    'Return only the edited photograph.',
  ].filter(Boolean).join(' ');
}

function geminiErrorMessage(status, payload, model) {
  const apiMessage = payload?.error?.message || payload?.message || '';
  const apiStatus = payload?.error?.status || payload?.status || '';
  const combined = `${apiMessage} ${apiStatus}`.toLowerCase();
  if (status === 401 || /api key not valid|invalid api key|unauthenticated|api_key_invalid/.test(combined)) {
    return `Gemini API key is invalid. Check GEMINI_API_KEY. ${apiMessage}`.trim();
  }
  if (status === 403 || /permission|billing|not enabled|forbidden/.test(combined)) {
    return `Gemini billing or permission error. Enable the Gemini API and billing for this key. ${apiMessage}`.trim();
  }
  if (status === 429 || /quota|rate limit|resource_exhausted/.test(combined)) {
    return `Gemini quota or rate limit exceeded. ${apiMessage}`.trim();
  }
  if (status === 404 || /not found|not supported/.test(combined)) {
    return `Gemini image model "${model}" was not found or is unavailable. Set GEMINI_IMAGE_MODEL to a current Nano Banana model. ${apiMessage}`.trim();
  }
  return apiMessage || `Gemini image edit failed (${status})`;
}

function extractInlineImage(payload) {
  const candidates = payload?.candidates || [];
  for (const candidate of candidates) {
    const parts = candidate?.content?.parts || [];
    for (let index = parts.length - 1; index >= 0; index -= 1) {
      const part = parts[index] || {};
      if (part.thought) continue;
      const inline = part.inlineData || part.inline_data;
      const data = inline?.data;
      if (data) {
        return {
          base64: stripDataUri(data),
          mediaType: inline.mimeType || inline.mime_type || 'image/png',
        };
      }
    }
  }
  return null;
}

function createGeminiClient(options = {}) {
  const fetchImpl = options.fetch || globalThis.fetch;
  const config = options.config || {};
  const apiKey = config.apiKey || '';
  const model = config.model || 'gemini-nano-banana-2.1';
  const baseUrl = String(config.baseUrl || 'https://generativelanguage.googleapis.com/v1').replace(/\/$/, '');
  const timeoutMs = config.timeoutMs || 180000;

  async function editImage({ imageBase64, mediaType = 'image/jpeg', prompt, aspectRatio, width, height }) {
    if (!apiKey) {
      throw new GeminiError('GEMINI_API_KEY is not configured. Set GEMINI_API_KEY or set END_FRAME_PROVIDER=kling.', {
        status: 500,
        model,
      });
    }
    if (!imageBase64) {
      throw new GeminiError('A source image is required for Gemini end-frame editing.', { status: 400, model });
    }

    const resolvedRatio = closestGeminiAspectRatio(width, height, aspectRatio);
    const imageConfig = { aspectRatio: resolvedRatio };
    if (supportsImageSize(model) && config.imageSize) {
      imageConfig.imageSize = config.imageSize;
    }

    const body = {
      contents: [
        {
          role: 'user',
          parts: [
            { text: fidelityPrompt(prompt) },
            {
              inlineData: {
                mimeType: mediaType || 'image/jpeg',
                data: stripDataUri(imageBase64),
              },
            },
          ],
        },
      ],
      generationConfig: {
        responseModalities: ['TEXT', 'IMAGE'],
        imageConfig,
      },
    };

    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
    let response;
    try {
      response = await fetchImpl(`${baseUrl}/models/${encodeURIComponent(model)}:generateContent`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'x-goog-api-key': apiKey,
        },
        body: JSON.stringify(body),
        signal: controller ? controller.signal : undefined,
      });
    } catch (error) {
      if (error?.name === 'AbortError') {
        throw new GeminiError(`Timed out waiting for Gemini image model ${model}.`, { status: 504, model });
      }
      throw new GeminiError(`Gemini request failed: ${error.message}`, { status: 502, model });
    } finally {
      if (timer) clearTimeout(timer);
    }

    const text = await response.text();
    let payload = {};
    try {
      payload = text ? JSON.parse(text) : {};
    } catch (error) {
      throw new GeminiError(`Gemini returned non-JSON (${response.status}): ${text.slice(0, 240)}`, {
        status: response.status >= 400 ? response.status : 502,
        model,
        body: text,
      });
    }

    if (!response.ok || payload.error) {
      const status = response.status >= 400 ? response.status : (payload.error?.code || 502);
      throw new GeminiError(geminiErrorMessage(status, payload, model), {
        status: status >= 400 && status < 600 ? status : 502,
        code: payload.error?.status || payload.error?.code,
        model,
        body: payload,
      });
    }

    const blockReason = payload?.promptFeedback?.blockReason || payload?.promptFeedback?.block_reason;
    if (blockReason) {
      throw new GeminiError(`Gemini blocked the end-frame edit (${blockReason}).`, {
        status: 422,
        code: blockReason,
        model,
        body: payload,
      });
    }

    const image = extractInlineImage(payload);
    if (!image) {
      const finishReason = payload?.candidates?.[0]?.finishReason || payload?.candidates?.[0]?.finish_reason;
      throw new GeminiError(
        finishReason
          ? `Gemini returned no edited image (${finishReason}).`
          : 'Gemini returned no edited image.',
        { status: 502, model, body: payload },
      );
    }

    return {
      buffer: Buffer.from(image.base64, 'base64'),
      base64: image.base64,
      mediaType: image.mediaType,
      model,
      aspectRatio: resolvedRatio,
      raw: payload,
    };
  }

  return { editImage, model };
}

module.exports = {
  createGeminiClient,
  GeminiError,
  closestGeminiAspectRatio,
  fidelityPrompt,
  extractInlineImage,
  geminiErrorMessage,
  GEMINI_ASPECT_RATIOS,
};
