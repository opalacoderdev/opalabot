import test from 'node:test';
import assert from 'node:assert/strict';
import {
  agentLabelOf, agentName, approvalDetails, approvalView, builtInChats, chatAbilities, chatLabel, groupChoices, isExternalChat, jobProgress,
  mergeEvents, newChatAgent, readAnswer, setupAction, updateChats, visibleTasks, withChatTitle, withExternalChats,
} from '../externalChats.js';
import { lastLink } from '../terminalText.js';

const A = { id: 'a', name: 'A' };
const B = { id: 'b', name: 'B' };
const C = { id: 'ext:claude:1', name: 'C' };
const G = { id: 'ext:antigravity:2', name: '' };

test('without external chats every list is the very one that was given', () => {
  const list = [A, B];
  assert.equal(updateChats([A], list), list);
  assert.equal(updateChats(list, prev => prev), list);
  assert.equal(builtInChats(list), list);
  assert.equal(withExternalChats(list, []), list);
  assert.equal(approvalDetails({ prompt: 'Run?', arguments: { command: 'ls' } }).length, 0);
  assert.deepEqual(chatAbilities('a', []), { rename: true, remove: true, autoRename: true });
  assert.equal(chatLabel(A, 'Untitled'), 'A');
});

test('a list from the built-in store keeps the external chats, after its own', () => {
  assert.deepEqual(updateChats([A, C], [B, A]), [B, A, C]);
  assert.deepEqual(updateChats([A, C], []), [C]);
  assert.deepEqual(updateChats([A, C], prev => [G, ...prev]), [A, G, C]);
  assert.deepEqual(updateChats([A, C], prev => prev.filter(chat => chat.id !== C.id)), [A]);
  assert.deepEqual(withExternalChats([A, C], [G]), [A, G]);
  assert.deepEqual(withExternalChats([A, C], []), [A]);
});

test('an external chat names its agent and has the abilities that agent reports', () => {
  assert.ok(isExternalChat(C.id) && !isExternalChat('a') && !isExternalChat(undefined));
  assert.equal(agentLabelOf(C.id), 'Claude Code');
  assert.equal(agentLabelOf('a'), '');
  assert.equal(chatLabel(G, 'Untitled'), 'Antigravity CLI: Untitled');
  const agents = [{ id: 'claude', can_rename: true, can_delete: true }, { id: 'antigravity', can_rename: false, can_delete: false }];
  assert.deepEqual(chatAbilities(C.id, agents), { rename: true, remove: true, autoRename: false });
  assert.deepEqual(chatAbilities(G.id, agents), { rename: false, remove: false, autoRename: false });
  assert.deepEqual(chatAbilities(C.id), { rename: false, remove: false, autoRename: false });
  assert.deepEqual(withChatTitle([A, C], C.id, 'New')[1], { ...C, name: 'New', auto_title_pending: false });
  assert.deepEqual(withChatTitle([A], 'a', ''), [A]);
});

test('an approval shows the arguments its question does not quote', () => {
  const request = { prompt: 'Run `ls`?', choices: [], arguments: { command: 'ls', cwd: '/p', lines: [1] } };
  assert.deepEqual(approvalDetails(request).map(item => item.name), ['cwd', 'lines']);
});

test('an approval is presented by what the agent wants to do', () => {
  const file = { path: 'a.tex', created: false, passages: [{ before: [], after: [{ text: 'x', changed: false }] }] };
  const ask = extra => approvalView({ prompt: 'File a.tex', choices: [], agent: 'Agent', arguments: { Path: '/p/a.tex' }, ...extra });
  assert.equal(approvalView({ prompt: 'Run?' }), null);
  assert.equal(ask({ kind: 'edit', changes: [file] }).action, 'edit');
  assert.equal(ask({ kind: 'edit', changes: [{ ...file, created: true }] }).action, 'create');
  const run = ask({ kind: 'execute', changes: [], arguments: { CommandLine: 'git --version', WaitMsBeforeAsync: 5000 } });
  assert.deepEqual([run.action, run.command], ['run', 'git --version']);
  assert.match(run.technical, /WaitMsBeforeAsync/);
  // What cannot be said in plain words hides nothing.
  const other = ask({ kind: 'execute', changes: [], arguments: { script: 'ls -l' } });
  assert.deepEqual([other.action, other.details], ['other', [{ name: 'script', value: 'ls -l' }]]);
  assert.match(other.technical, /ls -l/);
  assert.equal(ask({ kind: 'edit', changes: [] }).action, 'other');
});

test('options are grouped and long task lists are cut around the open ones', () => {
  assert.deepEqual(groupChoices([{ group: 'x', value: 1 }, { group: 'x', value: 2 }, { value: 3 }]).map(g => g.choices.length), [2, 1]);
  const tasks = Array.from({ length: 10 }, (_, i) => ({ content: String(i), status: i < 5 ? 'completed' : 'pending' }));
  const { shown, hidden, done } = visibleTasks(tasks);
  assert.deepEqual([shown[0].content, shown.length, hidden, done], ['4', 6, 4, 5]);
});

test('the set-up reports its last step and offers one action', () => {
  const events = mergeEvents([{ n: 1, event: 'step', step: 'download_node' }], [
    { n: 1, event: 'step', step: 'download_node' }, { n: 2, event: 'progress', percent: 40 }]);
  assert.equal(events.length, 2);
  assert.deepEqual(jobProgress(events), { step: 'download_node', percent: 40, message: '' });
  assert.equal(setupAction('claude', { status: 'not_installed' }), 'install');
  assert.equal(setupAction('antigravity', { status: 'missing' }), 'install');
  assert.equal(setupAction('claude', { status: 'signed_out' }), 'sign_in');
  for (const status of ['ok', 'outdated', 'broken']) assert.equal(setupAction('claude', { status }), '');
});

test('a refusal carries the reason the server gave', async () => {
  const answer = (ok, body) => ({ ok, status: 409, json: async () => body });
  assert.deepEqual(await readAnswer(answer(true, { a: 1 })), { a: 1 });
  await assert.rejects(readAnswer(answer(false, { error: 'no', reason: 'r' })), { message: 'no', reason: 'r' });
});

test('an address wrapped over terminal rows is read whole', () => {
  assert.equal(lastLink([{ text: 'Open https://a.b/c' }, { text: 'def?x=1', isWrapped: true }, { text: 'done' }]), 'https://a.b/cdef?x=1');
});

test('a project names who starts its new chats, and an agent turned off is asked about', () => {
  assert.deepEqual(newChatAgent({}, true), { agent: '', blocked: false });
  assert.deepEqual(newChatAgent(null, false), { agent: '', blocked: false });
  assert.deepEqual(newChatAgent({ chat_agent: 'claude' }, true), { agent: 'claude', blocked: false });
  assert.deepEqual(newChatAgent({ chat_agent: 'claude' }, false), { agent: 'claude', blocked: true });
  assert.equal(agentName('antigravity'), 'Antigravity CLI');
});
