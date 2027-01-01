/**
 * Settings saved by the local service. Browser storage is not used: the local origin changes with every launch.
 * Until they are loaded, or if loading fails, the screen says so and nothing is assumed to be saved.
 */
import { useSyncExternalStore } from 'react';

import { apiGet, apiPost, isPreferences, type Preferences } from './api';
import { setTheme } from './theme';

let current: Preferences | null = null;
const listeners = new Set<() => void>();

function publish(value: Preferences | null): void {
  current = value;
  if (value) setTheme(value.theme);
  listeners.forEach((listener) => listener());
}

export async function loadPreferences(signal?: AbortSignal): Promise<void> {
  const { data } = await apiGet('/api/v1/settings/', isPreferences, { signal });
  publish(data);
}

/** Resolves to false if nothing was saved. */
export async function savePreferences(change: Partial<Preferences>): Promise<boolean> {
  if (!current) return false;
  try {
    const { data } = await apiPost('/api/v1/settings/', isPreferences, { body: { ...current, ...change } });
    publish(data);
    return true;
  } catch {
    return false;
  }
}

/** The settings now, for code outside a component. */
export const currentPreferences = () => current;

export const forgetPreferences = () => publish(null);

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function usePreferences(): Preferences | null {
  return useSyncExternalStore(subscribe, () => current);
}
