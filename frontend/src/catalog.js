export const CAMERA_MOVES = [
  { id: 'dolly-forward', name: 'Slow Dolly Push-In', description: 'Gentle push toward the hero subject' },
  { id: 'dolly-backward', name: 'Pull-Back Room Reveal', description: 'Pull away to reveal the full room' },
  { id: 'dolly-left', name: 'Lateral Slider Left', description: 'Truck left with natural parallax' },
  { id: 'dolly-right', name: 'Lateral Slider Right', description: 'Truck right with natural parallax' },
  { id: 'crane-up', name: 'Crane / Jib Rise', description: 'Rise to reveal volume and ceiling' },
  { id: 'crane-down', name: 'Crane / Jib Descend', description: 'Lower toward furniture and floor' },
  { id: 'ascending-dolly-push-in', name: 'Ascending Dolly Push-In', description: 'Push in while rising to reveal volume' },
  { id: 'orbit-clockwise', name: 'Gentle Hero Orbit CW', description: 'Short clockwise arc · prompt-driven' },
  { id: 'orbit-counter', name: 'Gentle Hero Orbit CCW', description: 'Short counter-clockwise arc · prompt-driven' },
  { id: 'hero-arc-left', name: 'Hero Arc Left', description: 'Short left arc for listing heroes' },
  { id: 'hero-arc-right', name: 'Hero Arc Right', description: 'Short right arc for listing heroes' },
  { id: 'pan-left', name: 'Pan Left', description: 'Locked-off pan to the left' },
  { id: 'pan-right', name: 'Pan Right', description: 'Locked-off pan to the right' },
  { id: 'tilt-up-ceiling', name: 'Tilt-Up Ceiling Reveal', description: 'Tilt up to ceiling details' },
  { id: 'pedestal-up', name: 'Pedestal Up', description: 'Rise vertically without tilting' },
  { id: 'foreground-parallax-left', name: 'Foreground Parallax Left', description: 'Slide left past a foreground object' },
  { id: 'foreground-parallax-right', name: 'Foreground Parallax Right', description: 'Slide right past a foreground object' },
  { id: 'window-reveal', name: 'Window-to-View Reveal', description: 'Ease toward windows and the view' },
  { id: 'aerial-drone-ascend', name: 'Aerial Drone Ascend', description: 'Rise above the property' },
  { id: 'aerial-drone-pullback', name: 'Aerial Drone Pull-Back', description: 'Pull back to show the full site' },
  { id: 'slider-reveal-kitchen', name: 'Kitchen Island Slider', description: 'Slide along the island' },
];

export const TRANSITIONS = [
  { id: 'day-to-night', name: 'Day to Night', description: 'Daylight to twilight with lights on' },
  { id: 'virtual-staging', name: 'Virtual Staging', description: 'Empty room becomes staged' },
  { id: 'pond-fill', name: 'Pond Filling', description: 'Dry basin fills with water' },
  { id: 'seasons', name: 'Seasons Changing', description: 'Selectable seasonal shift' },
  { id: 'interior-shadow', name: 'Interior Shadow / Sunbeam Timelapse', description: 'Warm sunlight and shadows shift across the room' },
  { id: 'weather-sky', name: 'Weather / Sky Shift', description: 'Golden-hour, clear-sky, or crisp weather shift' },
  { id: 'custom', name: 'Custom Before / After', description: 'Interpolate two provided frames' },
];

export const SEASON_PAIRS = [
  { id: 'summer-autumn', name: 'Summer → Autumn' },
  { id: 'autumn-winter', name: 'Autumn → Winter' },
  { id: 'winter-spring', name: 'Winter → Spring' },
  { id: 'spring-summer', name: 'Spring → Summer' },
  { id: 'summer-winter', name: 'Summer → Winter' },
  { id: 'winter-summer', name: 'Winter → Summer' },
];

export const FLAGSHIP_MODELS = ['kling-4.0', 'kling-4.5-preview', 'kling-4.0-flash'];

export const DEFAULT_DURATION = 3;

export const MODEL_RESOLUTIONS = {
  'kling-4.0': ['720p', '1080p', '4k'],
  'kling-4.5-preview': ['480p', '1080p'],
  'kling-4.0-flash': ['720p'],
  'kling-3.0': ['720p', '1080p', '4k'],
  'kling-v3': ['720p', '1080p'],
  'kling-2.6': ['720p', '1080p'],
};

export const MODEL_DURATIONS = {
  'kling-4.0': { minDuration: 3, maxDuration: 30, defaultDuration: 3, allowedDurations: range(3, 30), continuous: true, label: '3–30s' },
  'kling-4.5-preview': { minDuration: 3, maxDuration: 45, defaultDuration: 3, allowedDurations: range(3, 45), continuous: true, label: '3–45s' },
  'kling-4.0-flash': { minDuration: 3, maxDuration: 20, defaultDuration: 3, allowedDurations: range(3, 20), continuous: true, label: '3–20s' },
  'kling-3.0': { minDuration: 3, maxDuration: 15, defaultDuration: 3, allowedDurations: range(3, 15), continuous: true, label: '3–15s' },
  'kling-v3': { minDuration: 3, maxDuration: 15, defaultDuration: 3, allowedDurations: range(3, 15), continuous: true, label: '3–15s' },
  'kling-2.6': { minDuration: 5, maxDuration: 10, defaultDuration: 5, allowedDurations: [5, 10], continuous: false, label: '5 or 10s' },
};

function range(min, max) {
  const values = [];
  for (let value = min; value <= max; value += 1) values.push(value);
  return values;
}

export function resolutionsForModel(model) {
  return MODEL_RESOLUTIONS[model] || MODEL_RESOLUTIONS['kling-4.0'];
}

export function durationCapsForModel(model, catalogCaps) {
  return (catalogCaps && catalogCaps[model]) || MODEL_DURATIONS[model] || MODEL_DURATIONS['kling-4.0'];
}

export function clampDuration(model, duration, catalogCaps) {
  const caps = durationCapsForModel(model, catalogCaps);
  const requested = Number.parseInt(duration, 10);
  if (!Number.isInteger(requested)) return caps.defaultDuration;
  if (caps.allowedDurations.includes(requested)) return requested;
  return caps.allowedDurations.reduce((best, value) => (
    Math.abs(value - requested) < Math.abs(best - requested) ? value : best
  ), caps.allowedDurations[0]);
}

export function clampResolution(model, resolution) {
  const allowed = resolutionsForModel(model);
  if (allowed.includes(resolution)) return resolution;
  if (resolution === '480p' && allowed.includes('720p')) return '720p';
  if (allowed.includes('1080p')) return '1080p';
  return allowed[0];
}

export const FEATURES = [
  { id: 'camera', name: 'Camera Move' },
  { id: 'transition', name: 'AI Transition' },
  { id: 'timelapse', name: 'Shadow Timelapse' },
];
