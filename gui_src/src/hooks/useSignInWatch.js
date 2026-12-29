import { useCallback, useEffect, useRef } from 'react';

export const SIGN_IN_POLL_MS = 4000;
export const SIGN_IN_WAIT_MS = 10 * 60 * 1000;

/**
 * Waits for the sign-in the user is making in a terminal, which reports to
 * nobody: the program is asked, for a while, whether it has a user now.
 *
 * `watch(agent)` starts; `onSignedIn(agent)` runs once, and returning false (a
 * turn is running) has it asked again at the next round.
 */
export function useSignInWatch(onSignedIn) {
  const timerRef = useRef(0);
  const onSignedInRef = useRef(onSignedIn);
  onSignedInRef.current = onSignedIn;

  const watch = useCallback((agent) => {
    clearTimeout(timerRef.current);
    const until = Date.now() + SIGN_IN_WAIT_MS;
    const ask = async () => {
      const mine = timerRef.current;
      const answer = await fetch(`/api/external-chats/setup/signed-in?agent=${encodeURIComponent(agent)}`)
        .then((res) => (res.ok ? res.json() : null))
        .catch(() => null);
      if (mine !== timerRef.current) return; // another sign-in was started, or the window is gone
      if (answer?.ok && onSignedInRef.current(agent) !== false) return;
      if (Date.now() < until) timerRef.current = setTimeout(ask, SIGN_IN_POLL_MS);
    };
    timerRef.current = setTimeout(ask, SIGN_IN_POLL_MS);
  }, []);

  useEffect(() => () => { clearTimeout(timerRef.current); timerRef.current = 0; }, []);
  return watch;
}
