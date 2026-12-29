import { useCallback, useEffect, useRef, useState } from 'react';
import { AGENT_LABELS, EXTERNAL_CHATS_EVENT, readAnswer } from '../utils/externalChats.js';

/**
 * The external agents of the chat for the open project: whether they are on,
 * which can answer, and their chats, handed to *onChats*. While the setting is
 * off, only the setting is asked for.
 */
export default function useExternalChats({ projectName, onChats, onError }) {
  const [enabled, setEnabled] = useState(false);
  const [agents, setAgents] = useState([]);
  const [problems, setProblems] = useState([]);
  const [revision, setRevision] = useState(0);
  const callbacks = useRef({});
  callbacks.current = { onChats, onError };
  const projectRef = useRef(projectName);
  projectRef.current = projectName;

  useEffect(() => {
    let left = false;
    const read = () => fetch('/api/external-chats/settings')
      .then(readAnswer)
      .then(({ enabled: on }) => { if (!left) { setEnabled(on === true); setRevision(n => n + 1); } })
      .catch((err) => { if (!left) callbacks.current.onError(err.message); });
    read();
    window.addEventListener(EXTERNAL_CHATS_EVENT, read);
    return () => { left = true; window.removeEventListener(EXTERNAL_CHATS_EVENT, read); };
  }, []);

  const refresh = useCallback(async () => {
    if (!enabled || !projectName) return;
    try {
      const data = await readAnswer(await fetch(`/api/external-chats/list?project_name=${encodeURIComponent(projectName)}&t=${Date.now()}`));
      if (projectRef.current !== projectName) return;
      setAgents(data.agents);
      setProblems(data.problems);
      callbacks.current.onChats(data.chats);
      data.problems.forEach(problem => callbacks.current.onError(`${problem.label}: ${problem.error}`));
    } catch (err) {
      if (projectRef.current !== projectName) return;
      // No agent could even be asked: the "+" menu says so, not only the log.
      setAgents([]);
      setProblems([{ id: 'all', label: Object.values(AGENT_LABELS).join(', '), error: err.message }]);
      callbacks.current.onError(err.message);
    }
  }, [enabled, projectName]);

  // Another project, or the setting turned off: the chats of before are not of here.
  useEffect(() => {
    setAgents([]);
    setProblems([]);
    callbacks.current.onChats([]);
    refresh();
  }, [refresh, revision]);

  return { enabled, agents, problems, refresh };
}

