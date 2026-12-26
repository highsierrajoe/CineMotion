'use strict';

const fs = require('fs').promises;
const sharp = require('sharp');

const MIN_SIDE = 300;
const MAX_SIDE = 1920;

async function prepareImage(filePath, options = {}) {
  const maxSide = options.maxSide || MAX_SIDE;
  const image = sharp(filePath).rotate();
  const metadata = await image.metadata();
  let pipeline = sharp(filePath).rotate();

  const width = metadata.width || MIN_SIDE;
  const height = metadata.height || MIN_SIDE;
  const longest = Math.max(width, height);
  const shortest = Math.min(width, height);

  if (shortest < MIN_SIDE) {
    const scale = MIN_SIDE / shortest;
    pipeline = pipeline.resize(Math.round(width * scale), Math.round(height * scale), {
      fit: 'fill',
    });
  } else if (longest > maxSide) {
    pipeline = pipeline.resize(maxSide, maxSide, {
      fit: 'inside',
      withoutEnlargement: true,
    });
  }

  const buffer = await pipeline.jpeg({ quality: 90 }).toBuffer();
  return {
    buffer,
    base64: buffer.toString('base64'),
    dataUri: `data:image/jpeg;base64,${buffer.toString('base64')}`,
    mediaType: 'image/jpeg',
  };
}

async function prepareImageFromBuffer(buffer, options = {}) {
  const tmp = `/tmp/cinemotion-${Date.now()}-${Math.random().toString(16).slice(2)}.jpg`;
  await fs.writeFile(tmp, buffer);
  try {
    return await prepareImage(tmp, options);
  } finally {
    await fs.unlink(tmp).catch(() => {});
  }
}

function stripDataUri(value) {
  if (!value) return '';
  const text = String(value);
  const comma = text.indexOf(',');
  if (text.startsWith('data:') && comma !== -1) {
    return text.slice(comma + 1);
  }
  return text;
}

module.exports = { prepareImage, prepareImageFromBuffer, stripDataUri, MIN_SIDE, MAX_SIDE };
