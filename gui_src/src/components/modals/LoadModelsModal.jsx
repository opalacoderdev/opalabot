import React, { useEffect, useMemo, useRef, useState } from 'react';
import { X, Search, RefreshCw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useModelCatalog } from '../../contexts/ModelCatalogProvider';

/**
 * Load Models: registers, in one step, the models a connection's provider
 * offers.
 *
 * The user picks a registered connection (or the local Ollama server, which is
 * registered on its first import), the provider is asked for its model list
 * (ModelCatalogProvider.listProviderModels), and every model not yet
 * registered on that connection comes checked. The user unchecks what they do
 * not want and confirms; the rest is registered in a single write
 * (ModelCatalogProvider.importProviderModels).
 */
export default function LoadModelsModal({ onClose, onImported }) {
  const { t } = useTranslation();
  const {
    models: catalogModels,
    connections,
    localOllamaConnection,
    listProviderModels,
    importProviderModels,
  } = useModelCatalog();

  // Registered connections, plus the local Ollama server while it is not one.
  const connectionOptions = useMemo(() => {
    const options = connections.map(connection => ({
      id: connection.id,
      label: connection.label || connection.id,
    }));
    if (localOllamaConnection && !localOllamaConnection.registered
        && !connections.some(connection => connection.id === localOllamaConnection.id)) {
      options.push({
        id: localOllamaConnection.id,
        label: t('loadModelsModal.localOllamaUnregistered', { label: localOllamaConnection.label }),
      });
    }
    return options;
  }, [connections, localOllamaConnection, t]);

  const [connectionId, setConnectionId] = useState(
    () => (connectionOptions.length === 1 ? connectionOptions[0].id : '')
  );
  const [offered, setOffered] = useState(null);
  const [checked, setChecked] = useState(() => new Set());
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState('');
  // The connection the latest request was made for: an answer for any other
  // one arrives after the user moved on and is dropped.
  const requestedFor = useRef('');

  const registeredNames = useMemo(() => new Set(
    catalogModels
      .filter(model => model.connection_id === connectionId)
      .map(model => model.name)
  ), [catalogModels, connectionId]);

  const load = async (id) => {
    requestedFor.current = id;
    setOffered(null);
    setChecked(new Set());
    setLoadError('');
    setImportError('');
    setFilter('');
    setLoading(Boolean(id));
    if (!id) return;
    const result = await listProviderModels(id);
    if (requestedFor.current !== id) return;
    setLoading(false);
    if (!result.ok) {
      setLoadError(t('loadModelsModal.failed', {
        message: result.error === 'provider_models_failed' ? t('loadModelsModal.unreachable') : result.error,
      }));
      return;
    }
    const alreadyRegistered = new Set(
      catalogModels.filter(model => model.connection_id === id).map(model => model.name)
    );
    setOffered(result.models);
    setChecked(new Set(result.models.filter(name => !alreadyRegistered.has(name))));
  };

  useEffect(() => {
    if (connectionId) load(connectionId);
    // Only the initial preselection loads here; later choices load on change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleConnectionChange = (event) => {
    setConnectionId(event.target.value);
    load(event.target.value);
  };

  const needle = filter.trim().toLowerCase();
  const shown = (offered || []).filter(name => !needle || name.toLowerCase().includes(needle));
  const newNames = (offered || []).filter(name => !registeredNames.has(name));
  const checkedNew = newNames.filter(name => checked.has(name));

  const toggle = (name) => {
    setChecked(previous => {
      const next = new Set(previous);
      if (next.has(name)) next.delete(name); else next.add(name);
      return next;
    });
  };

  const setShown = (value) => {
    setChecked(previous => {
      const next = new Set(previous);
      for (const name of shown) {
        if (registeredNames.has(name)) continue;
        if (value) next.add(name); else next.delete(name);
      }
      return next;
    });
  };

  const handleRegister = async () => {
    setImporting(true);
    setImportError('');
    const result = await importProviderModels(connectionId, checkedNew);
    setImporting(false);
    if (!result.ok) {
      setImportError(t('loadModelsModal.importFailed', {
        message: result.error === 'provider_models_import_failed' ? t('loadModelsModal.unreachable') : result.error,
      }));
      return;
    }
    const label = connectionOptions.find(option => option.id === connectionId)?.label || connectionId;
    onImported?.({ count: result.count, label, ollamaProblems: result.ollamaProblems });
    onClose();
  };

  return (
    <div className="vscode-modal-overlay" onClick={onClose}>
      <div
        className="vscode-modal"
        role="dialog"
        aria-label={t('loadModelsModal.title')}
        style={{ width: '640px', maxWidth: 'calc(95 * var(--ui-vw))', maxHeight: 'calc(80 * var(--ui-vh))', display: 'flex', flexDirection: 'column' }}
        onClick={e => e.stopPropagation()}
      >
        <div className="vscode-modal-header">
          <h2>{t('loadModelsModal.title')}</h2>
          <button onClick={onClose} className="vscode-modal-close"><X size={16} /></button>
        </div>

        <div className="vscode-modal-content" style={{ display: 'flex', flexDirection: 'column', gap: '12px', flex: 1, minHeight: 0 }}>
          {connectionOptions.length === 0 ? (
            <div role="status" style={{ color: 'var(--vscode-descriptionForeground)' }}>
              {t('loadModelsModal.noConnections')}
            </div>
          ) : (
            <label style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
              <span>{t('loadModelsModal.connectionLabel')}</span>
              <div style={{ display: 'flex', gap: '8px' }}>
                <select
                  className="vscode-settings-input"
                  style={{ flex: 1 }}
                  value={connectionId}
                  onChange={handleConnectionChange}
                  disabled={importing}
                >
                  <option value="">{t('loadModelsModal.chooseConnection')}</option>
                  {connectionOptions.map(option => (
                    <option key={option.id} value={option.id}>{option.label}</option>
                  ))}
                </select>
                <button
                  type="button"
                  className="vscode-button-secondary"
                  onClick={() => load(connectionId)}
                  disabled={!connectionId || loading || importing}
                  title={t('loadModelsModal.reload')}
                >
                  <RefreshCw size={14} /> {t('loadModelsModal.reload')}
                </button>
              </div>
            </label>
          )}

          {loading && (
            <div role="status" style={{ color: 'var(--vscode-descriptionForeground)' }}>
              {t('loadModelsModal.loading')}
            </div>
          )}

          {loadError && (
            <div role="alert" style={{ color: 'var(--vscode-errorForeground)' }}>{loadError}</div>
          )}

          {offered && offered.length === 0 && (
            <div role="status" style={{ color: 'var(--vscode-descriptionForeground)' }}>
              {t('loadModelsModal.empty')}
            </div>
          )}

          {offered && offered.length > 0 && (
            <>
              <div style={{ fontSize: '12px', color: 'var(--vscode-descriptionForeground)' }}>
                {t('loadModelsModal.hint')}
              </div>
              <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
                <div style={{ position: 'relative', flex: 1, minWidth: '160px' }}>
                  <Search size={14} style={{ position: 'absolute', left: '8px', top: '50%', transform: 'translateY(-50%)', color: 'var(--vscode-descriptionForeground)' }} />
                  <input
                    type="text"
                    className="vscode-settings-input"
                    placeholder={t('loadModelsModal.filterPlaceholder')}
                    value={filter}
                    onChange={e => setFilter(e.target.value)}
                    style={{ width: '100%', paddingLeft: '28px' }}
                  />
                </div>
                <button type="button" className="vscode-button-secondary" onClick={() => setShown(true)} disabled={importing}>
                  {t('loadModelsModal.selectShown')}
                </button>
                <button type="button" className="vscode-button-secondary" onClick={() => setShown(false)} disabled={importing}>
                  {t('loadModelsModal.clearShown')}
                </button>
              </div>
              <div style={{ fontSize: '12px' }} role="status">
                {t('loadModelsModal.selectedCount', { selected: checkedNew.length, total: newNames.length })}
              </div>
              <div style={{ overflow: 'auto', flex: 1, minHeight: '120px', border: '1px solid var(--vscode-widget-border)', borderRadius: '4px' }}>
                {shown.length === 0 ? (
                  <div style={{ padding: '12px', color: 'var(--vscode-descriptionForeground)' }}>
                    {t('loadModelsModal.noMatch')}
                  </div>
                ) : shown.map(name => {
                  const registered = registeredNames.has(name);
                  return (
                    <label
                      key={name}
                      style={{
                        display: 'flex', alignItems: 'center', gap: '8px', padding: '4px 8px',
                        borderBottom: '1px solid var(--vscode-widget-border)',
                        color: registered ? 'var(--vscode-descriptionForeground)' : undefined,
                        cursor: registered ? 'default' : 'pointer',
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={registered || checked.has(name)}
                        disabled={registered || importing}
                        onChange={() => toggle(name)}
                      />
                      <span style={{ flex: 1, wordBreak: 'break-all' }}>{name}</span>
                      {registered && (
                        <span style={{ fontSize: '11px' }}>{t('loadModelsModal.alreadyRegistered')}</span>
                      )}
                    </label>
                  );
                })}
              </div>
            </>
          )}

          {importError && (
            <div role="alert" style={{ color: 'var(--vscode-errorForeground)' }}>{importError}</div>
          )}
        </div>

        <div className="vscode-modal-footer">
          <button className="vscode-button-secondary" onClick={onClose}>
            {t('common.cancel', 'Cancel')}
          </button>
          <button
            className="vscode-button"
            onClick={handleRegister}
            disabled={!connectionId || checkedNew.length === 0 || importing || loading}
          >
            {importing
              ? t('loadModelsModal.registering')
              : t('loadModelsModal.register', { count: checkedNew.length })}
          </button>
        </div>
      </div>
    </div>
  );
}
