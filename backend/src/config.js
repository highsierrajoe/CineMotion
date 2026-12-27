'use strict';

function env(name, fallback = '') {
  const value = process.env[name];
  return value == null || value === '' ? fallback : value;
}

function envInt(name, fallback) {
  const parsed = Number.parseInt(env(name, String(fallback)), 10);
  return Number.isFinite(parsed) ? parsed : fallback;
}

const MODEL_ALIASES = {
  'kling-v2-6': 'kling-2.6',
  'kling-v2.6': 'kling-2.6',
  'kling-v3': 'kling-3.0',
  'kling-v3-omni': 'kling-3.0',
  'kling-2.6': 'kling-2.6',
  'kling-3.0': 'kling-3.0',
  'kling-3.0-turbo': 'kling-3.0-turbo',
  'kling-4.0': 'kling-4.0',
  'kling-4.0-flash': 'kling-4.0-flash',
  'kling-4.5-preview': 'kling-4.5-preview',
};

const MODEL_CAPS = {
  'kling-2.6': {
    durations: [5, 10],
    resolutions: ['720p', '1080p'],
    firstLast: true,
    firstLastResolution: '1080p',
    maxPrompt: 2500,
  },
  'kling-3.0': {
    durations: [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    resolutions: ['720p', '1080p', '4k'],
    firstLast: true,
    maxPrompt: 2500,
  },
  'kling-3.0-turbo': {
    durations: [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    resolutions: ['720p', '1080p'],
    firstLast: false,
    maxPrompt: 2500,
  },
  'kling-4.0': {
    durations: [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30],
    resolutions: ['720p', '1080p', '4k'],
    firstLast: true,
    maxPrompt: 4000,
  },
  'kling-4.0-flash': {
    durations: [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20],
    resolutions: ['720p'],
    firstLast: false,
    maxPrompt: 4000,
  },
  'kling-4.5-preview': {
    durations: [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45],
    resolutions: ['480p', '1080p'],
    firstLast: true,
    maxPrompt: 4000,
  },
};

function normalizeModel(model) {
  const raw = String(model || '').trim();
  return MODEL_ALIASES[raw] || raw || 'kling-4.0';
}

function getModelCaps(model) {
  const id = normalizeModel(model);
  return MODEL_CAPS[id] || MODEL_CAPS['kling-4.0'];
}

function normalizeDuration(duration, model) {
  const caps = getModelCaps(model);
  const requested = Number.parseInt(duration, 10);
  if (caps.durations.includes(requested)) return requested;
  if (requested >= 8 && caps.durations.includes(10)) return 10;
  if (caps.durations.includes(5)) return 5;
  return caps.durations[0];
}

const RESOLUTION_RANK = { '480p': 480, '720p': 720, '1080p': 1080, '4k': 2160 };

function resolutionsForModel(model) {
  return getModelCaps(model).resolutions.slice();
}

function closestResolution(requested, supported) {
  if (supported.includes(requested)) return requested;
  const target = RESOLUTION_RANK[requested] || 1080;
  return supported.slice().sort((a, b) => {
    const delta = Math.abs((RESOLUTION_RANK[a] || 0) - target) - Math.abs((RESOLUTION_RANK[b] || 0) - target);
    return delta !== 0 ? delta : (RESOLUTION_RANK[a] || 0) - (RESOLUTION_RANK[b] || 0);
  })[0];
}

function normalizeResolution(resolution, mode, model, hasEndFrame) {
  const caps = getModelCaps(model);
  let requested = String(resolution || '').toLowerCase();
  if (requested === '360p' || requested === '540p') {
    requested = caps.resolutions.includes('480p') ? '480p' : '720p';
  }
  if (!requested) {
    requested = String(mode || '').toLowerCase() === 'standard'
      ? (caps.resolutions.includes('480p') ? '480p' : '720p')
      : (caps.resolutions.includes('1080p') ? '1080p' : caps.resolutions[0]);
  }
  if (hasEndFrame && caps.firstLastResolution) {
    requested = caps.firstLastResolution;
  }
  return closestResolution(requested, caps.resolutions);
}

function normalizeMode(mode) {
  const value = String(mode || 'pro').toLowerCase();
  if (value === 'std' || value === 'standard') return 'standard';
  return 'pro';
}

function normalizeEndFrameProvider(value) {
  const raw = String(value || 'auto').trim().toLowerCase();
  if (raw === 'gemini' || raw === 'kling' || raw === 'auto') return raw;
  return 'auto';
}

function resolveEndFrameProvider(config = {}) {
  const setting = normalizeEndFrameProvider(config.endFrameProvider);
  const geminiKey = config.gemini?.apiKey || config.geminiApiKey || '';
  if (setting === 'gemini') return 'gemini';
  if (setting === 'kling') return 'kling';
  return geminiKey ? 'gemini' : 'kling';
}

function loadConfig() {
  const model = normalizeModel(env('KLING_MODEL', 'kling-4.0'));
  const geminiApiKey = env('GEMINI_API_KEY');
  const endFrameProvider = normalizeEndFrameProvider(env('END_FRAME_PROVIDER', 'auto'));
  const gemini = {
    apiKey: geminiApiKey,
    model: env('GEMINI_IMAGE_MODEL', 'gemini-nano-banana-2.1'),
    baseUrl: env('GEMINI_BASE_URL', 'https://generativelanguage.googleapis.com/v1').replace(/\/$/, ''),
    imageSize: env('GEMINI_IMAGE_SIZE', '2K'),
    timeoutMs: envInt('GEMINI_TIMEOUT_MS', 180000),
  };
  return {
    port: envInt('PORT', 3001),
    corsOrigin: env('CORS_ORIGIN', 'http://localhost:5173'),
    promptModel: env('ANTHROPIC_MODEL', 'claude-sonnet-5-6'),
    anthropicApiKey: env('ANTHROPIC_API_KEY'),
    anthropicVersion: env('ANTHROPIC_VERSION', '2023-06-01'),
    endFrameProvider,
    gemini,
    kling: {
      apiKey: env('KLING_API_KEY'),
      accessKey: env('KLING_ACCESS_KEY'),
      secretKey: env('KLING_SECRET_KEY'),
      baseUrl: env('KLING_BASE_URL', 'https://api-singapore.klingai.com').replace(/\/$/, ''),
      model,
      imageModel: env('KLING_IMAGE_MODEL', 'kling-4.0'),
      mode: normalizeMode(env('KLING_MODE', 'pro')),
      duration: normalizeDuration(env('KLING_DURATION', '5'), model),
      resolution: env('KLING_RESOLUTION', '1080p'),
      aspectRatio: env('KLING_ASPECT_RATIO', '16:9'),
      pollIntervalMs: envInt('KLING_POLL_INTERVAL_MS', 4000),
      pollTimeoutMs: envInt('KLING_POLL_TIMEOUT_MS', 12 * 60 * 1000),
      apiStyle: env('KLING_API_STYLE', 'auto'),
      cameraControl: env('KLING_CAMERA_CONTROL', 'off'),
      cameraControlModel: env('KLING_CAMERA_CONTROL_MODEL', 'kling-v3'),
    },
  };
}

module.exports = {
  MODEL_ALIASES,
  MODEL_CAPS,
  loadConfig,
  normalizeModel,
  getModelCaps,
  normalizeDuration,
  normalizeResolution,
  normalizeMode,
  resolutionsForModel,
  normalizeEndFrameProvider,
  resolveEndFrameProvider,
};
