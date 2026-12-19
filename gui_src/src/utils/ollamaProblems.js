/**
 * The warnings for models just registered that Ollama will refuse
 * (opalabot/ollama_model_check.py), one per line.
 *
 * Models without tool support share one sentence, since the way out is the
 * same; a model Ollama cannot open gets its own, with Ollama's message.
 */
export function ollamaProblemMessages(problems, t) {
  const list = problems || [];
  const withoutTools = list.filter(item => item.problem === 'no_tools').map(item => item.name);
  const messages = [];
  if (withoutTools.length) {
    messages.push(t('editModelsModal.withoutTools', { count: withoutTools.length, names: withoutTools.join(', ') }));
  }
  for (const item of list) {
    if (item.problem === 'unreadable') {
      messages.push(t('editModelsModal.unreadableModel', { name: item.name, detail: item.detail }));
    }
  }
  return messages;
}
