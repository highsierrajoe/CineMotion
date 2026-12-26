'use strict';

const crypto = require('crypto');

function createJobStore() {
  const jobs = new Map();

  function create(partial) {
    const id = partial.id || crypto.randomUUID();
    const job = {
      id,
      provider: 'kling',
      status: 'processing',
      progress: 5,
      createdAt: Date.now(),
      updatedAt: Date.now(),
      ...partial,
      id,
    };
    jobs.set(id, job);
    return job;
  }

  function get(id) {
    return jobs.get(id) || null;
  }

  function update(id, patch) {
    const job = jobs.get(id);
    if (!job) return null;
    Object.assign(job, patch, { updatedAt: Date.now() });
    return job;
  }

  return { create, get, update, jobs };
}

module.exports = { createJobStore };
