'use strict';

const { getCameraMove, STABILITY } = require('./cameraMoves');

const GEOMETRY = 'Keep camera position, framing, architecture, and object placement locked. Only the requested scene change occurs. No warping, morphing faces of walls, or camera drift.';
const MOVING_GEOMETRY = 'Keep architecture, walls, verticals, and proportions solid and realistic with no warping or melting. Only the requested scene change occurs while the camera continues its move.';
const MOVING_INTERPOLATION = 'Begin exactly on the provided start frame and smoothly glide the camera continuously all the way to the provided end frame across the full duration, with no sudden jump or snap at the end.';

const SEASON_PAIRS = [
  { id: 'summer-autumn', name: 'Summer to Autumn', from: 'summer', to: 'autumn' },
  { id: 'autumn-winter', name: 'Autumn to Winter', from: 'autumn', to: 'winter' },
  { id: 'winter-spring', name: 'Winter to Spring', from: 'winter', to: 'spring' },
  { id: 'spring-summer', name: 'Spring to Summer', from: 'spring', to: 'summer' },
  { id: 'summer-winter', name: 'Summer to Winter', from: 'summer', to: 'winter' },
  { id: 'winter-summer', name: 'Winter to Summer', from: 'winter', to: 'summer' },
];

const TRANSITIONS = [
  {
    id: 'day-to-night',
    name: 'Day to Night',
    description: 'Daylight or golden hour to twilight with lights on',
    needsEndFrame: false,
    prompt: `Photorealistic day-to-night transition of this property. Start in the existing daylight or golden hour. Sky gradually deepens through sunset into twilight and blue hour. Warm interior lights turn on in windows. Exterior sconces, path lights, and landscape lighting illuminate naturally. Shadows lengthen then soften into evening. Materials, architecture, and landscaping stay identical. ${GEOMETRY}`,
    endFramePrompt: `Same camera angle and architecture as the reference photo, transformed to twilight / blue hour. Deep blue sky, warm glowing interior window lights, exterior and landscape lighting on, realistic evening exposure. Keep the house, landscaping, and composition identical.`,
  },
  {
    id: 'virtual-staging',
    name: 'Virtual Staging',
    description: 'Empty room becomes a staged luxury interior',
    needsEndFrame: false,
    prompt: `Photorealistic virtual staging transition. The empty or sparsely furnished room smoothly fills with tasteful luxury furniture, rugs, lighting, and decor that fit the architecture. Pieces appear naturally in correct perspective and scale. Walls, windows, flooring, and ceiling stay unchanged. ${GEOMETRY}`,
    endFramePrompt: `Same empty room, same camera angle, now tastefully staged as a luxury interior. Add appropriately scaled sofa, chairs, rug, lighting, and decor. Keep architecture, windows, flooring, and camera position identical.`,
  },
  {
    id: 'pond-fill',
    name: 'Dry Pond Filling with Water',
    description: 'Dry basin fills with clear rippling water',
    needsEndFrame: false,
    prompt: `Photorealistic transition of a dry pond or basin naturally filling with clear water. Water rises gradually from the low point, covering the basin floor, then settles with gentle ripples and realistic reflections of sky and landscaping. Stone, liner, plants, and surrounding hardscape stay stable. ${GEOMETRY}`,
    endFramePrompt: `Same pond or basin, same camera angle, now filled with clear water and gentle ripples. Realistic reflections. Keep surrounding stone, plants, and architecture identical.`,
  },
  {
    id: 'seasons',
    name: 'Seasons Changing',
    description: 'Selectable seasonal shift of landscape and light',
    needsEndFrame: false,
    prompt: `Photorealistic seasonal transition of this property. Landscape, foliage, lawn, and sky lighting gradually shift to the target season while the house architecture remains identical. Trees change leaves or snow accumulates naturally. ${GEOMETRY}`,
    endFramePrompt: `Same property and camera angle in the target season. Update foliage, lawn, sky, and seasonal light only. Keep the house architecture identical.`,
  },
  {
    id: 'interior-shadow',
    name: 'Interior Shadow / Sunbeam Timelapse',
    description: 'Warm afternoon sunlight and architectural shadows shift across the room',
    needsEndFrame: false,
    prompt: `Photorealistic interior sunbeam timelapse of this home. Warm afternoon sunlight and architectural shadows slowly travel across floors, walls, furniture, and millwork. Light intensity and color temperature shift gently as the sun moves. Room geometry, furniture, decor, artwork, and architecture remain completely stable and locked. No camera move, no warping, no morphing, no flickering objects. ${GEOMETRY}`,
    endFramePrompt: `Same camera angle, room, furniture, and geometry as the reference photo. Shift the lighting to later afternoon: realistic warm sunlight and architectural shadows have moved across the floors, walls, and furniture. Keep every object, millwork line, and camera position locked. Do not add, remove, or restyle furniture.`,
  },
  {
    id: 'weather-sky',
    name: 'Weather / Sky Shift',
    description: 'Golden-hour, clear-sky, or crisp weather shift with identical structure',
    needsEndFrame: false,
    prompt: `Photorealistic weather and sky transition of this property. The sky and atmosphere shift toward dramatic golden hour, a clear blue sky, or crisp weather while the house, landscaping, and hardscape stay identical. Clouds, sunlight, and reflections change naturally. Architecture remains locked. ${GEOMETRY}`,
    endFramePrompt: `Same camera angle and property structure as the reference photo. Shift the sky and weather to dramatic golden hour, a clear blue sky, or crisp weather. Keep the house, landscaping, hardscape, and composition identical. Change only sky, atmosphere, sunlight, and natural reflections.`,
  },
  {
    id: 'custom',
    name: 'Custom Before / After',
    description: 'Interpolate between a provided before frame and after frame',
    needsEndFrame: true,
    prompt: `Seamless photorealistic transition from the start frame to the end frame. Interpolate lighting, staging, water, season, or other visible differences smoothly. Keep camera path locked unless the two frames clearly show a camera move. Architecture remains stable. ${GEOMETRY}`,
    endFramePrompt: '',
  },
];

const TRANSITION_BY_ID = Object.fromEntries(TRANSITIONS.map((item) => [item.id, item]));
const SEASON_BY_ID = Object.fromEntries(SEASON_PAIRS.map((item) => [item.id, item]));
const SEASON_ALIASES = {
  'summer-to-autumn': 'summer-autumn',
  'autumn-to-winter': 'autumn-winter',
  'winter-to-spring': 'winter-spring',
  'spring-to-summer': 'spring-summer',
  'summer-to-winter': 'summer-winter',
  'winter-to-summer': 'winter-summer',
};

function getTransition(id) {
  return TRANSITION_BY_ID[id] || TRANSITION_BY_ID.custom;
}

function normalizeSeasonPair(seasonPair) {
  const raw = String(seasonPair || '').trim().toLowerCase();
  if (!raw) return 'summer-autumn';
  return SEASON_ALIASES[raw] || (SEASON_BY_ID[raw] ? raw : 'summer-autumn');
}

function seasonPhrase(seasonPair) {
  const pair = SEASON_BY_ID[normalizeSeasonPair(seasonPair)] || SEASON_BY_ID['summer-autumn'];
  return `Shift from ${pair.from} to ${pair.to}.`;
}

function stripStaticCameraLanguage(text) {
  return String(text || '')
    .replace(GEOMETRY, '')
    .replace(/Keep camera path locked unless the two frames clearly show a camera move\.\s*/gi, '')
    .replace(/No camera move,\s*/gi, 'No ')
    .replace(/remain completely stable and locked/gi, 'remain completely stable')
    .replace(/Architecture remains locked\./gi, 'Architecture remains stable.')
    .replace(/\s+/g, ' ')
    .trim();
}

function cameraMotionDescription(timelapseMotion) {
  const raw = String(timelapseMotion || '').trim().toLowerCase();
  const movement = raw === 'orbit-left' ? 'orbit-counter' : raw;
  const move = getCameraMove(movement);
  const motion = String(move.prompt || '').replace(STABILITY, '').replace(/\s+/g, ' ').trim();
  return `Continuous smooth camera motion matching ${move.name}: ${motion}`.trim();
}

function buildTransitionPrompt({
  transition = 'day-to-night',
  duration = 3,
  seasonPair = 'summer-autumn',
  customPrompt = '',
  hasEndFrame = false,
} = {}) {
  const item = getTransition(transition);
  let prompt = item.prompt;
  if (item.id === 'seasons') {
    prompt = `${prompt} ${seasonPhrase(seasonPair)}`;
  }
  if (item.id === 'custom' && customPrompt) {
    prompt = `${customPrompt.trim()} ${GEOMETRY}`;
  } else if (item.id !== 'custom' && customPrompt) {
    prompt = `${prompt} ${String(customPrompt).trim()}`;
  }
  if (hasEndFrame) {
    prompt = `${prompt} Begin exactly on the provided start frame and finish exactly on the provided end frame.`;
  }
  return `${prompt} Duration ${duration} seconds.`.trim();
}

function buildMovingTransitionPrompt({
  transition = 'day-to-night',
  timelapseMotion = 'dolly-forward',
  duration = 3,
  seasonPair = 'summer-autumn',
  customPrompt = '',
} = {}) {
  const item = getTransition(transition);
  const custom = String(customPrompt || '').trim();
  let effect = item.id === 'custom' && custom
    ? custom
    : stripStaticCameraLanguage(item.prompt);
  if (item.id === 'seasons') {
    effect = `${effect} ${seasonPhrase(seasonPair)}`.trim();
  }
  const parts = [
    cameraMotionDescription(timelapseMotion),
    effect,
    MOVING_GEOMETRY,
    MOVING_INTERPOLATION,
  ];
  if (custom && item.id !== 'custom') {
    parts.push(custom);
  }
  parts.push(`Duration ${duration} seconds.`);
  return parts.filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
}

function buildEndFramePrompt({ transition = 'day-to-night', seasonPair = 'summer-autumn', customPrompt = '' } = {}) {
  const item = getTransition(transition);
  const custom = String(customPrompt || '').trim();
  if (item.id === 'custom') return custom;
  let prompt = item.endFramePrompt;
  if (item.id === 'seasons') {
    prompt = `${prompt} ${seasonPhrase(seasonPair)}`;
  }
  if (custom) {
    prompt = `${prompt} ${custom}`.trim();
  }
  return prompt;
}

function listTransitions() {
  return TRANSITIONS.map(({ id, name, description, needsEndFrame }) => ({
    id, name, description, needsEndFrame,
  }));
}

module.exports = {
  TRANSITIONS,
  SEASON_PAIRS,
  SEASON_ALIASES,
  GEOMETRY,
  MOVING_GEOMETRY,
  MOVING_INTERPOLATION,
  getTransition,
  normalizeSeasonPair,
  buildTransitionPrompt,
  buildMovingTransitionPrompt,
  buildEndFramePrompt,
  listTransitions,
};
