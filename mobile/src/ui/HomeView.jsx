import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { FolderOpen, MessageCircle, PanelRight, Plus, Settings as SettingsIcon, Sparkles } from 'lucide-react';
import ChatList from './ChatList.jsx';
import ChatOptionsSheet from './ChatOptionsSheet.jsx';
import ChatView from './ChatView.jsx';
import ModelPicker from './ModelPicker.jsx';
import ProjectList from './ProjectList.jsx';
import { useBack } from './back.js';
import { TWO_PANE_QUERY, useMediaQuery } from './layout.js';
import { dayPart } from './when.js';
import { LOCAL_ROOT } from '../project/local.js';
import { withModelChoice, withoutChat } from '../project/settings.js';

const NEW_CHAT = '__new__';
const LOCAL_PROJECT = { root: LOCAL_ROOT, name: '' };

/**
 * The first screen: the phone's own chats, ready to use, and beside them the
 * projects mirrored to Google Drive, which ask for the account only when that
 * tab is opened. `covered` says a project is open over this screen.
 */
export default function HomeView({
  services, settings, session, connected, covered, onConnected, onOpenProject, onOpenSettings, onSettingsChange,
}) {
  const { t } = useTranslation();
  const [tab, setTab] = useState('chats');
  const [conversation, setConversation] = useState(null);
  const [openChatId, setOpenChatId] = useState(null);
  const [optionsFor, setOptionsFor] = useState(null);
  const [settingUp, setSettingUp] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const busyTurn = useRef(false);
  const wide = useMediaQuery(TWO_PANE_QUERY);

  const refresh = useCallback(async () => {
    try {
      setConversation(await session.conversation());
      setError('');
    } catch (err) {
      setError(t('home.loadFailed', { message: err?.message || String(err) }));
    }
  }, [session, t]);
  useEffect(() => { refresh(); }, [refresh]);

  useBack(tab === 'projects', () => setTab('chats'));
  useBack(Boolean(openChatId), () => { if (!busyTurn.current) setOpenChatId(null); });

  const chat = openChatId && openChatId !== NEW_CHAT
    ? conversation?.chats.find((candidate) => candidate.id === openChatId) || null
    : null;
  const newChat = () => setOpenChatId(NEW_CHAT);
  const hasModels = settings.connections.some((connection) => (connection.models || []).length);

  const rename = async (name) => {
    await session.renameChat(optionsFor.id, name);
    setOptionsFor(null);
    await refresh();
  };
  const remove = async () => {
    const { id } = optionsFor;
    await session.deleteChat(id);
    setOptionsFor(null);
    if (openChatId === id) setOpenChatId(null);
    await onSettingsChange(withoutChat(settings, id));
    await refresh();
  };

  const hero = (
    <div className="pad home-top">
      <section className="hero">
        <img src="./icon.png" alt="" className="hero-icon" />
        <h2>{t(`home.greeting.${dayPart()}`)}</h2>
        <p>{t('home.tagline')}</p>
        <button type="button" className="hero-ask" onClick={newChat}>
          <span>{t('home.ask')}</span>
          <span className="hero-plus"><Plus size={20} /></span>
        </button>
      </section>
      {!hasModels && (
        <button type="button" className="card setup-card" onClick={() => setSettingUp(true)}>
          <Sparkles size={22} className="row-icon" />
          <span className="row-main">
            <span className="row-title">{t('home.setupTitle')}</span>
            <span className="row-sub">{t('home.setupBody')}</span>
          </span>
        </button>
      )}
    </div>
  );

  const chatView = openChatId && (
    <ChatView
      services={services}
      settings={settings}
      project={LOCAL_PROJECT}
      session={session}
      conversation={conversation}
      chat={chat}
      onBack={() => setOpenChatId(null)}
      onChatCreated={(created) => setOpenChatId(created.id)}
      onChanged={refresh}
      onBusy={(value) => { busyTurn.current = value; setBusy(value); }}
      onOpenSettings={onOpenSettings}
      onSettingsChange={onSettingsChange}
      showBack={!wide}
    />
  );

  // The same two layouts as a project (ProjectView.jsx): the chat covers the
  // list on a phone and opens beside it on a wide screen. Both are one tree,
  // so turning the phone keeps the draft, the running turn and the scroll.
  const listPane = (
    <div
      className={`screen${wide ? ' pane-list' : ''}`}
      hidden={!wide && Boolean(openChatId)}
      {...(wide && busy ? { inert: '' } : {})}
    >
      <header className="bar">
        <h1>{t('app.name')}</h1>
        <div className="bar-actions">
          <button type="button" className="icon" onClick={onOpenSettings} aria-label={t('projects.settings')}><SettingsIcon size={22} /></button>
        </div>
      </header>
      <main className="scroll readable" hidden={tab !== 'chats'}>
        {error && <p className="error banner" role="alert">{error}</p>}
        <ChatList
          conversation={conversation}
          selectedId={wide ? openChatId : null}
          onOpen={setOpenChatId}
          onNew={newChat}
          onMore={setOptionsFor}
          header={hero}
        />
      </main>
      <main className="scroll readable" hidden={tab !== 'projects'}>
        <ProjectList
          services={services}
          active={tab === 'projects' && !covered}
          connected={connected}
          offlineProjects={settings.offlineProjects}
          onConnected={onConnected}
          onOpen={onOpenProject}
        />
      </main>
      <nav className="tabs">
        <button type="button" className={tab === 'chats' ? 'active' : ''} onClick={() => setTab('chats')}>
          <span className="tab-icon"><MessageCircle size={22} /></span><span>{t('project.chats')}</span>
        </button>
        <button type="button" className={tab === 'projects' ? 'active' : ''} onClick={() => setTab('projects')}>
          <span className="tab-icon"><FolderOpen size={22} /></span><span>{t('projects.title')}</span>
        </button>
      </nav>
    </div>
  );

  return (
    <>
      <div className={wide ? 'split' : 'layer'}>
        {listPane}
        <section className={wide ? 'pane-detail' : 'layer'} hidden={!wide && !openChatId}>
          {chatView}
          {!chatView && (
            <div className="screen center pane-empty">
              <PanelRight size={40} className="muted" />
              <p className="muted">{t('home.pickDetail')}</p>
            </div>
          )}
        </section>
      </div>
      {optionsFor && <ChatOptionsSheet chat={optionsFor} onRename={rename} onDelete={remove} onClose={() => setOptionsFor(null)} />}
      {settingUp && (
        <ModelPicker
          services={services}
          settings={settings}
          onSettingsChange={onSettingsChange}
          current={null}
          onPick={(choice) => { onSettingsChange(withModelChoice(settings, LOCAL_ROOT, null, choice)); setSettingUp(false); }}
          onClose={() => setSettingUp(false)}
          onOpenSettings={() => { setSettingUp(false); onOpenSettings(); }}
        />
      )}
    </>
  );
}
