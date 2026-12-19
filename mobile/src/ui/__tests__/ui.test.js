import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createAuth } from '../../drive/auth.js';
import { pressBack, registerBack } from '../back.js';
import { resolveTheme } from '../theme.js';
import { dayGroup, dayPart, shortWhen } from '../when.js';

test('Back leaves what was opened last, and says when nothing is open', () => {
  const left = [];
  const closeChat = registerBack({ current: () => left.push('chat') });
  const closeSheet = registerBack({ current: () => left.push('sheet') });
  assert.equal(pressBack(), true);
  closeSheet();
  assert.equal(pressBack(), true);
  closeChat();
  assert.equal(pressBack(), false);
  assert.deepEqual(left, ['sheet', 'chat']);
});

test('the phone decides the theme only when asked to', () => {
  assert.equal(resolveTheme('light', true), 'light');
  assert.equal(resolveTheme('dark', false), 'dark');
  assert.equal(resolveTheme('system', true), 'dark');
  assert.equal(resolveTheme('system', false), 'light');
  assert.equal(resolveTheme(undefined, true), 'light');
});

test('chats are grouped by calendar day, not by hours elapsed', () => {
  const now = new Date(2026, 11, 18, 0, 30);
  const at = (...parts) => new Date(...parts).toISOString();
  assert.equal(dayGroup(at(2026, 11, 18, 0, 5), now), 'today');
  assert.equal(dayGroup(at(2026, 11, 17, 23, 50), now), 'yesterday');
  assert.equal(dayGroup(at(2026, 11, 12, 12), now), 'week');
  assert.equal(dayGroup(at(2026, 11, 11, 12), now), 'older');
  assert.equal(dayGroup('', now), 'older');
  assert.equal(shortWhen('', 'en', now), '');
  assert.match(shortWhen(at(2025, 0, 5, 12), 'en', now), /2025/);
});

test('the greeting follows the hour', () => {
  assert.deepEqual([4, 5, 11, 12, 17, 18, 23].map((hour) => dayPart(new Date(2026, 0, 1, hour))),
    ['evening', 'morning', 'morning', 'afternoon', 'afternoon', 'evening', 'evening']);
});

test('a refused authorization is told apart from other failures, with Google\'s code', async () => {
  const auth = createAuth({ authorize: async () => { throw Object.assign(new Error('DEVELOPER_ERROR'), { code: '10' }); } });
  await assert.rejects(auth.getToken(), (error) => error.name === 'DriveAuthorizationError' && error.code === '10' && /DEVELOPER_ERROR/.test(error.message));
});

test('both languages have the same strings', () => {
  const keys = (object, prefix = '') => Object.entries(object)
    .flatMap(([key, value]) => (typeof value === 'object' ? keys(value, `${prefix}${key}.`) : `${prefix}${key}`)).sort();
  const read = (name) => JSON.parse(readFileSync(new URL(`../../i18n/locales/${name}.json`, import.meta.url), 'utf8'));
  assert.deepEqual(keys(read('pt-BR')), keys(read('en')));
});
