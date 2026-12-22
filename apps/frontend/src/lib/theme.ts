/**
 * Applies the appearance. Saving it is the job of lib/preferences (the local origin changes with every launch,
 * so browser storage would be lost).
 */
import { useSyncExternalStore } from 'react';

export const THEMES = ['system', 'light', 'dark'] as const;
export type Theme = (typeof THEMES)[number];

/** Crystal White until a saved choice arrives (a valid saved choice, including System, replaces it). */
let current: Theme = 'light';
const listeners = new Set<() => void>();

export function setTheme(theme: Theme): void {
  current = theme;
  if (theme === 'system') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, () => current);
}

// The first paint is already Crystal White: no flash of the other theme while the saved choice is loaded.
if (typeof document !== 'undefined' && !document.documentElement.dataset.theme) document.documentElement.dataset.theme = 'light';
