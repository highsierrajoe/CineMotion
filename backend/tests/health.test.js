'use strict';

const { describe, it, before, after } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');

describe('health endpoint', () => {
  let server;
  let port;

  before(async () => {
    const { app } = require('../server');
    server = http.createServer(app);
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    port = server.address().port;
  });

  after(async () => {
    await new Promise((resolve, reject) => server.close((error) => (error ? reject(error) : resolve())));
  });

  it('reports the active end-frame provider', async () => {
    const response = await fetch(`http://127.0.0.1:${port}/health`);
    const body = await response.json();
    assert.equal(response.status, 200);
    assert.equal(body.status, 'ok');
    assert.ok(body.endFrameProvider === 'gemini' || body.endFrameProvider === 'kling');
    assert.ok(body.endFrameProviderSetting);
    assert.ok(body.geminiImageModel);
    assert.equal(body.defaultDuration, 3);
    assert.equal(body.minDuration, 3);
    assert.ok(body.maxDuration >= 15);
    assert.equal(body.modelDurations['kling-4.0'].maxDuration, 30);
    assert.equal(body.modelDurations['kling-4.5-preview'].maxDuration, 45);
    assert.equal(body.modelDurations['kling-4.0-flash'].maxDuration, 20);
  });
});
