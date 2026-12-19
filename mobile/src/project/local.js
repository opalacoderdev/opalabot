/**
 * Chats that belong to no project and live only on this phone.
 *
 * They need no Google account: the app opens on them. The session has the
 * shape of a project's (session.js), so a turn and the chat screen work on
 * either; what it does not have is a `workspace` (there are no files) and
 * anywhere to upload to (`push` has nothing to do).
 *
 * The rows are kept in the journal's format (journal.js) under their own key.
 * Nobody else reads this journal, so — unlike a project's, which can only
 * grow — a chat in it can be renamed and deleted.
 */

import { buildConversation } from './conversation.js';
import { addActivity, addChat, addMessage, createJournal } from './journal.js';

/** Stands where a project's Drive folder id does: model choices, conversation ids. */
export const LOCAL_ROOT = 'local';
const JOURNAL_KEY = `journal:${LOCAL_ROOT}`;

export function createLocalSession({ kv, device }) {
  let journal = null;
  let loading = null;

  async function load() {
    if (!loading) {
      loading = kv.get(JOURNAL_KEY).then((stored) => { journal = stored || createJournal(device, ''); });
      // A failed read is tried again by the next caller instead of sticking.
      loading.catch(() => { loading = null; });
    }
    await loading;
  }

  async function mutate(change) {
    await load();
    // Read and replace with no await in between, so two changes in flight
    // cannot both start from the same journal.
    journal = change(journal);
    await kv.set(JOURNAL_KEY, journal);
  }

  return {
    workspace: null,
    async conversation() {
      await load();
      return buildConversation({ journals: [{ journal, own: true }] });
    },
    createChat: (chat) => mutate((current) => addChat(current, chat)),
    appendMessage: (message) => mutate((current) => addMessage(current, message)),
    appendActivity: (row) => mutate((current) => addActivity(current, row)),
    appendChat: ({ chat, messages = [], activity = [] }) => mutate((current) => {
      let next = addChat(current, chat);
      for (const message of messages) next = addMessage(next, message);
      for (const row of activity) next = addActivity(next, row);
      return next;
    }),
    renameChat: (id, name) => mutate((current) => ({
      ...current,
      chats: current.chats.map((chat) => (chat.id === id ? { ...chat, name } : chat)),
    })),
    deleteChat: (id) => mutate((current) => ({
      ...current,
      chats: current.chats.filter((chat) => chat.id !== id),
      messages: current.messages.filter((row) => row.chat_id !== id),
      activity: current.activity.filter((row) => row.chat_id !== id),
    })),
    async push() { return false; },
    async pendingUpload() { return false; },
    get problems() { return []; },
    get projectName() { return ''; },
  };
}
