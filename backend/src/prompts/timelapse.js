'use strict';

const TIMELAPSE_ID = 'interior-shadow-timelapse';

const TIMELAPSE = {
  id: TIMELAPSE_ID,
  name: 'Interior Shadow Timelapse',
  description: 'Sunlit interior with shadows gliding across floors and walls',
  prompt: [
    'Photorealistic interior sunlit timelapse of this home.',
    'Natural window light slowly travels across the room as the sun moves.',
    'Soft-edged shadows glide smoothly over floors, walls, furniture, and millwork.',
    'Light intensity and color temperature shift gently, like a real time-lapse from morning toward afternoon.',
    'Room geometry, furniture, decor, artwork, and architecture remain completely stable and locked.',
    'No camera move, no warping, no morphing, no flickering objects.',
    'Curtains may stir only slightly if already present. Dust motes optional and subtle.',
    'Luxury real-estate cinematography, photoreal, 24fps.',
  ].join(' '),
};

function buildTimelapsePrompt({ duration = 10 } = {}) {
  return `${TIMELAPSE.prompt} Duration ${duration} seconds.`;
}

function listTimelapses() {
  return [{ id: TIMELAPSE.id, name: TIMELAPSE.name, description: TIMELAPSE.description }];
}

module.exports = {
  TIMELAPSE_ID,
  TIMELAPSE,
  buildTimelapsePrompt,
  listTimelapses,
};
