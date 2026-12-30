/** Hash routes: the server only ever serves "/", so no catch-all fallback is needed. */
import { useEffect, useSyncExternalStore } from 'react';

import { startAction, type PendingAction } from './timing';

/** `group` orders the navigation rail. `label` is also the page's heading and window title. */
export const ROUTES = [
  { id: 'home', label: 'Home', group: 'start' },
  { id: 'recent', label: 'Recent', group: 'start' },
  { id: 'writer', label: 'Writer', group: 'create' },
  { id: 'sheets', label: 'Sheets', group: 'create' },
  { id: 'slides', label: 'Slides', group: 'create' },
  { id: 'templates', label: 'Templates', group: 'create' },
  { id: 'pdf', label: 'PDF Studio', group: 'files' },
  { id: 'ocr', label: 'Document OCR', group: 'files' },
  { id: 'locker', label: 'Secure Locker', group: 'files' },
  { id: 'ai', label: 'AI Assistant', group: 'intelligence' },
  { id: 'translator', label: 'Translator', group: 'intelligence' },
  { id: 'formula', label: 'Formula Builder', group: 'intelligence' },
  { id: 'recovery', label: 'Recovery', group: 'manage' },
  { id: 'macros', label: 'Macro Manager', group: 'manage' },
  { id: 'jobs', label: 'Jobs', group: 'manage' },
  { id: 'settings', label: 'Settings', group: 'manage' },
] as const;

export const NAV_GROUPS = [
  { id: 'start', name: '' },
  { id: 'create', name: 'Create' },
  { id: 'files', name: 'Files' },
  { id: 'intelligence', name: 'Intelligence' },
  { id: 'manage', name: 'Manage' },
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
