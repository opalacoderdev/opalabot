// The layout each project was last left in (issue #1).
//
// Switching projects or reloading the window used to put every project back in
// the IDE layout, so a project worked on in the studio or the CLI layout had to
// be switched by hand each time. The layout on screen is stored per project in
// the backend-owned preferences (`layout.project.<name>`, utils/preferences.js)
// and restored when that project is opened again. A project with nothing
// stored, or with a name this version no longer knows, opens in the IDE
// layout, the default.

import { LAYOUT_MODES } from './layoutModes.js';
import { preferenceStorage } from './preferences.js';

export const DEFAULT_PROJECT_LAYOUT = 'ide';

const LAYOUT_MODE_SET = new Set(LAYOUT_MODES);

export const projectLayoutStorageKey = (projectName) => `layout.project.${projectName}`;

// The backend refuses a whole batch of preferences holding a longer key
// (opalabot/ui_settings.py: CLIENT_PREF_KEY_MAX_CHARS), and the batch is then
// retried with every later change. A project whose key would not fit keeps its
// layout for the session only.
const PREF_KEY_MAX_CHARS = 200;

const storableKey = (projectName) => {
  const key = projectLayoutStorageKey(projectName);
  return key.length <= PREF_KEY_MAX_CHARS ? key : null;
};

// The backend-owned preference store (see utils/preferences.js).
const defaultStorage = () => preferenceStorage;

/** The layout `projectName` was last left in, or the default one. */
export const readProjectLayout = (projectName, storage = defaultStorage()) => {
  if (!projectName) return DEFAULT_PROJECT_LAYOUT;
  let stored = null;
  try {
    stored = storage?.getItem(projectLayoutStorageKey(projectName)) ?? null;
  } catch (_) {
    stored = null;
  }
  return LAYOUT_MODE_SET.has(stored) ? stored : DEFAULT_PROJECT_LAYOUT;
};

/** Remember `mode` as the layout of `projectName`. Unknown layouts are not stored. */
export const writeProjectLayout = (projectName, mode, storage = defaultStorage()) => {
  const key = projectName ? storableKey(projectName) : null;
  if (!key || !LAYOUT_MODE_SET.has(mode)) return;
  try {
    if (storage?.getItem(key) === mode) return;
    storage?.setItem(key, mode);
  } catch (_) {
    // The store can be unavailable; the layout then lasts for the session only.
  }
};

/** Forget the layout of a project that no longer exists. */
export const forgetProjectLayout = (projectName, storage = defaultStorage()) => {
  if (!projectName) return;
  try {
    storage?.removeItem(projectLayoutStorageKey(projectName));
  } catch (_) {
    // Nothing to forget in a store that cannot be reached.
  }
};

/**
 * What to do with the layout after a render, given the project it was last
 * handled for (`handledProject`), the project now open and the layout on
 * screen:
 *
 *   - `{ restore: mode }` when another project has just been opened: enter
 *     that project's own layout. The layout on screen still belongs to the
 *     previous project, so it is not stored for the new one.
 *   - `{ store: mode }` when the layout changed inside the same project.
 *   - `{}` when no project is open.
 */
export function projectLayoutStep({ handledProject, projectName, layoutMode, storage = defaultStorage() }) {
  if (!projectName) return {};
  if (handledProject !== projectName) return { restore: readProjectLayout(projectName, storage) };
  return { store: layoutMode };
}
