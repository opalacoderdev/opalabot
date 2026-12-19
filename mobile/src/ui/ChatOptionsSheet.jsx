import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Pencil, Trash2 } from 'lucide-react';
import { useBack } from './back.js';

/** Rename or delete a chat kept only on this phone. Deleting asks once more: there is no other copy. */
export default function ChatOptionsSheet({ chat, onRename, onDelete, onClose }) {
  const { t } = useTranslation();
  const [step, setStep] = useState('menu');
  const [name, setName] = useState(chat.name);
  useBack(true, onClose);

  return (
    <div className="sheet-backdrop" role="dialog" aria-modal="true" aria-label={t('chats.options', { name: chat.name })} onClick={onClose}>
      <div className="sheet chat-options" onClick={(event) => event.stopPropagation()}>
        {step === 'menu' && (
          <>
            <h2 className="ellipsis">{chat.name}</h2>
            <button type="button" className="row action-row" onClick={() => setStep('rename')}>
              <Pencil size={20} className="row-icon" /><span className="row-title">{t('chats.rename')}</span>
            </button>
            <button type="button" className="row action-row danger" onClick={() => setStep('delete')}>
              <Trash2 size={20} className="row-icon" /><span className="row-title">{t('app.delete')}</span>
            </button>
          </>
        )}
        {step === 'rename' && (
          <form onSubmit={(event) => { event.preventDefault(); if (name.trim()) onRename(name.trim()); }}>
            <h2>{t('chats.rename')}</h2>
            <input value={name} onChange={(event) => setName(event.target.value)} aria-label={t('chats.rename')} autoFocus />
            <div className="sheet-actions">
              <button type="button" onClick={onClose}>{t('app.cancel')}</button>
              <button type="submit" className="primary" disabled={!name.trim()}>{t('app.save')}</button>
            </div>
          </form>
        )}
        {step === 'delete' && (
          <>
            <h2>{t('chats.deleteTitle', { name: chat.name })}</h2>
            <p className="muted small">{t('chats.deleteBody')}</p>
            <div className="sheet-actions">
              <button type="button" onClick={onClose}>{t('app.cancel')}</button>
              <button type="button" className="primary destructive" onClick={onDelete}>{t('app.delete')}</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
