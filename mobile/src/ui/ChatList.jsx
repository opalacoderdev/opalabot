import React, { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { MessageCircle, MoreVertical, Plus, Search, TerminalSquare } from 'lucide-react';
import Avatar from './Avatar.jsx';
import { dayGroup, shortWhen } from './when.js';

const SEARCH_FROM = 6;
const GROUPS = ['today', 'yesterday', 'week', 'older'];

/**
 * Conversations, newest first, under the day they were last used. `header`
 * takes the place of the New chat button; `onMore` adds a ⋮ to each row.
 */
export default function ChatList({ conversation, selectedId = null, onOpen, onNew, onMore = null, header = null }) {
  const { t, i18n } = useTranslation();
  const [query, setQuery] = useState('');
  const chats = conversation?.chats;
  const searchable = (chats?.length || 0) >= SEARCH_FROM;
  const needle = searchable ? query.trim().toLowerCase() : '';
  const groups = useMemo(() => {
    const found = (chats || []).filter((chat) => !needle || chat.name.toLowerCase().includes(needle)
      || chat.messages.some((message) => String(message.content).toLowerCase().includes(needle)));
    return GROUPS
      .map((id) => ({ id, chats: found.filter((chat) => dayGroup(chat.updated_at) === id) }))
      .filter((group) => group.chats.length);
  }, [chats, needle]);

  const top = header || (
    <div className="pad">
      <button type="button" className="primary wide" onClick={onNew}><Plus size={18} /> {t('chats.new')}</button>
    </div>
  );
  if (!conversation) return <>{top}<p className="muted pad">{t('app.loading')}</p></>;
  return (
    <>
      {top}
      {searchable && (
        <label className="search">
          <Search size={18} aria-hidden="true" />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t('chats.search')}
            aria-label={t('chats.search')}
            autoCapitalize="off"
          />
        </label>
      )}
      {chats.length === 0 && <p className="muted pad centered">{t('chats.empty')}</p>}
      {chats.length > 0 && groups.length === 0 && <p className="muted pad centered">{t('chats.noMatch')}</p>}
      {groups.map((group) => (
        <section key={group.id}>
          <h2 className="group-title">{t(`chats.group.${group.id}`)}</h2>
          <ul className="list">
            {group.chats.map((chat) => {
              const last = chat.messages[chat.messages.length - 1];
              return (
                <li key={chat.id}>
                  <button type="button" className={`row${chat.id === selectedId ? ' selected' : ''}`} onClick={() => onOpen(chat.id)}>
                    <Avatar name={chat.name} seed={chat.id} Icon={chat.external ? TerminalSquare : MessageCircle} />
                    <span className="row-main">
                      <span className="row-title">
                        {chat.name}
                        {chat.external && <span className="badge">{chat.external.label}</span>}
                      </span>
                      <span className="row-sub ellipsis">
                        {last ? String(last.content).replace(/\s+/g, ' ').slice(0, 120) : t('chats.messages', { count: 0 })}
                      </span>
                    </span>
                    <span className="row-meta">{shortWhen(chat.updated_at, i18n.language)}</span>
                  </button>
                  {onMore && (
                    <button type="button" className="icon row-more" onClick={() => onMore(chat)} aria-label={t('chats.options', { name: chat.name })}>
                      <MoreVertical size={18} />
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </>
  );
}
