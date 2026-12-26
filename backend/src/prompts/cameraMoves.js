'use strict';

const STABILITY = [
  'Preserve architectural geometry: walls stay planar, verticals stay vertical, windows and door frames stay rectangular.',
  'Furniture, fixtures, flooring, and millwork remain rigid and do not warp, melt, or morph.',
  'Keep original lighting, color temperature, materials, and styling.',
  'Motion is slow, stabilized, and cinematic, like a luxury real-estate camera operator on a gimbal or dolly.',
].join(' ');

const CAMERA_MOVES = [
  {
    id: 'dolly-forward',
    name: 'Slow Dolly Push-In',
    description: 'Gentle push toward the hero subject',
    category: 'interior',
    prompt: `Slow cinematic dolly push-in toward the main subject. Camera glides forward on a straight track at a very slow, even pace. Foreground edges gently widen while the hero furniture or fireplace grows slightly larger in frame. Parallax is subtle and physically plausible. No zoom-lens pumping. ${STABILITY}`,
  },
  {
    id: 'dolly-backward',
    name: 'Pull-Back Room Reveal',
    description: 'Pull away to reveal the full room',
    category: 'interior',
    prompt: `Slow cinematic pull-back that reveals the full room. Camera retreats on a straight track, gradually showing more floor, side walls, and spatial context while the original subject stays recognizable. The reveal feels like a professional walkthrough opening shot. ${STABILITY}`,
  },
  {
    id: 'dolly-left',
    name: 'Lateral Slider Left',
    description: 'Truck left with natural parallax',
    category: 'interior',
    prompt: `Slow lateral slider / truck to the left. Camera travels horizontally, parallel to the back wall. Foreground objects drift rightward across frame and exit; new left-side details enter from the right. Horizon stays level. Parallax between foreground, subject, and background is natural. ${STABILITY}`,
  },
  {
    id: 'dolly-right',
    name: 'Lateral Slider Right',
    description: 'Truck right with natural parallax',
    category: 'interior',
    prompt: `Slow lateral slider / truck to the right. Camera travels horizontally, parallel to the back wall. Foreground objects drift leftward across frame and exit; new right-side details enter from the left. Horizon stays level. Parallax between foreground, subject, and background is natural. ${STABILITY}`,
  },
  {
    id: 'crane-up',
    name: 'Crane / Jib Rise',
    description: 'Rise to reveal volume and ceiling',
    category: 'interior',
    prompt: `Slow crane or jib rise. Camera elevates smoothly while looking into the room. More ceiling, pendants, and upper millwork become visible; furniture is seen from a slightly higher angle. The move reveals volume and ceiling height without tilting into a warped bird's-eye view. ${STABILITY}`,
  },
  {
    id: 'crane-down',
    name: 'Crane / Jib Descend',
    description: 'Lower toward furniture and floor plane',
    category: 'interior',
    prompt: `Slow crane or jib descend from a slightly elevated angle toward eye level. Camera lowers smoothly, bringing furniture faces and floor materials into a more intimate view. Ceiling area reduces naturally as the camera settles. ${STABILITY}`,
  },
  {
    id: 'ascending-dolly-push-in',
    name: 'Ascending Dolly Push-In',
    description: 'Push in while rising to reveal volume',
    category: 'interior',
    prompt: `Slow cinematic ascending dolly push-in. Camera glides forward on a straight track while simultaneously craning or booming upward. The hero subject grows slightly larger as more ceiling, pendants, and upper millwork come into view. Foreground edges widen gently with physically plausible parallax. No zoom-lens pumping, no tilt-only fake rise, and no warped bird's-eye view. ${STABILITY}`,
  },
  {
    id: 'orbit-clockwise',
    name: 'Gentle Hero Orbit CW',
    description: 'Short clockwise arc around the hero',
    category: 'interior',
    prompt: `Gentle clockwise hero arc, about 20 to 35 degrees, not a full 360. Camera circles a short distance around the central furniture while keeping the subject readable. Background walls shift with real parallax. Do not invent unseen rooms or rotate architecture unnaturally. ${STABILITY}`,
  },
  {
    id: 'orbit-counter',
    name: 'Gentle Hero Orbit CCW',
    description: 'Short counter-clockwise arc around the hero',
    category: 'interior',
    prompt: `Gentle counter-clockwise hero arc, about 20 to 35 degrees, not a full 360. Camera circles a short distance around the central furniture while keeping the subject readable. Background walls shift with real parallax. Do not invent unseen rooms or rotate architecture unnaturally. ${STABILITY}`,
  },
  {
    id: 'hero-arc-left',
    name: 'Hero Arc Left',
    description: 'Short left arc for listing hero shots',
    category: 'interior',
    prompt: `Short cinematic hero arc drifting left around the main seating or island. Camera keeps a constant subject distance, revealing a sliver of the adjacent wall and window. Motion is elegant and listing-ready. ${STABILITY}`,
  },
  {
    id: 'hero-arc-right',
    name: 'Hero Arc Right',
    description: 'Short right arc for listing hero shots',
    category: 'interior',
    prompt: `Short cinematic hero arc drifting right around the main seating or island. Camera keeps a constant subject distance, revealing a sliver of the adjacent wall and window. Motion is elegant and listing-ready. ${STABILITY}`,
  },
  {
    id: 'pan-left',
    name: 'Pan Left',
    description: 'Locked-off horizontal pan to the left',
    category: 'interior',
    prompt: `Slow locked-off pan to the left. Camera stays in place and rotates horizontally. Vertical lines remain vertical. No trucking, no zoom, no handheld drift. ${STABILITY}`,
  },
  {
    id: 'pan-right',
    name: 'Pan Right',
    description: 'Locked-off horizontal pan to the right',
    category: 'interior',
    prompt: `Slow locked-off pan to the right. Camera stays in place and rotates horizontally. Vertical lines remain vertical. No trucking, no zoom, no handheld drift. ${STABILITY}`,
  },
  {
    id: 'tilt-up-ceiling',
    name: 'Tilt-Up Ceiling Reveal',
    description: 'Tilt from furnishings up to ceiling details',
    category: 'interior',
    prompt: `Slow interior tilt-up from furniture or flooring toward the ceiling, beams, coffers, or chandelier. Camera stays in place and only tilts. Architecture remains rectilinear. The reveal emphasizes volume and craftsmanship. ${STABILITY}`,
  },
  {
    id: 'pedestal-up',
    name: 'Pedestal Up',
    description: 'Rise vertically without tilting',
    category: 'interior',
    prompt: `Slow pedestal up: camera rises vertically while keeping the same tilt angle. More of the floor plane and tabletops become visible as the viewpoint elevates. Horizon stays level. ${STABILITY}`,
  },
  {
    id: 'foreground-parallax-left',
    name: 'Foreground Parallax Left',
    description: 'Slide left past a foreground object',
    category: 'interior',
    prompt: `Slow foreground parallax reveal sliding left. Camera trucks left so a nearby plant, lamp, railing, or door casing drifts rightward across the foreground and uncovers the room beyond. Depth layers separate cleanly. The foreground object stays solid and does not smear. ${STABILITY}`,
  },
  {
    id: 'foreground-parallax-right',
    name: 'Foreground Parallax Right',
    description: 'Slide right past a foreground object',
    category: 'interior',
    prompt: `Slow foreground parallax reveal sliding right. Camera trucks right so a nearby plant, lamp, railing, or door casing drifts leftward across the foreground and uncovers the room beyond. Depth layers separate cleanly. The foreground object stays solid and does not smear. ${STABILITY}`,
  },
  {
    id: 'window-reveal',
    name: 'Window-to-View Reveal',
    description: 'Ease toward windows and the outdoor view',
    category: 'interior',
    prompt: `Slow push toward the windows and outdoor view. Interior architecture stays stable while the view beyond the glass becomes more prominent. Reflections remain subtle and realistic. No warping of muntins or frames. ${STABILITY}`,
  },
  {
    id: 'aerial-drone-ascend',
    name: 'Aerial Drone Ascend',
    description: 'Rise above the property',
    category: 'exterior',
    prompt: `Slow aerial drone ascend above the property. Camera rises smoothly, revealing roof geometry, lot lines, and surrounding landscape. The house remains rigid and correctly proportioned. Motion is stabilized, like a high-end real-estate drone. ${STABILITY}`,
  },
  {
    id: 'aerial-drone-pullback',
    name: 'Aerial Drone Pull-Back',
    description: 'Pull back and up to show the full site',
    category: 'exterior',
    prompt: `Slow aerial drone pull-back and slight rise. Camera retreats to reveal the full home, driveway, yard, and neighborhood context. The property stays centered and geometrically stable. ${STABILITY}`,
  },
  {
    id: 'slider-reveal-kitchen',
    name: 'Kitchen Island Slider',
    description: 'Slide along the island to reveal kitchen depth',
    category: 'interior',
    prompt: `Slow slider along the kitchen island or peninsula. Camera travels parallel to the island, revealing cabinetry, appliances, and the far wall with clean parallax. Counter edges stay straight. ${STABILITY}`,
  },
];

const MOVE_BY_ID = Object.fromEntries(CAMERA_MOVES.map((move) => [move.id, move]));
const MOVE_ALIASES = {
  'foreground-parallax': 'foreground-parallax-left',
};

function resolveMoveId(id) {
  return MOVE_ALIASES[id] || id;
}

function getCameraMove(id) {
  return MOVE_BY_ID[resolveMoveId(id)] || MOVE_BY_ID['dolly-forward'];
}

function buildCameraPrompt({ movement, duration = 5, extra = '' } = {}) {
  const move = getCameraMove(movement);
  const suffix = extra ? ` ${extra.trim()}` : '';
  return `${move.prompt} Duration ${duration} seconds, 24fps cinematic real-estate look.${suffix}`.trim();
}

function listCameraMoves() {
  const { getMoveControl } = require('../cameraControl');
  return CAMERA_MOVES.map(({ id, name, description, category }) => ({
    id,
    name,
    description,
    category,
    motionMode: getMoveControl(id) ? 'camera_control' : 'prompt',
  }));
}

module.exports = {
  CAMERA_MOVES,
  STABILITY,
  MOVE_ALIASES,
  resolveMoveId,
  getCameraMove,
  buildCameraPrompt,
  listCameraMoves,
};
