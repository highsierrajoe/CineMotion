export const CAMERA_MOVES = [
  { id: 'dolly-forward', name: 'Slow Dolly Push-In', description: 'Gentle push toward the hero subject' },
  { id: 'dolly-backward', name: 'Pull-Back Room Reveal', description: 'Pull away to reveal the full room' },
  { id: 'dolly-left', name: 'Lateral Slider Left', description: 'Truck left · structured camera control' },
  { id: 'dolly-right', name: 'Lateral Slider Right', description: 'Truck right · structured camera control' },
  { id: 'crane-up', name: 'Crane / Jib Rise', description: 'Rise to reveal volume and ceiling' },
  { id: 'crane-down', name: 'Crane / Jib Descend', description: 'Lower toward furniture and floor' },
  { id: 'orbit-clockwise', name: 'Gentle Hero Orbit CW', description: 'Short clockwise arc · prompt-driven' },
  { id: 'orbit-counter', name: 'Gentle Hero Orbit CCW', description: 'Short counter-clockwise arc · prompt-driven' },
  { id: 'hero-arc-left', name: 'Hero Arc Left', description: 'Short left arc for listing heroes' },
  { id: 'hero-arc-right', name: 'Hero Arc Right', description: 'Short right arc for listing heroes' },
  { id: 'pan-left', name: 'Pan Left', description: 'Locked-off pan left · structured camera control' },
  { id: 'pan-right', name: 'Pan Right', description: 'Locked-off pan right · structured camera control' },
  { id: 'tilt-up-facade', name: 'Tilt-Up Facade Reveal', description: 'Tilt from entry up the facade' },
  { id: 'tilt-up-ceiling', name: 'Tilt-Up Ceiling Reveal', description: 'Tilt up to ceiling details' },
  { id: 'pedestal-up', name: 'Pedestal Up', description: 'Rise vertically without tilting' },
  { id: 'foreground-parallax', name: 'Foreground Parallax Reveal', description: 'Slide past a foreground object' },
  { id: 'doorway-push', name: 'Doorway Push-Through', description: 'Push through a doorway' },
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

export const FEATURES = [
  { id: 'camera', name: 'Camera Move' },
  { id: 'transition', name: 'AI Transition' },
  { id: 'timelapse', name: 'Shadow Timelapse' },
];
