import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, ChevronDown, Circle, CircleDot, Loader2, Plus, Settings2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { agentName, groupChoices, visibleTasks } from '../utils/externalChats.js';

/**
 * The settings of a chat held by an agent CLI: one selector per option the
 * agent publishes (model, effort, mode...), with the agent's own names.
 */
export function AgentOptionsToolbar({ options = [], disabled = false, onChange }) {
  const [saving, setSaving] = useState('');
  const change = async (option, value) => {
    setSaving(option.id);
    try {
      await onChange(option.id, value);
    } finally {
      setSaving('');
    }
  };
  if (options.length === 0) return null;
  return (
    <div className="vscode-chat-toolbar" style={{ display: 'flex', gap: '8px', padding: '6px 10px', flexWrap: 'wrap' }}>
      {options.map((option) => (
        <label
          key={option.id}
          title={option.description}
          style={{ display: 'flex', alignItems: 'center', gap: '4px', fontSize: '11px', minWidth: 0 }}
        >
          {option.category === 'model' && <Settings2 size={12} style={{ color: 'var(--vscode-descriptionForeground)' }} />}
          <span style={{ color: 'var(--vscode-descriptionForeground)', whiteSpace: 'nowrap' }}>{option.name}:</span>
          {option.type === 'boolean' ? (
            <input
              type="checkbox"
              checked={option.value === true}
              disabled={disabled || saving === option.id}
              onChange={(event) => change(option, event.target.checked)}
            />
          ) : (
            <select
              className="vscode-settings-input"
              value={option.value}
              disabled={disabled || saving === option.id}
              onChange={(event) => change(option, event.target.value)}
              style={{ maxWidth: '200px', textOverflow: 'ellipsis', padding: '2px 18px 2px 4px', fontSize: '11px', height: '22px' }}
            >
              {groupChoices(option.choices).map(({ group, choices }) => {
                const items = choices.map((choice) => (
                  <option key={choice.value} value={choice.value} title={choice.description}>{choice.name}</option>
                ));
                return group ? <optgroup key={group} label={group}>{items}</optgroup> : items;
              })}
            </select>
          )}
        </label>
      ))}
    </div>
  );
}

const TASK_ICONS = { completed: CheckCircle2, in_progress: CircleDot, pending: Circle };

/** The agent's task list for the running turn. */
export function AgentTaskList({ tasks = [] }) {
  const { t } = useTranslation();
  const { shown, hidden, done } = visibleTasks(tasks);
  if (tasks.length === 0) return null;
  return (
    <div style={{ padding: '6px 10px', borderTop: '1px solid var(--vscode-border)', fontSize: '11px' }}>
      <div style={{ color: 'var(--vscode-descriptionForeground)', marginBottom: '4px' }}>
        {t('externalChats.tasks', 'Tasks ({{done}} of {{total}} done)', { done, total: tasks.length })}
      </div>
      {shown.map((task, index) => {
        const Icon = TASK_ICONS[task.status] || Circle;
        return (
          <div key={index} style={{ display: 'flex', alignItems: 'center', gap: '6px', opacity: task.status === 'completed' ? 0.6 : 1 }}>
            <Icon size={12} aria-label={task.status} style={{ flexShrink: 0, color: task.status === 'pending' ? undefined : 'var(--vscode-fg-teal)' }} />
            <span>{task.content}</span>
          </div>
        );
      })}
      {hidden > 0 && (
        <div style={{ color: 'var(--vscode-descriptionForeground)' }}>
          {t('externalChats.tasksMore', 'and {{count}} more', { count: hidden })}
        </div>
      )}
    </div>
  );
}

const MENU_ITEM = { display: 'block', width: '100%', textAlign: 'left', padding: '4px 10px', background: 'transparent', color: 'var(--vscode-foreground)', border: 'none' };

/**
 * "+" of the chats while external agents can answer: it asks which one starts
 * the chat. Without any, the panels keep their own plain button. When the project
 * names an agent for its new chats, "+" starts one with it and the arrow asks.
 */
export function NewChatMenu({ external, onNewBuiltInChat, disabled = false, color }) {
  const { t } = useTranslation();
  const [isOpen, setIsOpen] = useState(false);
  const rootRef = useRef(null);
  useEffect(() => {
    if (!isOpen) return undefined;
    const close = (e) => {
      if (e.type === 'keydown' ? e.key === 'Escape' : !rootRef.current?.contains(e.target)) setIsOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close); };
  }, [isOpen]);
  const label = t('chatSidebar.newChat', 'New Chat');
  const preferred = external.defaultAgent;
  const buttonStyle = { background: 'transparent', border: 'none', cursor: 'pointer', color, display: 'flex', alignItems: 'center', padding: '2px' };
  const directLabel = preferred ? t('externalChats.newChatWith', 'New chat with {{agent}}', { agent: agentName(preferred) }) : '';
  const menuLabel = preferred ? t('externalChats.chooseAgent', 'New chat with another agent') : label;
  const item = (key, text, onClick, title) => (
    <button key={key} type="button" role="menuitem" className="vscode-button" style={MENU_ITEM} title={title} onClick={() => { setIsOpen(false); onClick(); }}>
      {text}
    </button>
  );
  return (
    <div ref={rootRef} style={{ position: 'relative', display: 'flex' }}>
      {preferred && (
        <button
          type="button"
          onClick={() => { setIsOpen(false); external.onNewChat(preferred); }}
          disabled={disabled || external.isCreating}
          title={directLabel}
          aria-label={directLabel}
          style={buttonStyle}
        >
          {external.isCreating ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
        </button>
      )}
      <button
        type="button"
        onClick={() => setIsOpen(open => !open)}
        disabled={disabled || external.isCreating}
        title={menuLabel}
        aria-label={menuLabel}
        aria-haspopup="menu"
        aria-expanded={isOpen}
        style={buttonStyle}
      >
        {preferred ? <ChevronDown size={12} /> : external.isCreating ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
      </button>
      {isOpen && (
        <div
          role="menu"
          aria-label={label}
          style={{ position: 'absolute', top: '100%', right: 0, zIndex: 60, minWidth: '200px', background: 'var(--vscode-menu-background, var(--vscode-editor-bg))', border: '1px solid var(--vscode-border)', boxShadow: '0 2px 8px rgba(0,0,0,0.3)', padding: '4px 0', fontSize: '12px' }}
        >
          {item('built-in', t('externalChats.newChatWith', 'New chat with {{agent}}', { agent: 'OpalaBot' }), onNewBuiltInChat)}
          {external.agents.map(agent => item(
            agent.id, t('externalChats.newChatWith', 'New chat with {{agent}}', { agent: agent.label }), () => external.onNewChat(agent.id),
          ))}
          {external.problems.map(problem => item(
            problem.id, t('externalChats.agentUnavailable', '{{agent}} is not available…', { agent: problem.label }),
            () => external.onShowProblem(problem), problem.error,
          ))}
        </div>
      )}
    </div>
  );
}
