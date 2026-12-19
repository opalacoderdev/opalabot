import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CloudUpload } from 'lucide-react';

/**
 * Connect Google Drive, where it is needed: the Projects tab and Settings.
 * Nothing else in the app waits for it.
 */
export default function DriveConnect({ services, onConnected }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [devToken, setDevToken] = useState('');
  const [hint, setHint] = useState('');
  const [identity, setIdentity] = useState(null);

  const connect = async () => {
    setBusy(true);
    setError('');
    setHint('');
    setIdentity(null);
    try {
      await services.auth.authorize();
      await onConnected();
    } catch (err) {
      setError(t('signIn.failed', { message: err?.message || String(err) }));
      if (services.native) {
        // The plugin rejects with Google's status number as the code.
        const known = ['10', '16', '7'];
        setHint(t(known.includes(String(err?.code)) ? `signIn.hint${err.code}` : 'signIn.hintOther'));
        services.plugin.appIdentity().then(setIdentity).catch(() => setIdentity(null));
      }
    } finally {
      setBusy(false);
    }
  };

  const useDevToken = async () => {
    await services.plugin.setDevelopmentToken({ token: devToken.trim() });
    await connect();
  };

  return (
    <div className="card drive-card">
      <span className="drive-art" aria-hidden="true"><CloudUpload size={28} /></span>
      <h2>{t('signIn.title')}</h2>
      <p className="muted small">{t('signIn.body')}</p>
      {services.native ? (
        <button type="button" className="primary wide" onClick={connect} disabled={busy}>
          {busy ? t('signIn.connecting') : t('signIn.connect')}
        </button>
      ) : (
        <div className="dev-card">
          <h3>{t('signIn.devTitle')}</h3>
          <p className="muted small">{t('signIn.devBody')}</p>
          <label className="field">
            <span>{t('signIn.devToken')}</span>
            <input value={devToken} onChange={(event) => setDevToken(event.target.value)} autoComplete="off" />
          </label>
          <button type="button" className="primary wide" onClick={useDevToken} disabled={busy || !devToken.trim()}>
            {t('signIn.devUse')}
          </button>
        </div>
      )}
      {error && <p className="error small" role="alert">{error}</p>}
      {hint && <p className="muted small">{hint}</p>}
      {identity && (
        <p className="small identity">
          {t('signIn.identity', { packageName: identity.packageName, sha1: (identity.sha1 || []).join(', ') })}
        </p>
      )}
    </div>
  );
}
