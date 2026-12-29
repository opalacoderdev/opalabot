import React, { useCallback, useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import SignInTerminal from '../SignInTerminal.jsx';
import { useSignInWatch } from '../../hooks/useSignInWatch.js';
import { AGENT_LABELS, EXTERNAL_CHATS_EVENT, jobProgress, mergeEvents, readAnswer, setupAction } from '../../utils/externalChats.js';

const HINT = { margin: 0, fontSize: '11px', lineHeight: 1.5, color: 'var(--vscode-descriptionForeground)' };
const ERROR = { ...HINT, color: 'var(--vscode-errorForeground)', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' };
const ROW = { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' };
const POLL_MS = 700;

const request = async (path, body) => readAnswer(await fetch(`/api/external-chats/${path}`, body === undefined ? undefined : {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
}));

/**
 * Settings: Claude Code and Antigravity CLI as agents of the chat. Off by
 * default. It shows what each one lacks and starts only what the user presses;
 * a running installation goes on when the settings are closed.
 */
export default function ExternalChatsSettings({ showConfirm, theme, uiScale }) {
  const { t } = useTranslation();
  const [enabled, setEnabled] = useState(null);
  const [state, setState] = useState(null);
  const [job, setJob] = useState(null);
  const [events, setEvents] = useState([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [signingIn, setSigningIn] = useState(null); // { agent, term_id, folder }

  const refresh = useCallback(async () => {
    const next = await request('setup');
    setState(next);
    return next;
  }, []);

  useEffect(() => {
    let left = false;
    request('settings')
      .then(({ enabled: on }) => { if (!left) setEnabled(on); })
      .catch((err) => { if (!left) setError(err.message); });
    return () => { left = true; };
  }, []);

  useEffect(() => {
    if (!enabled) { setState(null); return undefined; }
    let left = false;
    refresh()
      .then((next) => { if (!left && next.job?.state === 'running') { setEvents(next.job.events); setJob(next.job); } })
      .catch((err) => { if (!left) setError(err.message); });
    return () => { left = true; };
  }, [enabled, refresh]);

  // What was installed or signed in is read by an agent when it starts.
  const agentsChanged = useCallback(async () => {
    await request('setup/restart', {});
    window.dispatchEvent(new Event(EXTERNAL_CHATS_EVENT));
  }, []);

  const watchSignIn = useSignInWatch(() => {
    setSigningIn(null);
    Promise.all([agentsChanged(), refresh()]).catch((err) => setError(err.message));
    return true;
  });

  const running = job?.state === 'running';
  useEffect(() => {
    if (!running) return undefined;
    let left = false;
    let timer = 0;
    let last = events.length ? events[events.length - 1].n : 0;
    const poll = async () => {
      try {
        const { job: now } = await request(`setup/job?since=${last}`);
        if (left || !now) return;
        if (now.events.length) last = now.events[now.events.length - 1].n;
        setEvents(held => mergeEvents(held, now.events));
        if (now.state === 'running') { timer = setTimeout(poll, POLL_MS); return; }
        setJob(now);
        if (now.state === 'done') await agentsChanged();
        await refresh();
      } catch (err) {
        if (!left) { setError(err.message); setJob(null); }
      }
    };
    timer = setTimeout(poll, POLL_MS);
    return () => { left = true; clearTimeout(timer); };
    // `events` seeds the position only when a job starts.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, refresh, agentsChanged]);

  // Runs one press: its failure is shown, and it cannot be pressed twice.
  const press = async (work) => {
    setBusy(true);
    setError('');
    try { await work(); } catch (err) { setError(err.message); } finally { setBusy(false); }
  };

  const toggle = (on) => press(async () => {
    setEnabled((await request('settings', { enabled: on })).enabled);
    window.dispatchEvent(new Event(EXTERNAL_CHATS_EVENT));
  });

  const install = (id, agent) => press(async () => {
    const question = id === 'claude'
      ? t('externalChats.claudeInstallQuestion', {
        parts: agent.downloads.map(part => `• ${t(`externalChats.claudeParts.${part}`, {
          adapter: agent.adapter, folder: state.folders.agent, launcher: agent.launcher,
        })}`).join('\n'),
      })
      : t('externalChats.antigravityInstallQuestion', { folder: state.folders.programs });
    const agreed = await showConfirm(question, t('externalChats.installTitle', { agent: AGENT_LABELS[id] }), {
      okLabel: t('externalChats.install'),
    });
    if (!agreed) return;
    const { job: started } = await request('setup/install', { agent: id });
    setEvents([]);
    setJob(started);
  });

  const signIn = (id) => press(async () => {
    setSigningIn({ ...await request('setup/sign-in', { agent: id }), agent: id });
    watchSignIn(id);
  });

  const checkAgain = () => press(async () => { await refresh(); await agentsChanged(); });

  const progress = jobProgress(events);
  const jobLine = (id) => job?.kind === `install_${id}` && (
    <>
      {running && (
        <div role="status" style={ROW}>
          <Loader2 size={13} className="animate-spin" />
          <span style={{ fontSize: '12px' }}>
            {t(`externalChats.jobSteps.${progress.step || 'starting'}`)}{progress.percent !== null && ` ${progress.percent}%`}
          </span>
          <button type="button" className="vscode-button-secondary" onClick={() => press(() => request('setup/cancel', {}))}>
            {t('common.cancel', 'Cancel')}
          </button>
          <span style={{ ...HINT, flexBasis: '100%', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{progress.message}</span>
        </div>
      )}
      {job.state === 'cancelled' && <p style={HINT}>{t('externalChats.cancelled')}</p>}
      {job.state === 'error' && <p role="alert" style={ERROR}>{job.error.message}</p>}
    </>
  );

  return (
    <div className="flex flex-col" style={{ gap: '6px', borderTop: '1px solid var(--vscode-border)', paddingTop: '12px' }} data-external-chats>
      <label className="vscode-sidebar-section-title" style={{ padding: 0 }}>{t('externalChats.title')}</label>
      <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '12px', color: 'var(--vscode-text-fg)' }}>
        <input type="checkbox" checked={enabled === true} disabled={enabled === null || busy} onChange={(e) => toggle(e.target.checked)} />
        {t('externalChats.enable')}
      </label>
      <p style={HINT}>{t('externalChats.hint')}</p>
      {error && <p role="alert" style={ERROR}>{error}</p>}
      {enabled && !state && !error && (
        <div style={ROW}><Loader2 size={13} className="animate-spin" /><span style={HINT}>{t('externalChats.checking')}</span></div>
      )}
      {enabled && state && Object.entries(state.agents).map(([id, agent]) => {
        const action = setupAction(id, agent);
        const installing = running && job.kind === `install_${id}`;
        return (
          <section key={id} data-agent={id} data-status={agent.status} style={{ display: 'flex', flexDirection: 'column', gap: '4px', padding: '6px 0' }}>
            <strong style={{ fontSize: '12px' }}>{AGENT_LABELS[id]}</strong>
            <p style={HINT}>{t(`externalChats.status.${agent.status}`, { agent: AGENT_LABELS[id], version: agent.version, needs: agent.needs })}</p>
            {agent.api_key && <p role="alert" style={{ ...HINT, color: 'var(--vscode-fg-warning)' }}>{t('externalChats.apiKey', { key: agent.api_key })}</p>}
            {!installing && signingIn?.agent !== id && (
              <div style={ROW}>
                {action === 'install' && (
                  <button type="button" className="vscode-button-secondary" disabled={busy || running} onClick={() => install(id, agent)}>{t('externalChats.install')}</button>
                )}
                {action === 'sign_in' && (
                  <button type="button" className="vscode-button-secondary" disabled={busy || running} onClick={() => signIn(id)}>{t('externalChats.signIn')}</button>
                )}
                {agent.status !== 'ok' && (
                  <button type="button" className="vscode-button-secondary" disabled={busy || running} onClick={checkAgain}>{t('externalChats.checkAgain')}</button>
                )}
              </div>
            )}
            {signingIn?.agent === id && (
              <SignInTerminal terminal={signingIn} theme={theme} uiScale={uiScale} onCancel={() => setSigningIn(null)} />
            )}
            {jobLine(id)}
          </section>
        );
      })}
    </div>
  );
}
