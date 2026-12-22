import test from 'node:test';
import assert from 'node:assert/strict';

import {
  TOOL_CALL_FRESH_MS, TURN_ACTIVITY_KINDS, createTurnActivity, describeTurnActivity, nextTurnActivity,
} from '../turnActivity.js';

const run = (events, start = 1000) => events.reduce(
  (state, [event, data, at]) => nextTurnActivity(state, event, data, at),
  createTurnActivity(start),
);

const shown = ({ kind, tool, summary, detail }) => ({ kind, tool, summary, detail });

test('a turn starts by saying so', () => {
  const state = createTurnActivity(0);
  assert.deepEqual(shown(state), { kind: 'started', tool: '', summary: '', detail: '' });
  assert.equal(describeTurnActivity(state, 0).text, 'Starting the turn');
});

test('a tool call says the model called the tool, then that it waits for its answer', () => {
  const state = run([['tool_call', { tool: 'read_file', summary: 'path=livro_final/intro.tex' }, 2000]]);
  assert.deepEqual(shown(state), {
    kind: 'tool_call', tool: 'read_file', summary: 'path=livro_final/intro.tex', detail: '',
  });
  assert.deepEqual(describeTurnActivity(state, 2000), {
    key: 'toolCall', text: 'The model called the tool {{tool}}', extra: 'path=livro_final/intro.tex',
  });
  assert.equal(describeTurnActivity(state, 2000 + TOOL_CALL_FRESH_MS).key, 'toolWaiting');
});

test('a tool that answers at once is told as answered, with the arguments of its call', () => {
  // read_file returns in milliseconds: its call and result arrive together,
  // and the line tells the result, as the Output panel's last entry does.
  const state = run([
    ['tool_call', { tool: 'read_file', summary: 'path=livro_final/intro.tex' }, 2000],
    ['tool_result', { tool: 'read_file', result: 'ok', is_error: false }, 2000],
  ]);
  assert.deepEqual(shown(state), {
    kind: 'tool_done', tool: 'read_file', summary: 'path=livro_final/intro.tex', detail: '',
  });
  assert.equal(describeTurnActivity(state, 9000).key, 'toolDone');
});

test('a failed tool shows the first line of its error', () => {
  const state = run([
    ['tool_call', { tool: 'memory_search', summary: 'query=turing' }, 2000],
    ['tool_result', { tool: 'memory_search', result: '\nError: the memory store is locked\nTraceback...', is_error: true }, 2100],
  ]);
  assert.deepEqual(shown(state), {
    kind: 'tool_error', tool: 'memory_search', summary: 'query=turing', detail: 'Error: the memory store is locked',
  });
  assert.equal(describeTurnActivity(state, 2100).extra, 'Error: the memory store is locked');
});

test('a result is told with the latest call of its own tool', () => {
  const state = run([
    ['tool_call', { tool: 'read_file', summary: 'path=a.tex' }, 2000],
    ['tool_call', { tool: 'search_code', summary: 'query=x' }, 2100],
    ['tool_result', { tool: 'read_file', result: '' }, 2200],
  ]);
  assert.equal(state.summary, 'path=a.tex');
  // A result whose call was never seen still names its tool.
  assert.deepEqual(shown(run([['tool_result', { tool: 'read_file' }, 2000]])), {
    kind: 'tool_done', tool: 'read_file', summary: '', detail: '',
  });
});

test('the model thinking and writing are told; the engine narrating a call is not', () => {
  assert.equal(run([['thought', { content: 'Let me see' }, 2000]]).kind, 'thinking');
  assert.equal(run([['stream_chunk', { content: 'The file' }, 2000]]).kind, 'writing');
  const done = run([['tool_result', { tool: 'read_file' }, 2000]]);
  const narrated = nextTurnActivity(done, 'thought', {
    content: "Received successful return from tool 'read_file'. Analyzing the obtained result...", auxiliary: true,
  }, 2500);
  assert.equal(narrated, done);
  assert.equal(nextTurnActivity(done, 'stream_chunk', { content: '\n' }, 2500), done);
});

test('errors, problems and notices the Output panel logs are told', () => {
  assert.deepEqual(shown(run([['error', { message: 'Provider refused the request\ndetails' }, 2000]])), {
    kind: 'error', tool: '', summary: '', detail: 'Provider refused the request',
  });
  assert.deepEqual(shown(run([['problem', { tool: 'compile_latex', message: 'Undefined control sequence' }, 2000]])), {
    kind: 'problem', tool: 'compile_latex', summary: '', detail: 'Undefined control sequence',
  });
  const notice = run([['warning', { message: 'Retrying the provider' }, 2000]]);
  assert.equal(notice.kind, 'notice');
  assert.equal(notice.detail, 'Retrying the provider');
  assert.equal(nextTurnActivity(notice, 'info', { message: '' }, 3000), notice);
});

test('compaction, teams, questions and delivered messages have sentences of their own', () => {
  assert.equal(run([['context_compaction', { phase: 'started' }, 2000]]).kind, 'compacting');
  assert.equal(run([['context_compaction', { phase: 'completed' }, 2000]]).kind, 'compacted');
  assert.deepEqual(shown(run([['context_compaction', { phase: 'failed', error: 'timeout' }, 2000]])), {
    kind: 'compaction_failed', tool: '', summary: '', detail: 'timeout',
  });
  assert.equal(run([['team_started', { title: 'Review' }, 2000]]).detail, 'Review');
  assert.equal(run([['team_finished', { title: 'Review' }, 2000]]).kind, 'team_finished');
  assert.deepEqual(shown(run([['input_request', { prompt: 'Overwrite intro.tex?' }, 2000]])), {
    kind: 'input', tool: '', summary: '', detail: 'Overwrite intro.tex?',
  });
  assert.equal(run([['user_message_delivered', { client_message_id: 'a' }, 2000]]).kind, 'delivered');
});

test('every kind has a sentence', () => {
  for (const kind of TURN_ACTIVITY_KINDS) {
    const { key } = describeTurnActivity({ ...createTurnActivity(0), kind }, 0);
    assert.ok(kind === 'started' || key !== 'started', `${kind} has no sentence`);
  }
});

test('repeating what the line already says keeps its clock and its state', () => {
  const thinking = run([['thought', { content: 'a' }, 2000]]);
  assert.equal(nextTurnActivity(thinking, 'thought', { content: 'b' }, 3000), thinking);
  // A new call of the same tool on the same arguments is the same entry.
  const call = run([['tool_call', { tool: 'read_file', summary: 'path=a' }, 2000]]);
  assert.equal(nextTurnActivity(call, 'tool_call', { tool: 'read_file', summary: 'path=a' }, 3000).since, 2000);
});

test('a new turn starts over and unrelated events change nothing', () => {
  const busy = run([['tool_call', { tool: 'run_command', summary: '' }, 2000]]);
  assert.equal(nextTurnActivity(busy, 'token_usage', { prompt_tokens: 5 }, 3000), busy);
  assert.equal(nextTurnActivity(busy, 'provider_wait', { waiting: true }, 3000), busy);
  const fresh = nextTurnActivity(busy, 'agent_started', {}, 4000);
  assert.deepEqual(shown(fresh), { kind: 'started', tool: '', summary: '', detail: '' });
  assert.deepEqual(fresh.calls, {});
  assert.equal(fresh.since, 4000);
});
