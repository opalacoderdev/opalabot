import test from 'node:test';
import assert from 'node:assert/strict';
import { createAgentTools } from '../../agent/toolset.js';
import { createMemoryKv } from '../../platform/kv.js';
import { LOCAL_ROOT, createLocalSession } from '../local.js';
import { effectiveModel, defaultSettings, withModelChoice, withoutChat } from '../settings.js';
import { branchChat, runChatTurn } from '../turn.js';

const device = { id: 'dev-1', name: 'Pixel' };

function answering(text, seen = []) {
  return async (request) => {
    seen.push(request);
    request.onText(text);
    return { content: text, reasoning: '', toolCalls: [] };
  };
}

const turn = (session, options) => runChatTurn({
  session, chat: null, tools: [], approve: async () => true, today: '2026-12-18', device, ...options,
});

test('a chat needs no project and no Drive, and survives a restart', async () => {
  const kv = createMemoryKv();
  const session = createLocalSession({ kv, device });
  assert.deepEqual((await session.conversation()).chats, []);
  const result = await turn(session, { text: 'What is an opal?', complete: answering('A gemstone.') });
  assert.equal(result.uploaded, true, 'there is nothing waiting for an upload');

  const reopened = createLocalSession({ kv, device });
  const [chat] = (await reopened.conversation()).chats;
  assert.equal(chat.name, 'What is an opal?');
  assert.deepEqual(chat.messages.map((m) => [m.role, m.content]), [['user', 'What is an opal?'], ['assistant', 'A gemstone.']]);
  assert.equal(await reopened.pendingUpload(), false);
});

test('outside a project the model is offered the web only, and told so', async () => {
  const session = createLocalSession({ kv: createMemoryKv(), device });
  const tools = createAgentTools({ workspace: session.workspace, transport: async () => {}, getSearch: async () => null });
  assert.deepEqual(tools.map((tool) => tool.name).sort(), ['fetch_page', 'web_search']);
  const seen = [];
  await turn(session, { text: 'hi', tools, complete: answering('hello', seen) });
  const prompt = seen[0].messages[0].content;
  assert.match(prompt, /belongs to no project/);
  assert.doesNotMatch(prompt, /Project:|undefined|propose edits/);
});

test('a chat is renamed and deleted, with its rows; the others stay', async () => {
  const session = createLocalSession({ kv: createMemoryKv(), device });
  const first = (await turn(session, { text: 'one', complete: answering('1') })).chat;
  const second = (await turn(session, { text: 'two', complete: answering('2') })).chat;
  await session.renameChat(first.id, 'Renamed');
  assert.equal((await session.conversation()).chats.find((chat) => chat.id === first.id).name, 'Renamed');
  await session.deleteChat(first.id);
  const { chats } = await session.conversation();
  assert.deepEqual(chats.map((chat) => chat.id), [second.id]);
  assert.deepEqual(chats[0].messages.map((m) => m.content), ['two', '2']);
});

test('changes made while the journal is still being read are all kept', async () => {
  const kv = createMemoryKv();
  const session = createLocalSession({ kv, device });
  await Promise.all(['a', 'b', 'c'].map((id) => session.createChat({ id, name: id, created_at: '2026-12-18T10:00:00.000000+00:00' })));
  assert.equal((await createLocalSession({ kv, device }).conversation()).chats.length, 3);
});

test('a read that failed is tried again', async () => {
  const kv = createMemoryKv();
  let failures = 1;
  const session = createLocalSession({
    kv: { ...kv, get: async (key) => { if (failures) { failures -= 1; throw new Error('storage busy'); } return kv.get(key); } },
    device,
  });
  await assert.rejects(session.conversation(), /storage busy/);
  assert.deepEqual((await session.conversation()).chats, []);
});

test('a branch works as in a project', async () => {
  const session = createLocalSession({ kv: createMemoryKv(), device });
  await turn(session, { text: 'one', complete: answering('1') });
  const [chat] = (await session.conversation()).chats;
  const branch = await branchChat({ session, messages: chat.messages.slice(0, 1), name: 'branch', device });
  await turn(session, { chat: branch, retry: true, complete: answering('another 1') });
  const found = (await session.conversation()).chats.find((candidate) => candidate.id === branch.id);
  assert.deepEqual(found.messages.map((m) => m.content), ['one', 'another 1']);
});

test('the last model picked outside a project starts the next chat there; a deleted chat leaves no pick behind', () => {
  const choice = { connectionId: 'c1', model: 'm1' };
  const settings = withModelChoice(defaultSettings(), LOCAL_ROOT, 'chat-1', choice);
  assert.deepEqual(effectiveModel(settings, LOCAL_ROOT, null, {}), { kind: 'choice', choice });
  assert.deepEqual(effectiveModel(settings, 'some-project', null, {}), { kind: 'project', modelId: '' });
  const cleaned = withoutChat(settings, 'chat-1');
  assert.deepEqual(cleaned.chatModels, {});
  assert.deepEqual(cleaned.projectModels, settings.projectModels);
});
