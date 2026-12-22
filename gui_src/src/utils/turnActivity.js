// What the running turn is doing now, for the line the chat shows under the
// agent's header while it works (issue #3): waiting for the model, thinking,
// writing, running a tool, compacting the context, or a team at work.
//
// The kinds and the events that set them are the terminal's
// (`TerminalEventRenderer.activity` in opalabot/cli_render.py), so the window
// and the CLI describe a turn in the same words. One difference: tool events
// carry no call id, and a turn can have several calls in flight (a batch, or
// read-only subagents running beside the orchestrator), so the calls still
// running are kept in order and a result only takes back the oldest call of
// its own tool. While any call runs, the line names the newest one -- the model
// is not thinking or writing while it waits for its tools.
//
// Most tools return in milliseconds, so a line that named only the call
// running right now would flash it for a frame and fall back to waiting. Once
// the last call returns, the waiting line keeps naming that call (`tool` and
// `summary` set on a `waiting` state) until the model answers -- thinking or
// writing -- or something else takes the turn over. The terminal needs none of
// this: it prints every call on a line of its own.

export const TURN_ACTIVITY_KINDS = ['waiting', 'thinking', 'writing', 'tool', 'compacting', 'team'];

// The state of a turn that has just started.
export function createTurnActivity(now = Date.now()) {
  return { kind: 'waiting', tool: '', summary: '', title: '', since: now, pending: [] };
}

// The state after one run event. `now` is the event's arrival time, in ms; it
// becomes `since` whenever what the line says changes, so the elapsed time it
// shows is that operation's.
export function nextTurnActivity(prev, event, data = {}, now = Date.now()) {
  const state = prev || createTurnActivity(now);
  switch (event) {
    case 'agent_started':
      return createTurnActivity(now);
    case 'tool_call': {
      const call = { tool: String(data.tool || '?'), summary: String(data.summary || '') };
      return show(state, { kind: 'tool', ...call, title: '' }, [...state.pending, call], now);
    }
    case 'tool_result': {
      const tool = String(data.tool || '?');
      const index = state.pending.findIndex(call => call.tool === tool);
      const pending = index < 0 ? state.pending : state.pending.filter((_, i) => i !== index);
      const done = index < 0 ? { tool, summary: '' } : state.pending[index];
      return idle(state, { kind: 'waiting', ...done, title: '' }, pending, now);
    }
    case 'thought':
      // Narration the engine writes itself is not the model reasoning.
      if (data.auxiliary) return state;
      return idle(state, { kind: 'thinking', tool: '', summary: '', title: '' }, state.pending, now);
    case 'stream_chunk':
      if (!String(data.content || '').trim()) return state;
      return idle(state, { kind: 'writing', tool: '', summary: '', title: '' }, state.pending, now);
    case 'provider_wait':
      // Still waiting on the model: the call it returned from stays named.
      if (state.kind === 'waiting') return state;
      return idle(state, { kind: 'waiting', tool: '', summary: '', title: '' }, state.pending, now);
    case 'context_compaction':
      return idle(state, {
        kind: data.phase === 'started' ? 'compacting' : 'waiting', tool: '', summary: '', title: '',
      }, state.pending, now);
    case 'team_started':
      return idle(state, { kind: 'team', tool: '', summary: '', title: String(data.title || '') }, state.pending, now);
    case 'team_finished':
      return idle(state, { kind: 'waiting', tool: '', summary: '', title: '' }, state.pending, now);
    default:
      return state;
  }
}

// `shown` unless a tool call is still running, in which case the newest one.
function idle(state, shown, pending, now) {
  if (pending.length) {
    const newest = pending[pending.length - 1];
    return show(state, { kind: 'tool', tool: newest.tool, summary: newest.summary, title: '' }, pending, now);
  }
  return show(state, shown, pending, now);
}

function show(state, shown, pending, now) {
  const same = state.kind === shown.kind
    && state.tool === shown.tool
    && state.summary === shown.summary
    && state.title === shown.title;
  if (same && pending === state.pending) return state;
  return { ...shown, since: same ? state.since : now, pending };
}
