import test from 'node:test';
import assert from 'node:assert/strict';

import { createTurnActivity, nextTurnActivity } from '../turnActivity.js';

const run = (events, start = 1000) => events.reduce(
  (state, [event, data, at]) => nextTurnActivity(state, event, data, at),
  createTurnActivity(start),
);

const shown = ({ kind, tool, summary, title }) => ({ kind, tool, summary, title });

test('a turn starts waiting for the model', () => {
  assert.deepEqual(shown(createTurnActivity(0)), { kind: 'waiting', tool: '', summary: '', title: '' });
});

test('a tool call names the tool and what it runs on (issue #3)', () => {
  const state = run([['tool_call', { tool: 'read_content_pos', summary: 'path=livrov1/cap1.tex' }, 2000]]);
  assert.deepEqual(shown(state), {
    kind: 'tool', tool: 'read_content_pos', summary: 'path=livrov1/cap1.tex', title: '',
  });
  assert.equal(state.since, 2000);
});

test('the result of the only call hands the turn back to the model', () => {
  const state = run([
    ['tool_call', { tool: 'run_command', summary: 'command=make' }, 2000],
    ['tool_result', { tool: 'run_command' }, 5000],
  ]);
  assert.equal(state.kind, 'waiting');
  assert.equal(state.since, 5000);
});

test('a call that returns at once stays named while the model takes it in', () => {
  // read_content_pos returns in milliseconds: its call and result arrive
  // together, and the line must not fall back to a bare "waiting".
  const state = run([
    ['provider_wait', { waiting: true }, 1500],
    ['tool_call', { tool: 'read_content_pos', summary: 'path=livrov1/cap1.tex' }, 2000],
    ['tool_result', { tool: 'read_content_pos' }, 2000],
    ['provider_wait', { waiting: true }, 2500],
  ]);
  assert.deepEqual(shown(state), {
    kind: 'waiting', tool: 'read_content_pos', summary: 'path=livrov1/cap1.tex', title: '',
  });
  assert.equal(state.since, 2000);
  // The model's answer is the turn's new operation.
  assert.deepEqual(shown(nextTurnActivity(state, 'thought', { content: 'Now' }, 3000)), {
    kind: 'thinking', tool: '', summary: '', title: '',
  });
  assert.equal(nextTurnActivity(state, 'stream_chunk', { content: 'The' }, 3000).tool, '');
  // A result whose call was never seen still names its tool.
  assert.deepEqual(shown(run([['tool_result', { tool: 'read_file' }, 2000]])), {
    kind: 'waiting', tool: 'read_file', summary: '', title: '',
  });
});

test('thinking and writing follow the model, as in the terminal', () => {
  assert.equal(run([['thought', { content: 'Let me see' }, 2000]]).kind, 'thinking');
  assert.equal(run([['stream_chunk', { content: 'The file' }, 2000]]).kind, 'writing');
  // Narration the engine writes itself, and whitespace, say nothing new.
  assert.equal(run([['thought', { content: 'Calling a tool', auxiliary: true }, 2000]]).kind, 'waiting');
  assert.equal(run([['stream_chunk', { content: '\n' }, 2000]]).kind, 'waiting');
});

test('a call still running is not hidden by another call finishing', () => {
  // Tool events carry no call id; a batch, or a subagent beside the
  // orchestrator, can have several calls in flight.
  const state = run([
    ['tool_call', { tool: 'search_code', summary: 'query=dicabox' }, 2000],
    ['tool_call', { tool: 'run_command', summary: 'command=make' }, 2100],
    ['tool_result', { tool: 'run_command' }, 2500],
  ]);
  assert.deepEqual(shown(state), { kind: 'tool', tool: 'search_code', summary: 'query=dicabox', title: '' });
  assert.equal(state.since, 2500);
  assert.equal(run([
    ['tool_call', { tool: 'search_code', summary: 'query=dicabox' }, 2000],
    ['tool_call', { tool: 'run_command', summary: 'command=make' }, 2100],
    ['tool_result', { tool: 'run_command' }, 2500],
    ['tool_result', { tool: 'search_code' }, 2600],
  ]).kind, 'waiting');
  // Each result takes back its own call's summary.
  assert.equal(run([
    ['tool_call', { tool: 'search_code', summary: 'query=dicabox' }, 2000],
    ['tool_call', { tool: 'run_command', summary: 'command=make' }, 2100],
    ['tool_result', { tool: 'run_command' }, 2500],
    ['tool_result', { tool: 'search_code' }, 2600],
  ]).summary, 'query=dicabox');
});

test('a result takes back the oldest call of its own tool', () => {
  const state = run([
    ['tool_call', { tool: 'read_file', summary: 'path=a.tex' }, 2000],
    ['tool_call', { tool: 'read_file', summary: 'path=b.tex' }, 2100],
    ['tool_result', { tool: 'read_file' }, 2500],
  ]);
  assert.equal(state.summary, 'path=b.tex');
});

test('the model is not shown thinking while its tools run', () => {
  const state = run([
    ['tool_call', { tool: 'run_command', summary: 'command=make' }, 2000],
    ['thought', { content: 'subagent reasoning' }, 2100],
    ['stream_chunk', { content: 'text' }, 2200],
    ['provider_wait', { waiting: true }, 2300],
  ]);
  assert.equal(state.kind, 'tool');
  // Still the same operation: its clock keeps running.
  assert.equal(state.since, 2000);
});

test('compaction and teams have lines of their own', () => {
  assert.equal(run([['context_compaction', { phase: 'started' }, 2000]]).kind, 'compacting');
  assert.equal(run([
    ['context_compaction', { phase: 'started' }, 2000],
    ['context_compaction', { phase: 'completed' }, 3000],
  ]).kind, 'waiting');
  const team = run([['team_started', { title: 'Review' }, 2000]]);
  assert.deepEqual(shown(team), { kind: 'team', tool: '', summary: '', title: 'Review' });
  assert.equal(run([
    ['team_started', { title: 'Review' }, 2000],
    ['team_finished', { title: 'Review' }, 3000],
  ]).kind, 'waiting');
});

test('repeating what the line already says keeps its clock and its state', () => {
  const thinking = run([['thought', { content: 'a' }, 2000]]);
  const again = nextTurnActivity(thinking, 'thought', { content: 'b' }, 3000);
  assert.equal(again, thinking);
});

test('a new turn starts over and unrelated events change nothing', () => {
  const busy = run([['tool_call', { tool: 'run_command', summary: '' }, 2000]]);
  assert.equal(nextTurnActivity(busy, 'token_usage', { prompt_tokens: 5 }, 3000), busy);
  const fresh = nextTurnActivity(busy, 'agent_started', {}, 4000);
  assert.deepEqual(shown(fresh), { kind: 'waiting', tool: '', summary: '', title: '' });
  assert.deepEqual(fresh.pending, []);
  assert.equal(fresh.since, 4000);
});
