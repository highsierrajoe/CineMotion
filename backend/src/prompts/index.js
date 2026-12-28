'use strict';

const { listCameraMoves, buildCameraPrompt, getCameraMove } = require('./cameraMoves');
const { NEGATIVE_PROMPT, withNegativeCues, listMoveMotionModes } = require('../cameraControl');
const {
  listTransitions,
  buildTransitionPrompt,
  buildMovingTransitionPrompt,
  buildEndFramePrompt,
  SEASON_PAIRS,
} = require('./transitions');
const { listTimelapses, buildTimelapsePrompt, TIMELAPSE_ID } = require('./timelapse');
const { TIMELAPSE_MOTIONS } = require('../movingTwilight');

function buildPromptForRequest(body = {}) {
  const feature = body.feature || 'camera';
  const duration = Number.parseInt(body.duration, 10) || 3;
  if (feature === 'transition') {
    return buildTransitionPrompt({
      transition: body.transition || body.movement,
      duration,
      seasonPair: body.seasonPair,
      customPrompt: body.customPrompt || body.prompt,
      hasEndFrame: Boolean(body.hasEndFrame),
    });
  }
  if (feature === 'timelapse' || body.movement === TIMELAPSE_ID || body.transition === 'interior-shadow') {
    const custom = String(body.customPrompt || '').trim();
    const prompt = buildTimelapsePrompt({ duration });
    return custom ? `${prompt} ${custom}` : prompt;
  }
  return withNegativeCues(buildCameraPrompt({
    movement: body.movement,
    duration,
    extra: body.extra,
  }));
}

function catalog() {
  return {
    cameraMoves: listCameraMoves(),
    cameraMotionModes: listMoveMotionModes(),
    negativePrompt: NEGATIVE_PROMPT,
    transitions: listTransitions(),
    seasonPairs: SEASON_PAIRS,
    timelapses: listTimelapses(),
    timelapseMotions: TIMELAPSE_MOTIONS,
  };
}

function claudeInstruction({ feature, movement, duration, transition, seasonPair }) {
  const template = buildPromptForRequest({
    feature,
    movement,
    duration,
    transition,
    seasonPair,
  });
  return `Analyze this real estate photo and write a detailed Kling image-to-video prompt.

Feature: ${feature || 'camera'}
Template intent:
${template}

Rules:
- Describe visible architecture, materials, and light in this specific photo.
- Keep geometry stable. Do not invent extra rooms.
- Stay under 2200 characters.
- Return ONLY the prompt text, no preamble.`;
}

module.exports = {
  listCameraMoves,
  buildCameraPrompt,
  getCameraMove,
  listTransitions,
  buildTransitionPrompt,
  buildMovingTransitionPrompt,
  buildEndFramePrompt,
  SEASON_PAIRS,
  listTimelapses,
  buildTimelapsePrompt,
  TIMELAPSE_ID,
  TIMELAPSE_MOTIONS,
  buildPromptForRequest,
  catalog,
  claudeInstruction,
  NEGATIVE_PROMPT,
};
