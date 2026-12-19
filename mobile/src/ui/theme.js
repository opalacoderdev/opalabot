/**
 * The app's look: light, dark, or the phone's own setting.
 *
 * The stylesheet knows one attribute, `data-theme` on <html>. Settings live in
 * IndexedDB, which answers after the first paint, so the choice is mirrored in
 * localStorage and applied before React renders.
 */

import { SystemBars, SystemBarsStyle } from '@capacitor/core';
import { OpalaNative, isNative } from '../platform/native.js';

export const THEMES = ['light', 'dark', 'system'];
export const DEFAULT_THEME = 'light';
const STORAGE_KEY = 'opalabot.theme';
const DARK_QUERY = '(prefers-color-scheme: dark)';

let current = DEFAULT_THEME;

export function resolveTheme(theme, systemIsDark) {
  if (theme === 'system') return systemIsDark ? 'dark' : 'light';
  return theme === 'dark' ? 'dark' : 'light';
}

function paint() {
  const resolved = resolveTheme(current, Boolean(globalThis.matchMedia?.(DARK_QUERY).matches));
  document.documentElement.dataset.theme = resolved;
  if (isNative()) {
    // The clock and battery icons sit over the app's background.
    SystemBars.setStyle({ style: resolved === 'dark' ? SystemBarsStyle.Dark : SystemBarsStyle.Light }).catch(() => {});
  }
}

export function applyTheme(theme) {
  current = THEMES.includes(theme) ? theme : DEFAULT_THEME;
  try {
    localStorage.setItem(STORAGE_KEY, current);
  } catch {
    // Only the first paint of the next start depends on it.
  }
  // Native pieces (the list a <select> opens, the window behind the page)
  // follow the same choice.
  if (isNative()) OpalaNative.setNightMode({ mode: current }).catch(() => {}).then(paint);
  paint();
}

/** Before the first render: the last choice this device saw. */
export function startTheme() {
  let stored = '';
  try {
    stored = localStorage.getItem(STORAGE_KEY) || '';
  } catch {
    stored = '';
  }
  applyTheme(stored);
  globalThis.matchMedia?.(DARK_QUERY).addEventListener?.('change', paint);
}
