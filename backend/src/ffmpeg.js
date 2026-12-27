'use strict';

const { spawn } = require('child_process');
const fs = require('fs').promises;
const path = require('path');

class FfmpegError extends Error {
  constructor(message, details = {}) {
    super(message);
    this.name = 'FfmpegError';
    this.status = details.status || 500;
    this.code = details.code;
  }
}

function ffmpegBinary(options = {}) {
  return options.ffmpegPath || process.env.FFMPEG_PATH || 'ffmpeg';
}

function ffprobeBinary(options = {}) {
  return options.ffprobePath || process.env.FFPROBE_PATH || 'ffprobe';
}

function runCommand(bin, args, options = {}) {
  const spawnImpl = options.spawn || spawn;
  return new Promise((resolve, reject) => {
    let child;
    try {
      child = spawnImpl(bin, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    } catch (error) {
      if (error && error.code === 'ENOENT') {
        reject(new FfmpegError(
          'ffmpeg is required to extract start and end frames from the daytime camera-move clip. Install ffmpeg and ensure it is on PATH.',
          { status: 500, code: 'FFMPEG_MISSING' },
        ));
        return;
      }
      reject(error);
      return;
    }

    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => { stdout += chunk.toString(); });
    child.stderr.on('data', (chunk) => { stderr += chunk.toString(); });
    child.on('error', (error) => {
      if (error && error.code === 'ENOENT') {
        reject(new FfmpegError(
          'ffmpeg is required to extract start and end frames from the daytime camera-move clip. Install ffmpeg and ensure it is on PATH.',
          { status: 500, code: 'FFMPEG_MISSING' },
        ));
        return;
      }
      reject(error);
    });
    child.on('close', (code) => {
      if (code === 0) {
        resolve({ stdout, stderr });
        return;
      }
      reject(new FfmpegError(
        `${path.basename(bin)} failed (${code}): ${(stderr || stdout).trim().slice(0, 400) || 'unknown error'}`,
        { status: 502, code: 'FFMPEG_FAILED' },
      ));
    });
  });
}

async function assertFfmpegAvailable(options = {}) {
  const bin = ffmpegBinary(options);
  try {
    await runCommand(bin, ['-version'], options);
  } catch (error) {
    if (error instanceof FfmpegError && error.code === 'FFMPEG_MISSING') throw error;
    if (error instanceof FfmpegError) {
      throw new FfmpegError(
        'ffmpeg is required to extract start and end frames from the daytime camera-move clip. Install ffmpeg and ensure it is on PATH.',
        { status: 500, code: 'FFMPEG_MISSING' },
      );
    }
    throw error;
  }
  return bin;
}

async function probeLastFrameIndex(videoPath, options = {}) {
  const bin = ffprobeBinary(options);
  try {
    const { stdout } = await runCommand(bin, [
      '-v', 'error',
      '-select_streams', 'v:0',
      '-count_frames',
      '-show_entries', 'stream=nb_read_frames,nb_frames',
      '-of', 'csv=p=0',
      videoPath,
    ], options);
    const numbers = String(stdout)
      .split(/[,\s]+/)
      .map((value) => Number.parseInt(value, 10))
      .filter((value) => Number.isFinite(value) && value > 0);
    if (numbers.length) return Math.max(...numbers) - 1;
  } catch (error) {
    if (error instanceof FfmpegError && error.code === 'FFMPEG_MISSING') {
      // Fall through to ffmpeg-only extraction when ffprobe is missing.
    }
  }
  return null;
}

async function extractFrame(videoPath, destPath, frameIndex, options = {}) {
  const bin = ffmpegBinary(options);
  await runCommand(bin, [
    '-hide_banner',
    '-loglevel', 'error',
    '-y',
    '-i', videoPath,
    '-vf', `select=eq(n\\,${frameIndex})`,
    '-vframes', '1',
    destPath,
  ], options);
  await fs.access(destPath);
}

async function extractLastFrameFallback(videoPath, destPath, options = {}) {
  const bin = ffmpegBinary(options);
  await runCommand(bin, [
    '-hide_banner',
    '-loglevel', 'error',
    '-y',
    '-sseof', '-0.1',
    '-i', videoPath,
    '-update', '1',
    '-frames:v', '1',
    destPath,
  ], options);
  await fs.access(destPath);
}

async function extractFirstAndLastFrames(videoPath, destDir, options = {}) {
  await assertFfmpegAvailable(options);
  await fs.mkdir(destDir, { recursive: true });
  const firstPath = path.join(destDir, 'first.jpg');
  const lastPath = path.join(destDir, 'last.jpg');
  await extractFrame(videoPath, firstPath, 0, options);
  const lastIndex = await probeLastFrameIndex(videoPath, options);
  if (lastIndex != null && lastIndex >= 0) {
    await extractFrame(videoPath, lastPath, lastIndex, options);
  } else {
    await extractLastFrameFallback(videoPath, lastPath, options);
  }
  return { firstPath, lastPath };
}

module.exports = {
  FfmpegError,
  ffmpegBinary,
  assertFfmpegAvailable,
  extractFirstAndLastFrames,
  probeLastFrameIndex,
};
