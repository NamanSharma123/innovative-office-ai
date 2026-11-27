/** Hash routes: the server only ever serves "/", so no catch-all fallback is needed. */
import { useEffect, useSyncExternalStore } from 'react';

import { startAction, type PendingAction } from './timing';

export const ROUTES = [
  { id: 'home', label: 'Home' },
  { id: 'recent', label: 'Recent' },
  { id: 'templates', label: 'Templates' },
  { id: 'tools', label: 'Tools' },
  { id: 'ai', label: 'AI' },
  { id: 'jobs', label: 'Jobs' },
  { id: 'settings', label: 'Settings' },
] as const;

export type RouteId = (typeof ROUTES)[number]['id'];

export function parseRoute(hash: string): RouteId {
  const name = hash.replace(/^#\/?/, '');
  return ROUTES.find((route) => route.id === name)?.id ?? 'home';
}

let navigation: PendingAction | null = null;

function subscribe(notify: () => void): () => void {
  const onChange = () => {
    navigation = startAction('navigate');
    notify();
  };
  window.addEventListener('hashchange', onChange);
  return () => window.removeEventListener('hashchange', onChange);
}

export function useRoute(): RouteId {
  return useSyncExternalStore(subscribe, () => parseRoute(window.location.hash));
}

/**
 * Called by a page once it is on screen (after its lazy chunk loaded).
 * `onArrive` runs only when the user navigated here, not on the first load.
 */
export function usePageReady(onArrive: () => void): void {
  useEffect(() => {
    if (!navigation) return;
    navigation.rendered('ok');
    navigation = null;
    onArrive();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once when the page appears
  }, []);
}
