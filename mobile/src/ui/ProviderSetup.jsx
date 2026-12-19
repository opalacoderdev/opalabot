import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, ExternalLink, Sparkles } from 'lucide-react';
import { PROVIDER_PRESETS, listProviderModels } from '../agent/providers.js';
import { setApiKey } from '../project/settings.js';
import { newId } from '../project/keys.js';
import { hueOf } from './Avatar.jsx';

/**
 * The first model connection, in two steps: choose a provider, paste its key.
 * The provider's own model list is the check that the key works, so nothing is
 * saved until it answers; everything else about a connection is in Settings.
 */
export default function ProviderSetup({ services, settings, onSettingsChange, onOpenSettings }) {
  const { t } = useTranslation();
  const [provider, setProvider] = useState('');
  const [key, setKey] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const labelOf = (name) => PROVIDER_PRESETS[name].label || t('settings.customProvider');

  if (!provider) {
    return (
      <>
        <p className="muted small">{t('setup.choose')}</p>
        <div className="provider-grid">
          {Object.keys(PROVIDER_PRESETS).map((name) => (
            <button key={name} type="button" className="provider-tile" onClick={() => setProvider(name)}>
              <span className={`avatar small-avatar hue-${hueOf(name)}`} aria-hidden="true">{labelOf(name)[0]}</span>
              <span className="ellipsis">{labelOf(name)}</span>
            </button>
          ))}
        </div>
      </>
    );
  }

  const preset = PROVIDER_PRESETS[provider];
  const needsAddress = !preset.baseUrl;
  const ready = (key.trim() || !preset.needsKey) && (baseUrl.trim() || !needsAddress);

  const connect = async (event) => {
    event.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setError('');
    const connection = { id: newId(), provider, name: '', baseUrl: baseUrl.trim(), models: [] };
    try {
      const models = await listProviderModels({ connection, apiKey: key.trim(), transport: services.transport });
      await setApiKey(services.plugin, connection.id, key.trim());
      await onSettingsChange({ ...settings, connections: [...settings.connections, { ...connection, models }] });
    } catch (err) {
      setError(t('setup.failed', { message: err?.message || String(err) }));
      setBusy(false);
    }
  };

  return (
    <form className="provider-form" onSubmit={connect}>
      <button type="button" className="link-back" onClick={() => { setProvider(''); setError(''); }} disabled={busy}>
        <ArrowLeft size={16} /> {labelOf(provider)}
      </button>
      {needsAddress && (
        <label className="field">
          <span>{t('settings.baseUrl')}</span>
          <input
            value={baseUrl}
            onChange={(event) => setBaseUrl(event.target.value)}
            placeholder="https://…/v1"
            inputMode="url"
            autoCapitalize="off"
            autoCorrect="off"
          />
        </label>
      )}
      <label className="field">
        <span>{t('settings.apiKey')}</span>
        <input type="password" value={key} onChange={(event) => setKey(event.target.value)} autoComplete="off" />
        <span className="muted small">{t('setup.keyHint')}</span>
      </label>
      {preset.keyUrl && (
        <a className="key-link small" href={preset.keyUrl} target="_blank" rel="noreferrer noopener">
          <ExternalLink size={14} /> {t('setup.getKey', { provider: labelOf(provider) })}
        </a>
      )}
      {error && <p className="error small" role="alert">{error}</p>}
      <button type="submit" className="primary wide" disabled={!ready || busy}>
        <Sparkles size={18} /> {busy ? t('setup.connecting') : t('setup.connect')}
      </button>
      {error && <button type="button" className="wide" onClick={onOpenSettings}>{t('setup.manual')}</button>}
    </form>
  );
}
