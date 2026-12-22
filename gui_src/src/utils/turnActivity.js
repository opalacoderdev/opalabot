// What the running turn is doing now, for the line the chat shows under the
// agent's header while it works (issue #3).
//
// The line is the Output panel's latest entry told as one sentence: "the model
// called the tool read_file", "the tool returned an error", "the model is
// thinking". Every kind below matches an event that `App.jsx:
// handleAgentEvent` logs in the Output panel; events the panel does not log
// leave the line as it is, and so do the engine's own narrations of a tool
// call (auxiliary thoughts), which repeat the tool events in other words.
//
// Tool events carry no call id. A result is told with the arguments of the
// latest call of the same tool, which is the call the Output panel shows just
// above it.

export const TURN_ACTIVITY_KINDS = [
  'started', 'thinking', 'writing',
  'tool_call', 'tool_done', 'tool_error', 'problem', 'error', 'notice',
  'compacting', 'compacted', 'compaction_failed',
  'team_started', 'team_finished', 'input', 'delivered',
];

// How long a tool call is told as "called" before the line says it is waiting
// for the tool's answer. Most tools answer well within it.
export const TOOL_CALL_FRESH_MS = 1500;

const BLANK = { tool: '', summary: '', detail: '' };

// The state of a turn that has just started.
export function createTurnActivity(now = Date.now()) {
  return { kind: 'started', ...BLANK, since: now, calls: {} };
}

// The first non-blank line of a message, for a line that has room for one.
function firstLine(text) {
  return String(text || '').split('\n').map(line => line.trim()).find(Boolean) || '';
}

// The state after one run event. `now` is the event's arrival time, in ms; it
// becomes `since` whenever what the line says changes, so the elapsed time it
// shows is that entry's.
export function nextTurnActivity(prev, event, data = {}, now = Date.now()) {
  const state = prev || createTurnActivity(now);
  switch (event) {
    case 'agent_started':
      return createTurnActivity(now);
    case 'tool_call': {
      const tool = String(data.tool || '?');
      const summary = String(data.summary || '');
      return show(state, { kind: 'tool_call', ...BLANK, tool, summary }, now, { ...state.calls, [tool]: summary });
    }
    case 'tool_result': {
      const tool = String(data.tool || '?');
      const summary = state.calls[tool] || '';
      return data.is_error
        ? show(state, { kind: 'tool_error', tool, summary, detail: firstLine(data.result) }, now)
        : show(state, { kind: 'tool_done', ...BLANK, tool, summary }, now);
    }
    case 'problem':
      return show(state, { kind: 'problem', ...BLANK, tool: String(data.tool || ''), detail: firstLine(data.message) }, now);
    case 'error':
      return show(state, { kind: 'error', ...BLANK, detail: firstLine(data.message) }, now);
    case 'info':
    case 'warning':
      if (!firstLine(data.message)) return state;
      return show(state, { kind: 'notice', ...BLANK, detail: firstLine(data.message) }, now);
    case 'thought':
      if (data.auxiliary || !String(data.content || '').trim()) return state;
      return show(state, { kind: 'thinking', ...BLANK }, now);
    case 'stream_chunk':
      if (!String(data.content || '').trim()) return state;
      return show(state, { kind: 'writing', ...BLANK }, now);
    case 'context_compaction': {
      const kind = data.phase === 'started' ? 'compacting'
        : data.phase === 'completed' ? 'compacted'
          : 'compaction_failed';
      return show(state, { kind, ...BLANK, detail: kind === 'compaction_failed' ? firstLine(data.error) : '' }, now);
    }
    case 'team_started':
      return show(state, { kind: 'team_started', ...BLANK, detail: String(data.title || '') }, now);
    case 'team_finished':
      return show(state, { kind: 'team_finished', ...BLANK, detail: String(data.title || '') }, now);
    case 'input_request':
      return show(state, { kind: 'input', ...BLANK, detail: firstLine(data.prompt) }, now);
    case 'user_message_delivered':
      return show(state, { kind: 'delivered', ...BLANK }, now);
    default:
      return state;
  }
}

function show(state, shown, now, calls = state.calls) {
  const same = state.kind === shown.kind
    && state.tool === shown.tool
    && state.summary === shown.summary
    && state.detail === shown.detail;
  if (same && calls === state.calls) return state;
  return { ...shown, since: same ? state.since : now, calls };
}

// How the line tells `activity` at `now`: the i18n key under
// `chatPanel.turnActivity`, its English default, and the text shown after the
// sentence in monospace (a call's arguments, or the message of an error). A
// tool call still unanswered after TOOL_CALL_FRESH_MS is waiting for it.
export function describeTurnActivity(activity, now = Date.now()) {
  const { kind, summary, detail } = activity;
  switch (kind) {
    case 'thinking': return { key: 'thinking', text: 'The model is thinking', extra: '' };
    case 'writing': return { key: 'writing', text: 'The model is writing the answer', extra: '' };
    case 'tool_call':
      return now - activity.since < TOOL_CALL_FRESH_MS
        ? { key: 'toolCall', text: 'The model called the tool {{tool}}', extra: summary }
        : { key: 'toolWaiting', text: 'Waiting for the answer of the tool {{tool}}', extra: summary };
    case 'tool_done':
      return { key: 'toolDone', text: 'The tool {{tool}} answered; the model is analyzing the result', extra: summary };
    case 'tool_error': return { key: 'toolError', text: 'The tool {{tool}} returned an error', extra: detail };
    case 'problem': return { key: 'problem', text: 'The tool {{tool}} reported a problem', extra: detail };
    case 'error': return { key: 'error', text: 'Error during the run', extra: detail };
    case 'notice': return { key: 'notice', text: '{{detail}}', extra: '' };
    case 'compacting': return { key: 'compacting', text: 'Compacting the conversation', extra: '' };
    case 'compacted': return { key: 'compacted', text: 'The conversation was compacted', extra: '' };
    case 'compaction_failed': return { key: 'compactionFailed', text: 'The automatic compaction failed', extra: detail };
    case 'team_started': return { key: 'teamStarted', text: 'The team "{{detail}}" started working', extra: '' };
    case 'team_finished': return { key: 'teamFinished', text: 'The team "{{detail}}" finished', extra: '' };
    case 'input': return { key: 'input', text: 'Waiting for your answer', extra: detail };
    case 'delivered': return { key: 'delivered', text: 'Your message was delivered to the agent', extra: '' };
    default: return { key: 'started', text: 'Starting the turn', extra: '' };
  }
}
