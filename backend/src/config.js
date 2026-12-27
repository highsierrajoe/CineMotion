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

const DEFAULT_DURATION = 3;

function integerRange(min, max) {
  const values = [];
  for (let value = min; value <= max; value += 1) values.push(value);
  return values;
}

const MODEL_CAPS = {
  // Kling 2.6 image-to-video accepts only 5s or 10s.
  'kling-2.6': {
    minDuration: 5,
    maxDuration: 10,
    durations: [5, 10],
    resolutions: ['720p', '1080p'],
    firstLast: true,
    firstLastResolution: '1080p',
    maxPrompt: 2500,
  },
  // Kling 3.0 / 3.0 Omni / 3.0 Turbo: any integer 3–15s.
  'kling-3.0': {
    minDuration: 3,
    maxDuration: 15,
    durations: integerRange(3, 15),
    resolutions: ['720p', '1080p', '4k'],
    firstLast: true,
    maxPrompt: 2500,
  },
  'kling-3.0-turbo': {
    minDuration: 3,
    maxDuration: 15,
    durations: integerRange(3, 15),
    resolutions: ['720p', '1080p'],
    firstLast: false,
    maxPrompt: 2500,
  },
  // Kling 4.0: any integer 3–30s.
  'kling-4.0': {
    minDuration: 3,
    maxDuration: 30,
    durations: integerRange(3, 30),
    resolutions: ['720p', '1080p', '4k'],
    firstLast: true,
    maxPrompt: 4000,
  },
  // Kling 4.0 Flash: any integer 3–20s.
  'kling-4.0-flash': {
    minDuration: 3,
    maxDuration: 20,
    durations: integerRange(3, 20),
    resolutions: ['720p'],
    firstLast: false,
    maxPrompt: 4000,
  },
  // Kling 4.5 Preview: any integer 3–45s.
  'kling-4.5-preview': {
    minDuration: 3,
    maxDuration: 45,
    durations: integerRange(3, 45),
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

function getDurationBounds(model) {
  const caps = getModelCaps(model);
  const min = caps.minDuration ?? caps.durations[0];
  const max = caps.maxDuration ?? caps.durations[caps.durations.length - 1];
  const allowed = caps.durations.slice();
  const defaultDuration = allowed.includes(DEFAULT_DURATION) ? DEFAULT_DURATION : min;
  const continuous = allowed.length === (max - min + 1);
  return { min, max, defaultDuration, allowed, continuous };
}

function durationLabel(model) {
  const bounds = getDurationBounds(model);
  if (!bounds.continuous) return `${bounds.allowed.join(' or ')}s`;
  return `${bounds.min}–${bounds.max}s`;
}

function parseIntegerDuration(value) {
  if (value == null || value === '') return null;
  if (typeof value === 'number') {
    return Number.isInteger(value) ? value : Number.NaN;
  }
  const text = String(value).trim();
  if (!/^-?\d+$/.test(text)) return Number.NaN;
  return Number.parseInt(text, 10);
}

function isAllowedDuration(duration, model) {
  return getDurationBounds(model).allowed.includes(duration);
}

function clampDuration(duration, model) {
  const bounds = getDurationBounds(model);
  const requested = parseIntegerDuration(duration);
  if (requested == null || !Number.isFinite(requested)) return bounds.defaultDuration;
  if (bounds.allowed.includes(requested)) return requested;
  return bounds.allowed.reduce((best, value) => (
    Math.abs(value - requested) < Math.abs(best - requested) ? value : best
  ), bounds.allowed[0]);
}

function normalizeDuration(duration, model) {
  return clampDuration(duration, model);
}

function validateDuration(duration, model, fallback) {
  const bounds = getDurationBounds(model);
  if (duration == null || duration === '') {
    const resolved = fallback == null || fallback === ''
      ? bounds.defaultDuration
      : clampDuration(fallback, model);
    return { ok: true, duration: resolved, bounds };
  }
  const requested = parseIntegerDuration(duration);
  if (!Number.isInteger(requested)) {
    return {
      ok: false,
      error: `duration must be an integer number of seconds (${durationLabel(model)} for ${normalizeModel(model)}).`,
      bounds,
    };
  }
  if (!bounds.allowed.includes(requested)) {
    return {
      ok: false,
      error: `duration ${requested}s is outside the ${normalizeModel(model)} range of ${durationLabel(model)}.`,
      bounds,
    };
  }
  return { ok: true, duration: requested, bounds };
}

function modelDurationCaps() {
  return Object.fromEntries(Object.keys(MODEL_CAPS).map((id) => {
    const bounds = getDurationBounds(id);
    return [id, {
      minDuration: bounds.min,
      maxDuration: bounds.max,
      defaultDuration: bounds.defaultDuration,
      allowedDurations: bounds.allowed,
      continuous: bounds.continuous,
      label: durationLabel(id),
    }];
  }));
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
      duration: normalizeDuration(env('KLING_DURATION', String(DEFAULT_DURATION)), model),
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
  DEFAULT_DURATION,
  MODEL_ALIASES,
  MODEL_CAPS,
  loadConfig,
  normalizeModel,
  getModelCaps,
  getDurationBounds,
  durationLabel,
  parseIntegerDuration,
  isAllowedDuration,
  clampDuration,
  normalizeDuration,
  validateDuration,
  modelDurationCaps,
  normalizeResolution,
  normalizeMode,
  resolutionsForModel,
  normalizeEndFrameProvider,
  resolveEndFrameProvider,
};
