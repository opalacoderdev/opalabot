import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import TerminalInstance from './TerminalInstance.jsx';
import TextContextMenu from './TextContextMenu.jsx';
import { useTextContextMenu } from '../hooks/useTextContextMenu.js';
import { readClipboard, writeClipboard } from '../utils/clipboard.js';
import { openExternal } from '../utils/openExternal.js';
import { lastLink, terminalLines } from '../utils/terminalText.js';

const HINT = { margin: 0, fontSize: '12px', lineHeight: 1.5, color: 'var(--vscode-descriptionForeground)' };

/**
 * The sign-in of an agent's own program, in a terminal inside the settings.
 * *terminal* is the server's answer to /api/external-chats/setup/sign-in. Leaving closes it.
 *
 * The program opens the browser itself where it can. Where it cannot, the address
 * it prints is the only way in, so it is offered as buttons too.
 */
export default function SignInTerminal({ terminal, theme, uiScale, onCancel }) {
  const { t } = useTranslation();
  const { term_id: termId, folder } = terminal;
  const place = useMemo(() => ({ project_path: folder }), [folder]);
  const termRef = useRef(null);
  const [link, setLink] = useState('');
  const [note, setNote] = useState('');

  useEffect(() => () => {
    fetch('/api/terminal/temp/kill', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ term_id: termId }),
    }).catch(() => {});
  }, [termId]);

  const watch = useCallback((term) => {
    if (termRef.current === term) return;
    termRef.current = term;
    term.onWriteParsed(() => setLink(lastLink(terminalLines(term))));
  }, []);

  const { menu, onContextMenu, handleCopy, close } = useTextContextMenu({
    getSelection: () => termRef.current?.getSelection() || '',
  });
  const paste = () => {
    close();
    readClipboard().then((text) => { if (text) termRef.current?.paste(text); termRef.current?.focus(); });
  };

  const copyLink = async () => setNote(t(await writeClipboard(link) ? 'externalChats.linkCopied' : 'externalChats.linkNotCopied'));
  const openLink = async () => setNote(await openExternal(link) ? '' : t('externalChats.linkNotOpened'));

  return (
    <>
      <p style={HINT}>{t('externalChats.signInHint')}</p>
      <div data-sign-in-terminal onContextMenu={onContextMenu} style={{ position: 'relative', height: '220px', overflow: 'hidden', border: '1px solid var(--vscode-border)', background: 'var(--vscode-terminal-bg)' }}>
        <TerminalInstance termId={termId} activeProject={place} activeBottomTab="terminal" isTerminalCollapsed={false} isActive theme={theme} uiScale={uiScale} onMount={watch} />
      </div>
      <TextContextMenu menu={menu} onClose={close} onCopy={handleCopy} onPaste={paste} onSelectAll={() => { close(); termRef.current?.selectAll(); }} />
      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
        {link && <button type="button" className="vscode-button" onClick={openLink}>{t('externalChats.openLink')}</button>}
        {link && <button type="button" className="vscode-button-secondary" onClick={copyLink}>{t('externalChats.copyLink')}</button>}
        <button type="button" className="vscode-button-secondary" onClick={onCancel}>{t('common.cancel')}</button>
      </div>
      {note && <p role="status" style={HINT}>{note}</p>}
    </>
  );
}
