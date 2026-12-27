'use strict';

const { spawn } = require('child_process');
const fs = require('fs').promises;
const fsSync = require('fs');
const os = require('os');
const path = require('path');

const FFMPEG_FALLBACKS = [
  '/opt/homebrew/bin/ffmpeg',
  '/usr/local/bin/ffmpeg',
  '/usr/bin/ffmpeg',
];

class FfmpegError extends Error {
  constructor(message, details = {}) {
    super(message);
    this.name = 'FfmpegError';
    this.status = details.status || 500;
    this.code = details.code;
  }
}

function isExecutable(filePath) {
  if (!filePath) return false;
  try {
    fsSync.accessSync(filePath, fsSync.constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

function binaryOnPath(name) {
  const pathValue = process.env.PATH || '';
  const extensions = process.platform === 'win32' ? ['.exe', '.cmd', ''] : [''];
  for (const dir of pathValue.split(path.delimiter)) {
    if (!dir) continue;
    for (const ext of extensions) {
      const candidate = path.join(dir, `${name}${ext}`);
      if (isExecutable(candidate)) return candidate;
    }
  }
  return null;
}

function locateFfmpeg(options = {}) {
  if (options.ffmpegPath) return options.ffmpegPath;
  if (process.env.FFMPEG_PATH) return process.env.FFMPEG_PATH;
  const fromPath = binaryOnPath('ffmpeg');
  if (fromPath) return fromPath;
  for (const candidate of FFMPEG_FALLBACKS) {
    if (isExecutable(candidate)) return candidate;
  }
  return null;
}

function ffmpegBinary(options = {}) {
  return locateFfmpeg(options) || options.ffmpegPath || process.env.FFMPEG_PATH || 'ffmpeg';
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

async function stripAudioTrack(inputPath, outputPath, options = {}) {
  const bin = locateFfmpeg(options);
  if (!bin) {
    return { stripped: false, path: inputPath, reason: 'ffmpeg-missing' };
  }
  try {
    await runCommand(bin, [
      '-y',
      '-v', 'error',
      '-i', inputPath,
      '-c:v', 'copy',
      '-an',
      '-movflags', '+faststart',
      outputPath,
    ], options);
    const stat = await fs.stat(outputPath);
    if (!stat.size) {
      await fs.unlink(outputPath).catch(() => {});
      return { stripped: false, path: inputPath, reason: 'empty-output' };
    }
    return { stripped: true, path: outputPath };
  } catch (error) {
    await fs.unlink(outputPath).catch(() => {});
    return {
      stripped: false,
      path: inputPath,
      reason: error.code || error.message || 'ffmpeg-failed',
    };
  }
}

async function stripAudioFromBuffer(buffer, options = {}) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cinemotion-audio-'));
  const inputPath = path.join(dir, 'raw.mp4');
  const outputPath = path.join(dir, 'clean.mp4');
  try {
    await fs.writeFile(inputPath, buffer);
    const result = await stripAudioTrack(inputPath, outputPath, options);
    if (!result.stripped) {
      return { buffer, stripped: false, reason: result.reason };
    }
    const cleaned = await fs.readFile(outputPath);
    if (!cleaned.length) {
      return { buffer, stripped: false, reason: 'empty-output' };
    }
    return { buffer: cleaned, stripped: true };
  } finally {
    await fs.rm(dir, { recursive: true, force: true }).catch(() => {});
  }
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
  locateFfmpeg,
  assertFfmpegAvailable,
  extractFirstAndLastFrames,
  probeLastFrameIndex,
  stripAudioTrack,
  stripAudioFromBuffer,
};
