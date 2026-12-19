import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

/**
 * Single source of truth for the global model catalog (`global_models`).
 *
 * Every surface that lists, registers, edits, or deletes models — the chat
 * toolbar, the project dialogs, Edit Models, and onboarding — reads and writes
 * through this provider. Components must not keep private copies of
 * `/api/settings/models`: a local snapshot goes stale as soon as another screen
 * registers a model, which is how a freshly onboarded model could exist in the
 * store and in the project while the chat model pickers stayed empty.
 */
const ModelCatalogContext = createContext(null);

const MODELS_ENDPOINT = '/api/settings/models';
const PROVIDERS_ENDPOINT = '/api/settings/providers';

export function ModelCatalogProvider({ children }) {
  const [models, setModels] = useState([]);
  // The prompt's feature groups, what each adds to a request under each
  // profile, and the defaults of a new model (opalabot/prompt_profiles.py).
  const [promptFeatureCatalog, setPromptFeatureCatalog] = useState(null);
  const [connections, setConnections] = useState([]);
  // The local Ollama connection, registered or not: Load Models offers it
  // before it is saved (models_store.local_ollama_connection).
  const [localOllamaConnection, setLocalOllamaConnection] = useState(null);

  const refresh = useCallback(async () => {
    try {
      const res = await fetch(MODELS_ENDPOINT);
      const data = await res.json();
      const catalog = Array.isArray(data.models) ? data.models : [];
      setModels(catalog);
      if (data.prompt_features && Array.isArray(data.prompt_features.groups)) {
        setPromptFeatureCatalog(data.prompt_features);
      }
      return catalog;
    } catch (e) {
      console.error(e);
      return null;
    }
  }, []);

  const refreshConnections = useCallback(async () => {
    try {
      const res = await fetch(PROVIDERS_ENDPOINT);
      const data = await res.json();
      const catalog = Array.isArray(data.connections) ? data.connections : [];
      setConnections(catalog);
      setLocalOllamaConnection(data.local_ollama || null);
      return catalog;
    } catch (e) {
      console.error(e);
      return null;
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => { refreshConnections(); }, [refreshConnections]);

  // Registers or updates a catalog entry. Returns the backend outcome so callers
  // can surface a failure instead of silently pretending the model was saved.
  // `ollamaProblems`, here and in the imports below, lists the registered models
  // Ollama would refuse (utils/ollamaProblems.js words them).
  const saveModel = useCallback(async (modelData) => {
    try {
      const res = await fetch(MODELS_ENDPOINT, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(modelData)
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return { ok: false, error: data.error || 'model_save_failed' };
      await refresh();
      return { ok: true, ollamaProblems: data.ollama_problems || [] };
    } catch (e) {
      console.error(e);
      return { ok: false, error: 'model_save_failed' };
    }
  }, [refresh]);

  const deleteModel = useCallback(async (modelId) => {
    try {
      const res = await fetch(MODELS_ENDPOINT, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: modelId })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return { ok: false, error: data.error || 'model_delete_failed' };
      await refresh();
      return { ok: true };
    } catch (e) {
      console.error(e);
      return { ok: false, error: 'model_delete_failed' };
    }
  }, [refresh]);

  // Marks the global default model: what a chat runs on when neither the chat
  // nor its project names one. Returns the backend outcome, like saveModel.
  const setDefaultModel = useCallback(async (modelId) => {
    try {
      const res = await fetch(`${MODELS_ENDPOINT}/default`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: modelId })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return { ok: false, error: data.error || 'model_default_failed' };
      await refresh();
      return { ok: true };
    } catch (e) {
      console.error(e);
      return { ok: false, error: 'model_default_failed' };
    }
  }, [refresh]);

  const loadLocalOllamaModels = useCallback(async () => {
    try {
      const res = await fetch(`${MODELS_ENDPOINT}/load-local-ollama`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return { status: data.error || 'local_ollama_load_failed' };
      await Promise.all([refresh(), refreshConnections()]);
      return { status: 'loaded', count: data.added_count || 0, ollamaProblems: data.ollama_problems || [] };
    } catch {
      return { status: 'local_ollama_load_failed' };
    }
  }, [refresh, refreshConnections]);

  // Registers or updates a provider connection (label/API key/base URL).
  // Returns the backend outcome so callers can surface a failure instead of
  // silently pretending the connection was saved.
  const saveConnection = useCallback(async (connectionData) => {
    try {
      const res = await fetch(PROVIDERS_ENDPOINT, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(connectionData)
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return { ok: false, error: data.error || 'connection_save_failed' };
      await Promise.all([refresh(), refreshConnections()]);
      return { ok: true, added_model: data.added_model || null };
    } catch (e) {
      console.error(e);
      return { ok: false, error: 'connection_save_failed' };
    }
  }, [refresh, refreshConnections]);

  const startOpenRouterOAuth = useCallback(async ({ label = '', connectionId = '' } = {}) => {
    try {
      const res = await fetch(`${PROVIDERS_ENDPOINT}/openrouter/oauth`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label, connection_id: connectionId })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.error) {
        return { ok: false, error: data.error || 'openrouter_oauth_failed' };
      }
      return {
        ok: true,
        authorization_url: data.authorization_url || '',
        session: data.session || null,
        instructions: data.instructions || '',
      };
    } catch (e) {
      console.error(e);
      return { ok: false, error: 'openrouter_oauth_failed' };
    }
  }, []);

  const completeOpenRouterOAuth = useCallback(async ({ session, label = '', connectionId = '' } = {}) => {
    try {
      const res = await fetch(`${PROVIDERS_ENDPOINT}/openrouter/oauth/complete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session, label, connection_id: connectionId })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.error) {
        return { ok: false, error: data.error || 'openrouter_oauth_failed' };
      }
      await Promise.all([refresh(), refreshConnections()]);
      return {
        ok: true,
        connection: data.connection || null,
        default_model: data.default_model || null,
        added_default_model: Boolean(data.added_default_model),
      };
    } catch (e) {
      console.error(e);
      return { ok: false, error: 'openrouter_oauth_failed' };
    }
  }, [refresh, refreshConnections]);

  const cancelOpenRouterOAuth = useCallback(async (session) => {
    if (!session) return { ok: true };
    try {
      await fetch(`${PROVIDERS_ENDPOINT}/openrouter/oauth/cancel`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session })
      });
      return { ok: true };
    } catch (e) {
      console.error(e);
      return { ok: false };
    }
  }, []);

  // The model ids a connection's provider offers, read from the provider
  // itself (opalabot/provider_models.py). Not catalog state: Load Models shows
  // them for the user to choose which to register.
  const listProviderModels = useCallback(async (connectionId) => {
    try {
      const res = await fetch(`${PROVIDERS_ENDPOINT}/models?${new URLSearchParams({ connection_id: connectionId })}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return { ok: false, error: data.error || 'provider_models_failed' };
      return { ok: true, models: Array.isArray(data.models) ? data.models : [] };
    } catch (e) {
      console.error(e);
      return { ok: false, error: 'provider_models_failed' };
    }
  }, []);

  // Registers, in one write, the models of one connection the user kept
  // checked in Load Models; names already registered there are skipped.
  const importProviderModels = useCallback(async (connectionId, names) => {
    try {
      const res = await fetch(`${PROVIDERS_ENDPOINT}/models/import`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ connection_id: connectionId, names })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return { ok: false, error: data.error || 'provider_models_import_failed' };
      await Promise.all([refresh(), refreshConnections()]);
      return { ok: true, count: data.added_count || 0, ollamaProblems: data.ollama_problems || [] };
    } catch (e) {
      console.error(e);
      return { ok: false, error: 'provider_models_import_failed' };
    }
  }, [refresh, refreshConnections]);

  const deleteConnection = useCallback(async (connectionId) => {
    try {
      const res = await fetch(PROVIDERS_ENDPOINT, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: connectionId })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return { ok: false, error: data.error || 'connection_delete_failed' };
      await refreshConnections();
      return { ok: true };
    } catch (e) {
      console.error(e);
      return { ok: false, error: 'connection_delete_failed' };
    }
  }, [refreshConnections]);

  const value = useMemo(
    () => ({
      models, promptFeatureCatalog, refresh, saveModel, deleteModel, setDefaultModel, loadLocalOllamaModels,
      connections, localOllamaConnection, refreshConnections, saveConnection, deleteConnection,
      listProviderModels, importProviderModels,
      startOpenRouterOAuth, completeOpenRouterOAuth, cancelOpenRouterOAuth,
    }),
    [models, promptFeatureCatalog, refresh, saveModel, deleteModel, setDefaultModel, loadLocalOllamaModels,
      connections, localOllamaConnection, refreshConnections, saveConnection, deleteConnection,
      listProviderModels, importProviderModels,
      startOpenRouterOAuth, completeOpenRouterOAuth, cancelOpenRouterOAuth]
  );

  return (
    <ModelCatalogContext.Provider value={value}>
      {children}
    </ModelCatalogContext.Provider>
  );
}

export function useModelCatalog() {
  const context = useContext(ModelCatalogContext);
  if (!context) {
    throw new Error('useModelCatalog must be used inside a ModelCatalogProvider');
  }
  return context;
}
