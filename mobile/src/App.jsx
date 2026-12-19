import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { App as CapacitorApp } from '@capacitor/app';
import i18n, { detectLanguage } from './i18n';
import { createServices } from './services.js';
import { loadSettings, saveSettings } from './project/settings.js';
import { createLocalSession } from './project/local.js';
import { createProjectSession } from './project/session.js';
import HomeView from './ui/HomeView.jsx';
import ProjectView from './ui/ProjectView.jsx';
import Settings from './ui/Settings.jsx';
import { pressBack } from './ui/back.js';
import { applyTheme } from './ui/theme.js';

export default function App() {
  const { t } = useTranslation();
  const services = useMemo(() => createServices(), []);
  const [settings, setSettings] = useState(null);
  // Whether the user connected Google Drive on this phone. Not whether Google
  // can be reached now: what is cached opens without it, and the app's own
  // chats never need it.
  const [connected, setConnected] = useState(false);
  const [project, setProject] = useState(null);
  const [showSettings, setShowSettings] = useState(false);
  // One session per project for the life of the app: leaving a project and
  // coming back must not throw away what was already read from Drive.
  const sessions = useRef(new Map());
  const local = useRef(null);

  const sessionFor = useCallback((target) => {
    if (!sessions.current.has(target.root)) {
      sessions.current.set(target.root, createProjectSession({
        drive: services.drive, kv: services.kv, device: settings.device, project: target,
      }));
    }
    return sessions.current.get(target.root);
  }, [services, settings]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const loaded = await loadSettings(services.kv);
      const wasConnected = Boolean(await services.kv.get('signedIn'));
      if (cancelled) return;
      i18n.changeLanguage(detectLanguage(loaded.language));
      applyTheme(loaded.theme);
      setConnected(wasConnected);
      setSettings(loaded);
    })();
    return () => { cancelled = true; };
  }, [services]);

  useEffect(() => {
    // Android's Back leaves what was opened last; on the first screen the app
    // goes to the background. Escape does the same on a hardware keyboard.
    let handle = null;
    let gone = false;
    CapacitorApp.addListener('backButton', () => { if (!pressBack()) CapacitorApp.minimizeApp().catch(() => {}); })
      .then((added) => { if (gone) added.remove(); else handle = added; })
      .catch(() => {});
    const onKeyDown = (event) => { if (event.key === 'Escape' && pressBack()) event.preventDefault(); };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      gone = true;
      handle?.remove();
      window.removeEventListener('keydown', onKeyDown);
    };
  }, []);

  const updateSettings = useCallback(async (next) => {
    setSettings(next);
    i18n.changeLanguage(detectLanguage(next.language));
    applyTheme(next.theme);
    await saveSettings(services.kv, next);
  }, [services]);

  const onConnected = useCallback(async () => {
    await services.kv.set('signedIn', true);
    setConnected(true);
  }, [services]);

  const onDisconnect = useCallback(async () => {
    await services.auth.signOut().catch(() => {});
    await services.kv.delete('signedIn');
    sessions.current.clear();
    setProject(null);
    setConnected(false);
  }, [services]);

  if (!settings) {
    return (
      <div className="screen center">
        <img src="./icon.png" alt="" className="brand-icon" />
        <p className="muted">{t('app.loading')}</p>
      </div>
    );
  }
  if (!local.current) local.current = createLocalSession({ kv: services.kv, device: settings.device });

  // Screens open over the one they came from instead of replacing it, so what
  // is underneath keeps its state and is not rebuilt — and a project is not
  // re-synced from nothing — when the one on top closes.
  return (
    <>
      <div className="layer" hidden={showSettings || Boolean(project)}>
        <HomeView
          services={services}
          settings={settings}
          session={local.current}
          connected={connected}
          covered={Boolean(project)}
          onConnected={onConnected}
          onOpenProject={setProject}
          onOpenSettings={() => setShowSettings(true)}
          onSettingsChange={updateSettings}
        />
      </div>
      {project && (
        <div className="layer" hidden={showSettings}>
          <ProjectView
            key={project.root}
            services={services}
            settings={settings}
            project={project}
            session={sessionFor(project)}
            onBack={() => setProject(null)}
            onOpenSettings={() => setShowSettings(true)}
            onSettingsChange={updateSettings}
          />
        </div>
      )}
      {showSettings && (
        <div className="layer">
          <Settings
            services={services}
            settings={settings}
            connected={connected}
            onChange={updateSettings}
            onClose={() => setShowSettings(false)}
            onConnected={onConnected}
            onDisconnect={onDisconnect}
          />
        </div>
      )}
    </>
  );
}
