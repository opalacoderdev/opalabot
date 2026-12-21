// The window the chat panel's context indicator (the battery) draws against.
//
// The backend resolves the window the chat on screen runs against now -- its
// model, the project's settings, the catalog entry (`chat_context_window` in
// opalabot/memgpt_runtime.py) -- and reports it both on a measurement
// (`context_usage.context_window`) and on its own (`context_window`), since a
// chat that never ran has a window too. A live `token_usage` event carries the
// window of the turn that is running.

// The window to draw, in tokens; 0 means unknown (a model on "Auto" whose
// provider reported none), which the panel shows as "used / ?".
//
// `usage` is the panel's measurement (`{ contextWindow, ... }`) or null;
// `chatWindow` the backend's window for this chat, or null before it answered.
// Only then is the project's own resolved window used. Never a guessed size: a
// battery drawn against an invented window reads as a real limit.
export function contextWindowForPanel(usage, chatWindow, project) {
  if (usage || chatWindow !== null) {
    return usage?.contextWindow || chatWindow || 0;
  }
  return parseInt(
    project?.model_params?.num_ctx
      || project?.agent_params?.max_context_tokens
      || project?.effective_num_ctx
      || 0,
    10,
  ) || 0;
}

// What sizes the chat's window, as one comparable string: the chat's resolved
// orchestrator model, that model's catalog entry, and the project's own window
// settings. When it changes under the same chat the indicator must be read
// again -- a model picked for the chat, a project edit, an edited catalog
// entry or a new global default -- instead of waiting for the next message.
export function contextWindowConfigKey(chatModel, globalModels, project) {
  const model = String(chatModel || '');
  return JSON.stringify([
    model,
    (globalModels || []).find(entry => entry?.id === model) || null,
    project?.model_params?.num_ctx ?? null,
    project?.model_params?.max_context_tokens ?? null,
  ]);
}
