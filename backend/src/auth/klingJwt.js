'use strict';

const crypto = require('crypto');

function base64url(input) {
  return Buffer.from(input)
    .toString('base64')
    .replace(/=/g, '')
    .replace(/\+/g, '-')
    .replace(/\//g, '_');
}

function encodeKlingJwt(accessKey, secretKey, nowSeconds = Math.floor(Date.now() / 1000)) {
  if (!accessKey || !secretKey) {
    throw new Error('KLING_ACCESS_KEY and KLING_SECRET_KEY are required for JWT auth');
  }
  const header = base64url(JSON.stringify({ alg: 'HS256', typ: 'JWT' }));
  const payload = base64url(JSON.stringify({
    iss: accessKey,
    exp: nowSeconds + 1800,
    nbf: nowSeconds - 5,
  }));
  const signingInput = `${header}.${payload}`;
  const signature = crypto
    .createHmac('sha256', secretKey)
    .update(signingInput)
    .digest('base64')
    .replace(/=/g, '')
    .replace(/\+/g, '-')
    .replace(/\//g, '_');
  return `${signingInput}.${signature}`;
}

function createTokenCache() {
  let cached = null;
  let expiresAt = 0;
  return {
    get(accessKey, secretKey) {
      const now = Math.floor(Date.now() / 1000);
      if (cached && now < expiresAt - 60) return cached;
      cached = encodeKlingJwt(accessKey, secretKey, now);
      expiresAt = now + 1800;
      return cached;
    },
  };
}

module.exports = { encodeKlingJwt, createTokenCache };
