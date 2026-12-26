'use strict';

const { normalizeModel, normalizeResolution } = require('./config');

const NEGATIVE_PROMPT = [
  'warped walls',
  'bent vertical lines',
  'melting architecture',
  'morphing furniture',
  'fisheye distortion',
  'handheld shake',
  'jump cuts',
  'invented rooms',
  'changing floor plan',
  'flickering geometry',
].join(', ');

const CAMERA_CONTROL_MODELS = new Set(['kling-v1', 'kling-v1-5', 'kling-v3', 'kling-3.0']);

const MOVE_CONTROLS = {
  'dolly-forward': { type: 'simple', config: { zoom: 4 }, axis: 'zoom' },
  'dolly-backward': { type: 'simple', config: { zoom: -4 }, axis: 'zoom' },
  'dolly-left': { type: 'simple', config: { horizontal: -4 }, axis: 'horizontal' },
  'dolly-right': { type: 'simple', config: { horizontal: 4 }, axis: 'horizontal' },
  'crane-up': { type: 'simple', config: { vertical: 4 }, axis: 'vertical' },
  'crane-down': { type: 'simple', config: { vertical: -4 }, axis: 'vertical' },
  'ascending-dolly-push-in': { type: 'forward_up', axis: 'preset' },
  'pedestal-up': { type: 'simple', config: { vertical: 3 }, axis: 'vertical' },
  'tilt-up-ceiling': { type: 'simple', config: { tilt: 3 }, axis: 'tilt' },
  'pan-left': { type: 'simple', config: { pan: -4 }, axis: 'pan' },
  'pan-right': { type: 'simple', config: { pan: 4 }, axis: 'pan' },
  'aerial-drone-ascend': { type: 'simple', config: { vertical: 5 }, axis: 'vertical' },
  'aerial-drone-pullback': { type: 'down_back', axis: 'preset' },
  'window-reveal': { type: 'simple', config: { zoom: 3 }, axis: 'zoom' },
  'foreground-parallax-left': { type: 'simple', config: { horizontal: -3 }, axis: 'horizontal' },
  'foreground-parallax-right': { type: 'simple', config: { horizontal: 3 }, axis: 'horizontal' },
  'foreground-parallax': { type: 'simple', config: { horizontal: -3 }, axis: 'horizontal' },
  'slider-reveal-kitchen': { type: 'simple', config: { horizontal: 3 }, axis: 'horizontal' },
  'hero-arc-left': { type: 'left_turn_forward', axis: 'preset' },
  'hero-arc-right': { type: 'right_turn_forward', axis: 'preset' },
  'orbit-clockwise': null,
  'orbit-counter': null,
};

function legacyModelName(model) {
  const id = normalizeModel(model);
  if (id === 'kling-3.0' || model === 'kling-v3') return 'kling-v3';
  if (id === 'kling-2.6' || model === 'kling-v2-6') return 'kling-v2-6';
  if (model === 'kling-v1' || model === 'kling-v1-5') return model;
  return model;
}

function supportsCameraControl(model, { duration, resolution, mode, hasEndFrame } = {}) {
  if (hasEndFrame) return false;
  const raw = String(model || '');
  const id = normalizeModel(raw);
  const supported = CAMERA_CONTROL_MODELS.has(raw) || CAMERA_CONTROL_MODELS.has(id);
  if (!supported) return false;
  if (String(resolution || '').toLowerCase() === '4k') return false;
  if ((raw === 'kling-v1' || id === 'kling-v1') && Number(duration) !== 5) return false;
  if ((raw === 'kling-v1-5' || id === 'kling-v1-5') && String(mode || 'pro') !== 'pro') return false;
  return true;
}

function getMoveControl(movement) {
  if (!movement) return null;
  return Object.prototype.hasOwnProperty.call(MOVE_CONTROLS, movement)
    ? MOVE_CONTROLS[movement]
    : null;
}

function withNegativeCues(prompt) {
  const text = String(prompt || '').trim();
  if (/avoid:|do not warp|negative:/i.test(text)) return text;
  return `${text} Avoid: ${NEGATIVE_PROMPT}.`.trim();
}

function planCameraRequest(params = {}, config = {}) {
  const feature = params.feature || 'camera';
  const movement = params.movement;
  const requestedModel = params.model || config.model || 'kling-4.0';
  const duration = params.duration || config.duration || 5;
  const mode = params.mode || config.mode || 'pro';
  const resolution = normalizeResolution(
    params.resolution || config.resolution,
    mode,
    requestedModel,
    Boolean(params.endImage),
  );
  const controlMode = String(config.cameraControl || 'off').toLowerCase();
  const controlModel = config.cameraControlModel || 'kling-v3';
  const moveControl = feature === 'camera' ? getMoveControl(movement) : null;
  const hasEndFrame = Boolean(params.endImage);
  const selectedSupports = supportsCameraControl(requestedModel, {
    duration, resolution, mode, hasEndFrame,
  });

  let model = requestedModel;
  let useCameraControl = false;
  let reason = 'prompt-driven motion';

  if (feature !== 'camera') {
    reason = 'camera_control is only used for camera-move shots';
  } else if (hasEndFrame) {
    reason = 'camera_control is mutually exclusive with start+end frames';
  } else if (!moveControl) {
    reason = 'this move needs a multi-axis path, so it stays prompt-driven';
  } else if (controlMode === 'off') {
    reason = 'KLING_CAMERA_CONTROL=off';
  } else if (selectedSupports) {
    useCameraControl = true;
    reason = `structured camera_control on ${legacyModelName(requestedModel)}`;
  } else if (controlMode === 'auto' || controlMode === 'on') {
    const routedResolution = resolution === '4k' ? '1080p' : resolution;
    if (supportsCameraControl(controlModel, { duration, resolution: routedResolution, mode, hasEndFrame })) {
      model = controlModel;
      useCameraControl = true;
      reason = `selected model ${requestedModel} has no camera_control; routed to ${legacyModelName(controlModel)}`;
    } else {
      reason = `camera_control unavailable for ${requestedModel}`;
    }
  }

  return {
    feature,
    movement,
    requestedModel,
    model,
    duration,
    mode,
    resolution: useCameraControl && resolution === '4k' ? '1080p' : resolution,
    cameraControl: useCameraControl ? moveControl : null,
    negativePrompt: NEGATIVE_PROMPT,
    prompt: withNegativeCues(params.prompt),
    useCameraControl,
    motionMode: useCameraControl ? 'camera_control' : 'prompt',
    reason,
    apiStyle: useCameraControl ? 'legacy' : null,
  };
}

function listMoveMotionModes() {
  return Object.entries(MOVE_CONTROLS).map(([id, control]) => ({
    id,
    motionMode: control ? 'camera_control' : 'prompt',
    cameraControl: control,
  }));
}

module.exports = {
  NEGATIVE_PROMPT,
  MOVE_CONTROLS,
  CAMERA_CONTROL_MODELS,
  NEGATIVE_PROMPT_TEXT: NEGATIVE_PROMPT,
  legacyModelName,
  supportsCameraControl,
  getMoveControl,
  withNegativeCues,
  planCameraRequest,
  listMoveMotionModes,
};
