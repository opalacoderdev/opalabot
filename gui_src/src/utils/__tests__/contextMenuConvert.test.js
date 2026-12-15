// The explorer's "Convert to PDF (LibreOffice)" item: offered for office
// documents only, and only when App wires the handler.
import test, { after, before } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const GUI_SRC = fileURLToPath(new URL('../../..', import.meta.url));

let server;
let ContextMenu;

before(async () => {
  server = await createServer({
    configFile: false,
    root: GUI_SRC,
    logLevel: 'error',
    appType: 'custom',
    server: { middlewareMode: true, hmr: false },
  });
  const { default: i18n } = await server.ssrLoadModule('/src/i18n/index.js');
  await i18n.changeLanguage('en');
  ({ default: ContextMenu } = await server.ssrLoadModule('/src/components/ContextMenu.jsx'));
});

after(async () => {
  await server?.close();
});

const noop = () => {};

function renderFor(node, extra = {}) {
  return renderToStaticMarkup(React.createElement(ContextMenu, {
    contextMenu: { x: 0, y: 0 },
    rightClickedNode: node,
    handleCreateNewFile: noop,
    handleCreateNewDir: noop,
    handleImportFile: noop,
    handleRenameNode: noop,
    handleDeleteNode: noop,
    handleCopyNode: noop,
    handlePasteNode: noop,
    handleOpenInSystem: noop,
    handleMoveToNode: noop,
    clipboardNode: null,
    ...extra,
  }));
}

const LABEL = 'Convert to PDF (LibreOffice)';

test('an office document offers Convert to PDF', () => {
  const html = renderFor({ name: 'report.docx', path: 'docs/report.docx', isDirectory: false },
    { handleConvertToPdf: noop });
  assert.ok(html.includes(LABEL));
});

test('other files, folders and a menu without the handler do not', () => {
  assert.ok(!renderFor({ name: 'main.tex', path: 'main.tex', isDirectory: false }, { handleConvertToPdf: noop }).includes(LABEL));
  assert.ok(!renderFor({ name: 'old.docx', path: 'old.docx', isDirectory: true }, { handleConvertToPdf: noop }).includes(LABEL));
  assert.ok(!renderFor({ name: 'report.docx', path: 'report.docx', isDirectory: false }).includes(LABEL));
});
