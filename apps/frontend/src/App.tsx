import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';

import logo from './assets/logo.png';
import { ConnectionAlert, StatusBadge } from './components/ConnectionStatus';
import { ErrorBoundary } from './components/ErrorBoundary';
import { EngineProvider } from './components/documents';
import { Icon } from './components/icons';
import { OpenPalette, Palette, routeIcon } from './components/palette';
import { apiGet, isJobList } from './lib/api';
import { useEditorOverlay } from './lib/editorOverlay';
import { loadPreferences } from './lib/preferences';
import { NAV_GROUPS, ROUTES, useRoute, type RouteId } from './lib/router';
import { useConnection, type Connection } from './lib/useConnection';
import Home from './pages/Home';

// The first screen is in the main bundle; the others load when first opened.
const OfficeApp = lazy(() => import('./pages/Office'));
const PAGES = {
  formula: lazy(() => import('./pages/Formula')),
  recent: lazy(() => import('./pages/Recent')),
  templates: lazy(() => import('./pages/Templates')),
  pdf: lazy(() => import('./pages/PdfStudio')),
  ocr: lazy(() => import('./pages/OcrStudio')),
  locker: lazy(() => import('./pages/SecureLocker')),
  ai: lazy(() => import('./pages/Ai')),
  translator: lazy(() => import('./pages/Translator')),
  recovery: lazy(() => import('./pages/Recovery')),
  macros: lazy(() => import('./pages/Macros')),
  jobs: lazy(() => import('./pages/Jobs')),
};
const Settings = lazy(() => import('./pages/Settings'));

function CurrentPage({ route, connection }: { route: RouteId; connection: Connection }) {
  const connected = connection.state === 'connected';
  if (route === 'home') return <Home connected={connected} />;
  if (route === 'settings') return <Settings connection={connection} />;
  if (route === 'writer' || route === 'sheets' || route === 'slides') {
    return <OfficeApp key={route} type={route} connected={connected} />;
  }
  const Selected = PAGES[route];
  return <Selected connected={connected} />;
}

export const JOBS_CHECK_MS = 4_000;

/** How many background tasks are waiting or running, from the real job list. */
function useActiveJobs(connected: boolean): number {
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    const check = () => {
      if (document.hidden) return;
      apiGet('/api/v1/jobs/', isJobList, { signal: controller.signal }).then(
        ({ data }) => setCount(data.filter((job) => job.state === 'queued' || job.state === 'running').length),
        () => {},
      );
    };
    const timer = setInterval(check, JOBS_CHECK_MS);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [connected]);
  return count;
}

export function App() {
  const route = useRoute();
  const { connection, retry } = useConnection();
  const connected = connection.state === 'connected';
  const [palette, setPalette] = useState(false);
  const nativeMac = window.location.protocol === 'ioaiapp:';
  const editor = ['writer','sheets','slides'].includes(route);
  const [pinned,setPinned] = useState<boolean>();
  const floating = !(pinned ?? !(nativeMac && editor));
  const drawer = useRef<HTMLDialogElement>(null);
  const [drawerOpen,setDrawerOpen] = useState(false);
  const [filter,setFilter] = useState('');
  const matches = ROUTES.filter(item=>item.label.toLowerCase().includes(filter.trim().toLowerCase()));
  useEditorOverlay(!nativeMac && editor && drawerOpen);
  const menu = useRef<HTMLButtonElement>(null);
  const [narrow, setNarrow] = useState(false);
  const openPalette = useCallback(() => setPalette(true), []);
  const jobs = useActiveJobs(connected);

  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    // A failure leaves the system appearance; the Settings screen says that nothing was read.
    loadPreferences(controller.signal).catch(() => {});
    return () => controller.abort();
  }, [connected]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.isComposing || event.altKey) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase()==='b' && event.shiftKey) {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat && !document.querySelector('dialog[open]:not(.dashboard-drawer),[aria-modal=true]')) {
          menu.current?.click();
        }
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        if (nativeMac) {
          event.stopPropagation();
          if (event.repeat || document.querySelector('dialog[open]:not(.dashboard-drawer)')) return;
        }
        drawer.current?.close();
        setPalette((open) => !open);
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [nativeMac]);

  const navigation = (<nav className="sidebar" aria-label="Main" onKeyDown={event=>{
        if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
        const links=Array.from(event.currentTarget.querySelectorAll('a'));
        const index=links.indexOf(event.target as HTMLAnchorElement);
        if (index<0) return;
        const destinations:Record<string,number>={
          ArrowDown:(index+1)%links.length, ArrowUp:(index+links.length-1)%links.length,
          Home:0, End:links.length-1,
        };
        const next=destinations[event.key];
        if (next===undefined) return;
        event.preventDefault();
        links[next]?.focus();
      }} onClick={event=>{
        if ((event.target as Element).closest('a')) drawer.current?.close();
      }}>
        <p className="brand">
          <img src={logo} alt="" />
          <span className="brand-name">
            Innovative Office AI
            <span className="brand-owner">Innovative AI Solutions</span>
          </span>
        </p>
        <div className="sidebar-scroll">
          {floating && <input type="search" className="field" aria-label="Filter dashboard" placeholder="Find a tool"
            value={filter} onChange={e=>setFilter(e.target.value)} onKeyDown={e=>{
              if (e.nativeEvent.isComposing) return;
              if (e.key==='ArrowDown') e.currentTarget.parentElement?.querySelector('a')?.focus();
              if (e.key==='Enter' && matches.length===1) e.currentTarget.parentElement?.querySelector('a')?.click();
            }}/>}
          {floating && !matches.length && <p role="status">No matching tools</p>}
          {NAV_GROUPS.filter(group=>!floating || matches.some(item=>item.group===group.id)).map((group) => (
            <div key={group.id} className="nav-group">
              {group.name && <p className="nav-group-name">{group.name}</p>}
              <ul>
                {(floating ? matches : ROUTES).filter((item) => item.group === group.id).map((item) => (
                  <li key={item.id}>
                    <a href={`#/${item.id}`} aria-current={route === item.id ? 'page' : undefined}
                      title={narrow ? item.label : undefined}>
                      <Icon name={routeIcon(item.id)} className="size-[1.125rem] shrink-0" />
                      <span className="nav-label">{item.label}</span>
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div className="sidebar-foot">
          {floating ? <button className="rail-toggle" onClick={()=>{
            drawer.current?.close(); setDrawerOpen(false); setFilter(''); menu.current?.focus(); setPinned(true); setNarrow(false);
          }}><Icon name="expand" className="size-5"/>Pin dashboard</button> :
          <button type="button" className="rail-toggle" onClick={() => setNarrow(!narrow)} aria-pressed={narrow}>
            <Icon name={narrow ? 'expand' : 'collapse'} className="size-[1.125rem]" />
            <span className="nav-label">{narrow?'Expand the menu':'Collapse the menu'}</span>
          </button>}
        </div>
      </nav>);

  return (
    <EngineProvider connected={connected}>
    <OpenPalette.Provider value={openPalette}>
    <div className="app-shell" data-rail={floating?'drawer':narrow ? 'narrow' : 'wide'}>
      {/* A button: a hash link would collide with the hash routes. */}
      <button type="button" className="skip-link" onClick={() => document.getElementById('content')?.focus()}>
        Skip to content
      </button>
      {floating ? <dialog ref={drawer} id="dashboard-dialog" onClose={()=>{setDrawerOpen(false);setFilter('');}} aria-label="Dashboard" className="dashboard-drawer"
        onClick={event=>{ if (event.target===event.currentTarget) drawer.current?.close(); }}>
        <button aria-label="Close dashboard" className="drawer-x" onClick={()=>drawer.current?.close()}>
          <Icon name="close" className="size-5" />
        </button>
        {navigation}
      </dialog> : navigation}
      <div className="workspace">
        <header className="topbar">
            <button ref={menu} aria-label={floating?'Open dashboard':'Hide dashboard'} className="dashboard-toggle"
              aria-haspopup={floating?'dialog':undefined} aria-expanded={!floating || drawerOpen}
              aria-controls={floating?'dashboard-dialog':undefined} aria-keyshortcuts={nativeMac?'Meta+Shift+B':'Control+Shift+B'}
              title={nativeMac?'Dashboard  ⇧⌘B':'Dashboard  Ctrl+Shift+B'} onClick={()=>{
                if (floating) {
                  if (drawer.current?.open) drawer.current.close();
                  else if (drawer.current) {
                    drawer.current.showModal();
                    setDrawerOpen(true);
                    drawer.current.querySelector<HTMLAnchorElement>('a[aria-current="page"]')?.focus();
                  }
                } else setPinned(false);
              }}>
              <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" strokeWidth="1.8"
                strokeLinecap="round" aria-hidden="true"><path d="M3 5h18M3 12h18M3 19h18"/></svg>
            </button>
            {nativeMac && editor && <div id="office-quick" />}
          <button type="button" className="command-open" onClick={openPalette}>
            <Icon name="search" className="size-4" />
            <span>Search commands and recent files</span>
            <kbd className="ml-auto">{window.location.protocol === 'ioaiapp:' ? '⌘ K' : 'Ctrl K'}</kbd>
          </button>
          <div className="topbar-end">
            {jobs > 0 && <a className="jobs-chip" href="#/jobs">{jobs === 1 ? '1 task running' : `${jobs} tasks running`}</a>}
          </div>
        </header>
        <main id="content" tabIndex={-1}>
          <ConnectionAlert connection={connection} retry={retry} />
          <ErrorBoundary key={route}>
            <Suspense fallback={<p role="status" className="p-8">Loading screen</p>}>
              <CurrentPage route={route} connection={connection} />
            </Suspense>
          </ErrorBoundary>
        </main>
        <footer className="statusbar">
          <StatusBadge connection={connection} />
          <span>Works on this computer. No cloud services.</span>
          {connection.state === 'connected' && <span className="ml-auto">Version {connection.health.version}, internal alpha</span>}
        </footer>
      </div>
      {palette && <Palette connected={connected} onClose={() => setPalette(false)} />}
    </div>
    </OpenPalette.Provider>
    </EngineProvider>
  );
}
