'use strict';

const { describe, it } = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('child_process');
const fs = require('fs').promises;
const os = require('os');
const path = require('path');
const { locateFfmpeg, stripAudioFromBuffer, stripAudioTrack } = require('../src/ffmpeg');

async function makeClipWithAudio(videoPath) {
  await new Promise((resolve, reject) => {
    const child = spawn('ffmpeg', [
      '-y',
      '-f', 'lavfi', '-i', 'color=c=red:s=64x64:d=0.2:r=10',
      '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono',
      '-shortest',
      '-c:v', 'libx264',
      '-pix_fmt', 'yuv420p',
      '-c:a', 'aac',
      videoPath,
    ], { stdio: 'ignore' });
    child.on('error', reject);
    child.on('close', (code) => (code === 0 ? resolve() : reject(new Error(`ffmpeg clip failed (${code})`))));
  });
}

async function streamTypes(videoPath) {
  const stdout = await new Promise((resolve, reject) => {
    const child = spawn('ffprobe', [
      '-v', 'error',
      '-show_entries', 'stream=codec_type',
      '-of', 'csv=p=0',
      videoPath,
    ]);
    let output = '';
    child.stdout.on('data', (chunk) => { output += chunk.toString(); });
    child.on('error', reject);
    child.on('close', (code) => (code === 0 ? resolve(output) : reject(new Error(`ffprobe failed (${code})`))));
  });
  return stdout.split(/\s+/).map((value) => value.trim()).filter(Boolean);
}

describe('ffmpeg audio strip', () => {
  it('locates ffmpeg from PATH or common fallbacks', () => {
    const found = locateFfmpeg();
    assert.ok(found);
  });

  it('strips the audio track from a downloaded MP4', async () => {
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cinemotion-strip-'));
    const inputPath = path.join(dir, 'raw.mp4');
    const outputPath = path.join(dir, 'clean.mp4');
    await makeClipWithAudio(inputPath);
    assert.ok((await streamTypes(inputPath)).includes('audio'));
    const result = await stripAudioTrack(inputPath, outputPath);
    assert.equal(result.stripped, true);
    const types = await streamTypes(outputPath);
    assert.ok(types.includes('video'));
    assert.equal(types.includes('audio'), false);
    await fs.rm(dir, { recursive: true, force: true });
  });

  it('falls back to the original buffer when ffmpeg is missing', async () => {
    const original = Buffer.from('not-a-real-mp4');
    const result = await stripAudioFromBuffer(original, { ffmpegPath: 'cinemotion-missing-ffmpeg' });
    assert.equal(result.stripped, false);
    assert.equal(result.buffer.equals(original), true);
  });
});
