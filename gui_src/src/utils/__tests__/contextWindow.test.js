import test from 'node:test';
import assert from 'node:assert/strict';

import { contextWindowConfigKey, contextWindowForPanel } from '../contextWindow.js';

const project = { model: 'fake/model', model_params: {}, effective_num_ctx: 8192 };

test('a measurement stored without a window draws the chat window, not "unknown" (issue #2)', () => {
  // What a reopened chat used to show as "28K / ?" until the next message.
  const usage = { promptTokens: 28009, contextWindow: 0 };
  assert.equal(contextWindowForPanel(usage, 131072, project), 131072);
});

test('the window reported with the measurement wins', () => {
  const usage = { promptTokens: 2473, contextWindow: 1000000 };
  assert.equal(contextWindowForPanel(usage, 8192, project), 1000000);
});

test('a chat that never ran draws its own window, not the project default', () => {
  // The chat picked a model of its own: the project's 8K does not describe it.
  assert.equal(contextWindowForPanel(null, 1000000, project), 1000000);
});

test('a window the backend reports as unknown stays unknown', () => {
  // 0 from the backend is an answer; falling back to the project's window
  // would draw a limit the chat does not have.
  assert.equal(contextWindowForPanel(null, 0, project), 0);
  assert.equal(contextWindowForPanel({ promptTokens: 5000, contextWindow: 0 }, 0, project), 0);
});

test('before the backend answers for the chat, the project window is used', () => {
  assert.equal(contextWindowForPanel(null, null, project), 8192);
  assert.equal(contextWindowForPanel(null, null, { model_params: { num_ctx: '32768' }, effective_num_ctx: 8192 }), 32768);
  assert.equal(contextWindowForPanel(null, null, null), 0);
});

test('the configuration key moves with every edit that resizes the window', () => {
  const catalog = [{ id: 'fake/model', num_ctx: 8192 }, { id: 'fake/big', num_ctx: null }];
  const base = contextWindowConfigKey('fake/model', catalog, project);

  // Another model for the chat (or a new project / global default).
  assert.notEqual(contextWindowConfigKey('fake/big', catalog, project), base);
  // The model's catalog entry edited.
  assert.notEqual(contextWindowConfigKey('fake/model', [{ id: 'fake/model', num_ctx: 65536 }], project), base);
  // The project's own window settings.
  assert.notEqual(contextWindowConfigKey('fake/model', catalog, { model_params: { num_ctx: 4096 } }), base);
  assert.notEqual(contextWindowConfigKey('fake/model', catalog, { model_params: { max_context_tokens: 20000 } }), base);
});

test('the configuration key ignores what does not size the window', () => {
  const catalog = [{ id: 'fake/model', num_ctx: 8192 }, { id: 'fake/other', num_ctx: 4096 }];
  const base = contextWindowConfigKey('fake/model', catalog, project);

  // Another catalog entry edited, or an unrelated project setting.
  assert.equal(contextWindowConfigKey('fake/model', [catalog[0], { id: 'fake/other', num_ctx: 2048 }], project), base);
  assert.equal(contextWindowConfigKey('fake/model', catalog, { ...project, model_params: { temperature: 0.2 } }), base);
});
