import test from 'node:test';
import assert from 'node:assert/strict';

import {
  DEFAULT_PROJECT_LAYOUT, forgetProjectLayout, projectLayoutStep, projectLayoutStorageKey,
  readProjectLayout, writeProjectLayout,
} from '../projectLayout.js';

const memoryStorage = (entries = {}) => {
  const map = new Map(Object.entries(entries));
  return {
    map,
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => { map.set(key, String(value)); },
    removeItem: (key) => { map.delete(key); },
  };
};

test('a project with nothing stored opens in the IDE layout (issue #1)', () => {
  assert.equal(DEFAULT_PROJECT_LAYOUT, 'ide');
  assert.equal(readProjectLayout('livro', memoryStorage()), 'ide');
  assert.equal(readProjectLayout('', memoryStorage()), 'ide');
});

test('each project keeps its own layout', () => {
  const storage = memoryStorage();
  writeProjectLayout('livro', 'studio', storage);
  writeProjectLayout('scripts', 'cli', storage);
  assert.equal(readProjectLayout('livro', storage), 'studio');
  assert.equal(readProjectLayout('scripts', storage), 'cli');
  assert.equal(storage.map.get(projectLayoutStorageKey('livro')), 'studio');
});

test('a layout name this version does not know falls back to the default', () => {
  const storage = memoryStorage({ [projectLayoutStorageKey('livro')]: 'gone' });
  assert.equal(readProjectLayout('livro', storage), 'ide');
  writeProjectLayout('livro', 'gone-too', storage);
  assert.equal(storage.map.get(projectLayoutStorageKey('livro')), 'gone');
});

test('storing the layout already stored writes nothing', () => {
  const storage = memoryStorage({ [projectLayoutStorageKey('livro')]: 'study' });
  let writes = 0;
  const counting = { ...storage, setItem: (k, v) => { writes += 1; storage.setItem(k, v); } };
  writeProjectLayout('livro', 'study', counting);
  assert.equal(writes, 0);
});

test('a deleted project forgets its layout', () => {
  const storage = memoryStorage({ [projectLayoutStorageKey('livro')]: 'cli' });
  forgetProjectLayout('livro', storage);
  assert.equal(storage.map.has(projectLayoutStorageKey('livro')), false);
});

test('an unreachable store neither throws nor stores', () => {
  const broken = {
    getItem: () => { throw new Error('blocked'); },
    setItem: () => { throw new Error('blocked'); },
    removeItem: () => { throw new Error('blocked'); },
  };
  assert.equal(readProjectLayout('livro', broken), 'ide');
  assert.doesNotThrow(() => writeProjectLayout('livro', 'cli', broken));
  assert.doesNotThrow(() => forgetProjectLayout('livro', broken));
});

test('opening another project restores its layout without storing the previous one under it', () => {
  const storage = memoryStorage({ [projectLayoutStorageKey('scripts')]: 'cli' });
  // The window is in the studio for 'livro' when 'scripts' is opened.
  assert.deepEqual(
    projectLayoutStep({ handledProject: 'livro', projectName: 'scripts', layoutMode: 'studio', storage }),
    { restore: 'cli' },
  );
  assert.equal(storage.map.get(projectLayoutStorageKey('scripts')), 'cli');
  // The first project of a launch is restored too.
  assert.deepEqual(
    projectLayoutStep({ handledProject: undefined, projectName: 'livro', layoutMode: 'ide', storage }),
    { restore: 'ide' },
  );
});

test('a layout change inside the same project is stored, and no project stores nothing', () => {
  assert.deepEqual(
    projectLayoutStep({ handledProject: 'livro', projectName: 'livro', layoutMode: 'study', storage: memoryStorage() }),
    { store: 'study' },
  );
  assert.deepEqual(
    projectLayoutStep({ handledProject: 'livro', projectName: undefined, layoutMode: 'cli', storage: memoryStorage() }),
    {},
  );
});

test('a project name too long for a preference key keeps its layout for the session only', () => {
  // The backend would refuse the whole batch of preferences holding the key.
  const storage = memoryStorage();
  writeProjectLayout('x'.repeat(190), 'cli', storage);
  assert.equal(storage.map.size, 0);
  writeProjectLayout('x'.repeat(185), 'cli', storage);
  assert.equal(storage.map.size, 1);
});
