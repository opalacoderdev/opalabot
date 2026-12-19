import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CloudDownload, RefreshCw } from 'lucide-react';
import Avatar from './Avatar.jsx';
import DriveConnect from './DriveConnect.jsx';
import { shortWhen } from './when.js';

// Google's status number for "the network is not there": connecting again would not help.
const NETWORK_ERROR = '7';

/**
 * The projects the desktop mirrors to Drive. `active` says the list is on
 * screen: Drive is first asked then, not when the app opens, because asking
 * can make Google show a consent screen.
 */
export default function ProjectList({ services, active, connected, offlineProjects = {}, onConnected, onOpen }) {
  const { t, i18n } = useTranslation();
  const [projects, setProjects] = useState(null);
  const [error, setError] = useState('');
  const [unauthorized, setUnauthorized] = useState(false);
  const [loading, setLoading] = useState(false);
  const running = useRef(false);

  const load = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    setLoading(true);
    setError('');
    setUnauthorized(false);
    try {
      const listed = await services.drive.listProjects();
      setProjects(listed);
      await services.kv.set('projects', listed);
    } catch (err) {
      const cached = await services.kv.get('projects').catch(() => null);
      if (cached) setProjects(cached);
      setUnauthorized(err?.name === 'DriveAuthorizationError' && err.code !== NETWORK_ERROR);
      setError(t('projects.loadFailed', { message: err?.message || String(err) }));
    } finally {
      running.current = false;
      setLoading(false);
    }
  }, [services, t]);

  useEffect(() => {
    if (!active || !connected) return undefined;
    // The last list this device saw is shown at once; the refresh replaces it.
    let cancelled = false;
    services.kv.get('projects')
      .then((cached) => { if (cached && !cancelled) setProjects((current) => current || cached); })
      .catch(() => {});
    load();
    return () => { cancelled = true; };
  }, [active, connected, load, services]);

  if (!connected) return <div className="pad"><DriveConnect services={services} onConnected={onConnected} /></div>;

  return (
    <>
      <div className="section-head">
        <h2>{t('projects.title')}</h2>
        <button type="button" className="icon" onClick={load} aria-label={t('projects.refresh')} disabled={loading}>
          <RefreshCw size={20} className={loading ? 'spin' : ''} />
        </button>
      </div>
      {error && <p className="error banner" role="alert">{error}</p>}
      {unauthorized && (
        <div className="pad"><DriveConnect services={services} onConnected={async () => { await onConnected(); await load(); }} /></div>
      )}
      {projects === null && !error && <p className="muted pad">{t('app.loading')}</p>}
      {projects && projects.length === 0 && (
        <div className="pad">
          <p>{t('projects.empty')}</p>
          <p className="muted small">{t('projects.emptyHint')}</p>
        </div>
      )}
      <ul className="list">
        {(projects || []).map((project) => (
          <li key={project.root}>
            <button type="button" className="row" onClick={() => onOpen(project)}>
              <Avatar name={project.name} />
              <span className="row-main">
                <span className="row-title">{project.name}</span>
                {project.modifiedTime && <span className="row-sub">{shortWhen(project.modifiedTime, i18n.language)}</span>}
              </span>
              {offlineProjects[project.root] && (
                <span className="badge" title={t('offline.title')}><CloudDownload size={14} /> {t('projects.offlineBadge')}</span>
              )}
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}
