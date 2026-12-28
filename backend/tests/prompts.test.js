'use strict';

const { describe, it } = require('node:test');
const assert = require('node:assert/strict');
const { listCameraMoves, buildCameraPrompt } = require('../src/prompts/cameraMoves');
const {
  buildTransitionPrompt,
  buildMovingTransitionPrompt,
  buildEndFramePrompt,
  listTransitions,
} = require('../src/prompts/transitions');
const { buildTimelapsePrompt } = require('../src/prompts/timelapse');
const { createClaudeClient, PromptModelError } = require('../src/providers/claude');
const { planCameraRequest, getMoveControl } = require('../src/cameraControl');

describe('prompt builders', () => {
  it('includes the original eight moves plus new real-estate moves', () => {
    const ids = listCameraMoves().map((move) => move.id);
    for (const id of [
      'dolly-forward', 'dolly-backward', 'dolly-left', 'dolly-right',
      'crane-up', 'crane-down', 'ascending-dolly-push-in', 'orbit-clockwise', 'orbit-counter',
      'tilt-up-ceiling', 'aerial-drone-ascend',
      'aerial-drone-pullback', 'foreground-parallax-left', 'foreground-parallax-right',
      'pan-left', 'pan-right',
    ]) {
      assert.ok(ids.includes(id), `missing ${id}`);
    }
    assert.equal(ids.includes('doorway-push'), false);
    assert.equal(ids.includes('tilt-up-facade'), false);
    assert.equal(ids.includes('foreground-parallax'), false);
    assert.equal(ids.length, 21);
  });

  it('builds an ascending dolly push-in prompt and maps it to the forward_up preset', () => {
    const listed = listCameraMoves().find((move) => move.id === 'ascending-dolly-push-in');
    assert.equal(listed.name, 'Ascending Dolly Push-In');
    assert.equal(listed.motionMode, 'camera_control');
    const prompt = buildCameraPrompt({ movement: 'ascending-dolly-push-in', duration: 5 });
    assert.match(prompt, /ascending dolly push-in/i);
    assert.match(prompt, /glides forward/i);
    assert.match(prompt, /craning or booming upward/i);
    assert.match(prompt, /architectural geometry/i);
    assert.equal(getMoveControl('ascending-dolly-push-in').type, 'forward_up');
    const routed = planCameraRequest({
      feature: 'camera',
      movement: 'ascending-dolly-push-in',
      model: 'kling-4.0',
      prompt: 'ascending push',
    }, { cameraControl: 'auto', cameraControlModel: 'kling-v3' });
    assert.equal(routed.useCameraControl, true);
    assert.equal(routed.cameraControl.type, 'forward_up');
    assert.equal(routed.model, 'kling-v3');
  });

  it('builds directional foreground parallax prompts and keeps the legacy id as an alias', () => {
    const left = buildCameraPrompt({ movement: 'foreground-parallax-left', duration: 5 });
    const right = buildCameraPrompt({ movement: 'foreground-parallax-right', duration: 5 });
    const legacy = buildCameraPrompt({ movement: 'foreground-parallax', duration: 5 });
    assert.match(left, /sliding left/i);
    assert.match(left, /trucks left/i);
    assert.match(right, /sliding right/i);
    assert.match(right, /trucks right/i);
    assert.equal(legacy, left);
    assert.equal(getMoveControl('foreground-parallax-left').config.horizontal, -3);
    assert.equal(getMoveControl('foreground-parallax-right').config.horizontal, 3);
    assert.equal(getMoveControl('foreground-parallax').config.horizontal, -3);
    assert.equal(getMoveControl('doorway-push'), null);
    assert.equal(getMoveControl('tilt-up-facade'), null);
  });

  it('builds geometry-preserving camera prompts', () => {
    const prompt = buildCameraPrompt({ movement: 'dolly-forward', duration: 10 });
    assert.match(prompt, /architectural geometry/i);
    assert.match(prompt, /10 seconds/);
    assert.match(prompt, /dolly push-in/i);
  });

  it('maps slider, tilt, crane, and pan moves to structured camera_control', () => {
    assert.equal(getMoveControl('dolly-left').config.horizontal, -4);
    assert.equal(getMoveControl('tilt-up-ceiling').config.tilt, 3);
    assert.equal(getMoveControl('crane-up').config.vertical, 4);
    assert.equal(getMoveControl('pan-right').config.pan, 4);
    assert.equal(getMoveControl('orbit-clockwise'), null);
    const stayed = planCameraRequest({
      feature: 'camera',
      movement: 'dolly-right',
      model: 'kling-4.0',
      prompt: 'slide right',
    }, { cameraControl: 'off', cameraControlModel: 'kling-v3' });
    assert.equal(stayed.useCameraControl, false);
    assert.equal(stayed.model, 'kling-4.0');
    assert.equal(stayed.motionMode, 'prompt');
    const routed = planCameraRequest({
      feature: 'camera',
      movement: 'dolly-right',
      model: 'kling-4.0',
      prompt: 'slide right',
    }, { cameraControl: 'auto', cameraControlModel: 'kling-v3' });
    assert.equal(routed.useCameraControl, true);
    assert.equal(routed.model, 'kling-v3');
    const orbit = planCameraRequest({
      feature: 'camera',
      movement: 'orbit-clockwise',
      model: 'kling-4.0',
      prompt: 'arc',
    }, { cameraControl: 'auto', cameraControlModel: 'kling-v3' });
    assert.equal(orbit.useCameraControl, false);
    assert.equal(orbit.motionMode, 'prompt');
  });

  it('builds transition and season prompts', () => {
    const dayNight = buildTransitionPrompt({ transition: 'day-to-night', duration: 5, hasEndFrame: true });
    assert.match(dayNight, /day-to-night/i);
    assert.match(dayNight, /end frame/);
    const seasons = buildTransitionPrompt({ transition: 'seasons', seasonPair: 'winter-spring', duration: 5 });
    assert.match(seasons, /winter to spring/i);
    const end = buildEndFramePrompt({ transition: 'virtual-staging' });
    assert.match(end, /staged/i);
    const twilight = buildEndFramePrompt({
      transition: 'day-to-night',
      customPrompt: 'Keep the oak tree unchanged.',
    });
    assert.match(twilight, /twilight/i);
    assert.match(twilight, /oak tree unchanged/i);
    assert.equal(listTransitions().length, 7);
    const ids = listTransitions().map((item) => item.id);
    assert.ok(ids.includes('interior-shadow'));
    assert.ok(ids.includes('weather-sky'));
    const shadow = buildEndFramePrompt({
      transition: 'interior-shadow',
      customPrompt: 'Keep the oak floors unchanged.',
    });
    assert.match(shadow, /architectural shadows/i);
    assert.match(shadow, /oak floors unchanged/i);
    const weather = buildEndFramePrompt({ transition: 'weather-sky' });
    assert.match(weather, /golden hour/i);
    const weatherVideo = buildTransitionPrompt({
      transition: 'weather-sky',
      duration: 5,
      customPrompt: 'Favor a crisp winter sky.',
    });
    assert.match(weatherVideo, /crisp winter sky/i);
  });

  it('builds a moving-camera transition prompt without locked-camera language', () => {
    const dolly = buildMovingTransitionPrompt({
      transition: 'day-to-night',
      timelapseMotion: 'dolly-forward',
      duration: 5,
      customPrompt: 'Keep the porch lights warm.',
    });
    assert.match(dolly, /dolly push-in/i);
    assert.match(dolly, /day-to-night|twilight|sunset/i);
    assert.match(dolly, /Begin exactly on the provided start frame and smoothly glide the camera continuously all the way to the provided end frame across the full duration, with no sudden jump or snap at the end/);
    assert.match(dolly, /porch lights warm/i);
    assert.doesNotMatch(dolly, /Keep camera position, framing/);
    assert.doesNotMatch(dolly, /locked/i);
    assert.doesNotMatch(dolly, /no camera drift/i);

    const orbit = buildMovingTransitionPrompt({
      transition: 'virtual-staging',
      timelapseMotion: 'orbit-counter',
      duration: 6,
    });
    assert.match(orbit, /orbit|counter-clockwise/i);
    assert.match(orbit, /staging/i);
    assert.doesNotMatch(orbit, /Keep camera position, framing/);
    assert.doesNotMatch(orbit, /locked/i);
    assert.doesNotMatch(orbit, /no camera drift/i);
  });

  it('builds a locked-camera interior shadow timelapse prompt', () => {
    const prompt = buildTimelapsePrompt({ duration: 10 });
    assert.match(prompt, /shadows glide/i);
    assert.match(prompt, /completely stable/i);
    assert.match(prompt, /No camera move/i);
  });
});

describe('Claude prompt client', () => {
  it('returns the model text on success', async () => {
    const client = createClaudeClient({
      apiKey: 'key',
      model: 'claude-sonnet-5-6',
      fetch: async () => ({
        ok: true,
        status: 200,
        async json() {
          return { content: [{ type: 'text', text: '  cinematic prompt  ' }] };
        },
      }),
    });
    const result = await client.generatePrompt({ imageBase64: 'abc', instruction: 'go' });
    assert.equal(result.prompt, 'cinematic prompt');
    assert.equal(result.model, 'claude-sonnet-5-6');
  });

  it('reports retired or invalid model IDs instead of silently falling back', async () => {
    const client = createClaudeClient({
      apiKey: 'key',
      model: 'claude-sonnet-4-20250514',
      fetch: async () => ({
        ok: false,
        status: 404,
        async json() {
          return { error: { message: 'model: claude-sonnet-4-20250514 not found' } };
        },
      }),
    });
    await assert.rejects(
      () => client.generatePrompt({ imageBase64: 'abc', instruction: 'go' }),
      (error) => error instanceof PromptModelError
        && /claude-sonnet-4-20250514/.test(error.message)
        && /ANTHROPIC_MODEL/.test(error.message),
    );
  });
});
