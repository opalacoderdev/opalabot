import { useEffect, useRef } from 'react';

/**
 * What the Back button (Android's, or Escape on a hardware keyboard) does.
 *
 * Whatever can be left — a sheet, an open chat, a folder, a tab — registers
 * while it is open; Back leaves the one opened last. With nothing to leave,
 * `pressBack` answers false and the app decides (App.jsx puts it in the
 * background, as Android does with a first screen).
 */
const open = [];

export function pressBack() {
  const last = open[open.length - 1];
  if (!last) return false;
  last.current();
  return true;
}

/** Register `leave` and return the function that takes it back. */
export function registerBack(entry) {
  open.push(entry);
  return () => {
    const index = open.lastIndexOf(entry);
    if (index >= 0) open.splice(index, 1);
  };
}

export function useBack(active, leave) {
  const entry = useRef(leave);
  entry.current = leave;
  useEffect(() => (active ? registerBack(entry) : undefined), [active]);
}
