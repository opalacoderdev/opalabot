import test from 'node:test';
import assert from 'node:assert/strict';
import { ollamaProblemMessages } from '../ollamaProblems.js';

const t = (key, values) => `${key.split('.').pop()} ${JSON.stringify(values)}`;

test('nothing to report is no message', () => {
  assert.deepEqual(ollamaProblemMessages([], t), []);
  assert.deepEqual(ollamaProblemMessages(undefined, t), []);
});

test('models without tools share a message; an unreadable one carries what Ollama said', () => {
  assert.deepEqual(ollamaProblemMessages([
    { name: 'a', problem: 'no_tools', detail: '' },
    { name: 'broken', problem: 'unreadable', detail: 'size overflows' },
    { name: 'b', problem: 'no_tools', detail: '' },
  ], t), [
    'withoutTools {"count":2,"names":"a, b"}',
    'unreadableModel {"name":"broken","detail":"size overflows"}',
  ]);
});
