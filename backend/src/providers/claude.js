'use strict';

class PromptModelError extends Error {
  constructor(message, details = {}) {
    super(message);
    this.name = 'PromptModelError';
    this.status = details.status || 502;
    this.model = details.model;
    this.body = details.body;
  }
}

function createClaudeClient(options = {}) {
  const fetchImpl = options.fetch || globalThis.fetch;
  const apiKey = options.apiKey;
  const model = options.model || 'claude-sonnet-5-6';
  const version = options.version || '2023-06-01';

  async function generatePrompt({ imageBase64, mediaType = 'image/jpeg', instruction }) {
    if (!apiKey) {
      throw new PromptModelError('ANTHROPIC_API_KEY is not configured.', { status: 500, model });
    }
    const response = await fetchImpl('https://api.anthropic.com/v1/messages', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-key': apiKey,
        'anthropic-version': version,
      },
      body: JSON.stringify({
        model,
        max_tokens: 800,
        messages: [
          {
            role: 'user',
            content: [
              {
                type: 'image',
                source: { type: 'base64', media_type: mediaType, data: imageBase64 },
              },
              { type: 'text', text: instruction },
            ],
          },
        ],
      }),
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = data?.error?.message || `Claude request failed (${response.status})`;
      throw new PromptModelError(
        `${message} [model=${model}]. Set ANTHROPIC_MODEL to a currently available Claude model ID.`,
        { status: response.status, model, body: data },
      );
    }

    const textBlock = (data.content || []).find((block) => block.type === 'text' && block.text);
    if (!textBlock) {
      throw new PromptModelError('Claude returned no text prompt.', { status: 502, model, body: data });
    }
    return { prompt: textBlock.text.trim(), model };
  }

  return { generatePrompt, model };
}

module.exports = { createClaudeClient, PromptModelError };
