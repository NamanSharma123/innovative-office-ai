import { Suspense, lazy, useEffect } from 'react';

import { ConnectionAlert, StatusBadge } from './components/ConnectionStatus';
import { ErrorBoundary } from './components/ErrorBoundary';
import { EngineProvider } from './components/documents';
import { BrandMark, Icon } from './components/icons';
import { loadPreferences } from './lib/preferences';
import { ROUTES, useRoute, type RouteId } from './lib/router';
import { useConnection, type Connection } from './lib/useConnection';
import Home from './pages/Home';

// The first screen is in the main bundle; the others load when first opened.
const PAGES = {
  templates: lazy(() => import('./pages/Templates')),
  tools: lazy(() => import('./pages/Tools')),
  ai: lazy(() => import('./pages/Ai')),
  jobs: lazy(() => import('./pages/Jobs')),
};
const Settings = lazy(() => import('./pages/Settings'));
const Recent = lazy(() => import('./pages/Recent'));

function CurrentPage({ route, connection }: { route: RouteId; connection: Connection }) {
  const connected = connection.state === 'connected';
  if (route === 'home') return <Home connected={connected} />;
  if (route === 'recent') return <Recent connected={connected} />;
  if (route === 'settings') return <Settings connection={connection} />;
  const Selected = PAGES[route];
  return <Selected connected={connected} />;
}

export function App() {
  const route = useRoute();
  const { connection, retry } = useConnection();
  const connected = connection.state === 'connected';
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    // A failure leaves the system appearance; the Settings screen says that nothing was read.
    loadPreferences(controller.signal).catch(() => {});
    return () => controller.abort();
  }, [connected]);
  return (
    <EngineProvider connected={connected}>
    <div className="app-shell">
      {/* A button: a hash link would collide with the hash routes. */}
      <button type="button" className="skip-link" onClick={() => document.getElementById('content')?.focus()}>
        Skip to content
      </button>
      <nav className="sidebar" aria-label="Main">
        <p className="brand">
          <BrandMark />
          <span className="brand-name">Innovative Office AI</span>
        </p>
        <ul>
          {ROUTES.map((item) => (
            <li key={item.id}>
              <a href={`#/${item.id}`} aria-current={route === item.id ? 'page' : undefined}>
                <Icon name={item.id} />
                <span>{item.label}</span>
              </a>
            </li>
          ))}
        </ul>
        <p className="sidebar-note">Works on this computer. No cloud services.</p>
      </nav>
      <div className="workspace">
        <header className="topbar">
          <StatusBadge connection={connection} />
        </header>
        <main id="content" tabIndex={-1}>
          <ConnectionAlert connection={connection} retry={retry} />
          <ErrorBoundary key={route}>
            <Suspense fallback={<p role="status" className="p-8">Loading screen</p>}>
              <CurrentPage route={route} connection={connection} />
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>
    </div>
    </EngineProvider>
  );
}
