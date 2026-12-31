// The chats of Claude Code and Antigravity CLI beside the built-in ones
// (opalabot/external_chats.py, docs/specs/external_chats.md). One list holds
// both: the built-in chats first, as if the others were not there.

/** Sent when the setting or an agent's set-up changed, so that the chat list is read again. */
export const EXTERNAL_CHATS_EVENT = 'opalabot:external-chats-changed';

export const AGENT_LABELS = { claude: 'Claude Code', antigravity: 'Antigravity CLI' };

const PREFIX = 'ext:';

/**
 * Who starts a new chat of a project: `agent` is the external agent it names, or
 * '' for OpalaBot's. `blocked` says the project names one while external agents
 * are off: the caller asks the user, and never starts another agent silently.
 */
export function newChatAgent(project, enabled) {
  const agent = String(project?.chat_agent || '').trim();
  return { agent, blocked: Boolean(agent) && !enabled };
}

/** The label of an agent by its id. */
export const agentName = (agent) => AGENT_LABELS[agent] || agent;

/** Whether an external agent holds the chat: its id says so. */
export const isExternalChat = (chatId) => typeof chatId === 'string' && chatId.startsWith(PREFIX);

/** The name of the agent that answers in a chat; empty for the built-in one. */
export const agentLabelOf = (chatId) => (
  isExternalChat(chatId) ? AGENT_LABELS[chatId.split(':')[1]] || chatId.split(':')[1] : ''
);

export const builtInChats = (chats) => (
  chats.some(chat => isExternalChat(chat.id)) ? chats.filter(chat => !isExternalChat(chat.id)) : chats
);

const externalLast = (chats) => {
  const external = chats.filter(chat => isExternalChat(chat.id));
  return external.length ? [...builtInChats(chats), ...external] : chats;
};

/**
 * The chat list after `setChats(update)`. A list comes from the built-in store,
 * which does not know the external chats: it replaces only the built-in ones. A
 * function edits the whole list.
 */
export function updateChats(prev, update) {
  if (typeof update === 'function') return externalLast(update(prev));
  const external = prev.filter(chat => isExternalChat(chat.id));
  return external.length ? [...builtInChats(update), ...external] : update;
}

/** The chat list with *external* as its external chats. */
export function withExternalChats(prev, external) {
  const kept = builtInChats(prev);
  return external.length ? [...kept, ...external] : kept;
}

/** A chat's name in a list: with its agent when that is not the built-in one. */
export function chatLabel(chat, untitled) {
  const agent = agentLabelOf(chat.id);
  return agent ? `${agent}: ${chat.name || untitled}` : chat.name;
}

/** `chats` with the title the agent gave one of them. */
export function withChatTitle(chats, chatId, title) {
  if (!title) return chats;
  return chats.map(chat => (chat.id === chatId ? { ...chat, name: title, auto_title_pending: false } : chat));
}

/** What the user may do to a chat: everything to a built-in one, what its agent can to another. */
export function chatAbilities(chatId, agents = []) {
  if (!isExternalChat(chatId)) return { rename: true, remove: true, autoRename: true };
  const agent = agents.find(entry => entry.id === chatId.split(':')[1]);
  return { rename: Boolean(agent?.can_rename), remove: Boolean(agent?.can_delete), autoRename: false };
}

/** Consecutive choices of one group together, in the agent's order. */
export function groupChoices(choices) {
  const groups = [];
  for (const choice of choices || []) {
    const group = choice.group || '';
    const last = groups[groups.length - 1];
    if (last && last.group === group) last.choices.push(choice);
    else groups.push({ group, choices: [choice] });
  }
  return groups;
}

export const TASKS_SHOWN = 6;

/** The tasks worth showing: at most *limit*, from the last one finished on. */
export function visibleTasks(tasks, limit = TASKS_SHOWN) {
  const list = tasks || [];
  const done = list.filter(task => task.status === 'completed').length;
  const firstOpen = list.findIndex(task => task.status !== 'completed');
  const from = list.length <= limit ? 0
    : Math.min(Math.max((firstOpen === -1 ? list.length : firstOpen) - 1, 0), list.length - limit);
  const shown = list.slice(from, from + limit);
  return { shown, hidden: list.length - shown.length, done };
}

/**
 * The arguments of the call an external agent asks about, as text, without the
 * ones the question already quotes. Only its requests bring `choices`.
 */
export function approvalDetails(request) {
  if (!request?.choices) return [];
  return Object.entries(request.arguments || {})
    .map(([name, value]) => ({ name, value: typeof value === 'string' ? value : JSON.stringify(value, null, 2) }))
    .filter(({ value }) => value && !(request.prompt || '').includes(value));
}

/**
 * How the dialog presents what an external agent asks to do: `action` is 'edit',
 * 'create', 'run' or 'other', and `technical` is the raw call, which the dialog
 * folds away. An action it cannot say in plain words is 'other' and keeps its
 * arguments in sight (`details`). Null for a request of OpalaBot's own agent.
 */
export function approvalView(request) {
  if (!request?.choices) return null;
  const changes = request.changes || [];
  const args = request.arguments || {};
  const technical = Object.keys(args).length ? JSON.stringify(args, null, 2) : '';
  const base = { agent: request.agent || '', changes: [], command: '', note: request.note || '', details: [], technical };
  if (changes.some(file => file.passages.length > 0 || file.created)) {
    return { ...base, action: changes.every(file => file.created) ? 'create' : 'edit', changes };
  }
  // Antigravity CLI's name for it, then Claude Code's.
  const command = request.kind === 'execute' ? args.CommandLine || args.command : '';
  if (typeof command === 'string' && command) return { ...base, action: 'run', command };
  return { ...base, action: 'other', note: '', details: approvalDetails(request) };
}

/** An endpoint's answer, or an Error with the server's own message. */
export async function readAnswer(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(data.error || `HTTP ${response.status}`), { reason: data.reason });
  return data;
}

// ─── Setting the agents up (opalabot/agent_setup.py) ─────────────────────────

/** Events already held plus the new ones of a poll, without repeats. */
export function mergeEvents(held, incoming) {
  const last = held.length ? held[held.length - 1].n : 0;
  const fresh = (incoming || []).filter(event => event.n > last);
  return fresh.length ? [...held, ...fresh] : held;
}

/** The last step and progress in *events*, for one line under a running job. */
export function jobProgress(events) {
  let step = '';
  let percent = null;
  let message = '';
  for (const event of events || []) {
    if (event.event === 'step') { step = event.step; percent = null; message = ''; }
    else if (event.event === 'progress') percent = event.percent ?? null;
    else if (event.event === 'log') message = event.message;
  }
  return { step, percent, message };
}

/** Which button an agent's row offers: 'install', 'sign_in', or '' when there is none. */
export function setupAction(agent, state) {
  if (state?.status === 'signed_out') return 'sign_in';
  if (state?.status === 'missing' || (agent === 'claude' && state?.status === 'not_installed')) return 'install';
  return '';
}
