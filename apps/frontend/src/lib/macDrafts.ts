import { useSyncExternalStore } from 'react';

import { apiPost, type RequestOptions } from './api';
import { DOCUMENT_TYPES, type DocumentType } from './catalog';

export const mac = window.location.protocol === 'ioaiapp:';
export type Kind = DocumentType['id'];
type Snapshot = { kind: Kind; text: string; format: string; page: number };
export type Tab = Snapshot & { opened: boolean; undo: Snapshot[]; redo: Snapshot[]; id: number; name: string; dirty: boolean; png: string; notice: string; copy?: string; tracking: boolean; status: string };
type Copy = { kind: Kind | 'damaged'; document: string; modified: number };
type Reply = { result: string; name?: string; png?: string; document?: string; copies?: Copy[] } & Partial<Snapshot>;
function valid(value: unknown): value is Reply {
  if (!value || typeof value !== 'object' || !('result' in value)) return false;
  const data = value as Reply;
  switch (data.result) {
    case 'list': return Array.isArray(data.copies) && data.copies.every(item => typeof item.document === 'string' &&
      typeof item.modified === 'number' && (item.kind === 'damaged' || DOCUMENT_TYPES.some(t => t.id === item.kind)));
    case 'restore': return typeof data.text === 'string' && typeof data.page === 'number' &&
      typeof data.format === 'string' && DOCUMENT_TYPES.some(t => t.id === data.kind);
    case 'checkpoint': return typeof data.document === 'string';
    case 'saved': return typeof data.name === 'string' && typeof data.png === 'string';
    case 'preview': return typeof data.png === 'string';
    default: return ['cancelled', 'refused', 'unknown', 'busy', 'removed', 'full', 'unavailable'].includes(data.result);
  }
}
const call = async (body: RequestOptions['body']) =>
  (await apiPost('/api/v1/macos/workspace/', valid, { body, timeoutMs: 900000 })).data;
const blank = (kind: Kind, id: number): Tab => ({
  id, kind, opened: false, undo: [], redo: [], name: 'Untitled ' + id, text: '', page: 0, format: 'plain', dirty: false, png: '', notice: '', tracking: false, status: '',
});
const tabs = DOCUMENT_TYPES.map(({ id }, i) => blank(id, i + 1));
const selected = { writer: 1, sheets: 2, slides: 3 };
const recent: (Snapshot & { name: string })[] = [];
let counter = 3;
let revision = 0;
let busy = false;
let message = '';
let copies: Copy[] = [];
const timers = new Map<number, number>();
const writing = new Set<number>();
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
const emit = () => { revision++; listeners.forEach(fn => fn()); };
const snapshot = ({ kind, text, page, format }: Snapshot): Snapshot => ({ kind, text, page, format });
const current = (kind: Kind) => tabs.find(tab => tab.id === selected[kind]) as Tab;
export function useDrafts() {
  useSyncExternalStore(subscribe, () => revision);
  return { tabs, current, recent, copies, busy, message, full: tabs.length >= 12 };
}
export function markOpened(tab: Tab) {
  if (!tab.opened) { tab.opened = true; emit(); }
}
export function select(tab: Tab) {
  tab.opened = true;
  selected[tab.kind] = tab.id;
  window.location.hash = '#/' + tab.kind;
  emit();
}
export function create(kind: Kind, text = '', page = 0, format = 'plain') {
  if (tabs.length >= 12) return;
  const tab = { ...blank(kind, ++counter), text, page, format, dirty: !!text };
  tabs.push(tab);
  select(tab);
}
export function close(tab: Tab) {
  if (busy || tab.dirty || writing.has(tab.id)) return;
  window.clearTimeout(timers.get(tab.id));
  timers.delete(tab.id);
  const active = window.location.hash === '#/' + tab.kind && selected[tab.kind] === tab.id;
  const other = tabs.find(item => item !== tab && item.kind === tab.kind);
  if (other) {
    tabs.splice(tabs.indexOf(tab), 1);
    if (selected[tab.kind] === tab.id) selected[tab.kind] = other.id;
    emit();
  } else {
    Object.assign(tab, blank(tab.kind, tab.id), { copy: undefined });
    if (active) {
      const next = tabs.find(item => item.opened);
      if (next) select(next);
      else window.location.hash = '#/home';
    }
    emit();
  }
}
export function discard(tab: Tab) {
  if (busy || writing.has(tab.id)) return;
  tab.dirty = false;
  close(tab);
}
export function travel(tab: Tab, direction: 'undo' | 'redo') {
  if (busy) return;
  const previous = tab[direction].pop();
  if (!previous) return;
  tab[direction === 'undo' ? 'redo' : 'undo'].push(snapshot(tab));
  applyEdit(tab, previous.text, previous.page, previous.format);
}
export function edit(tab: Tab, text: string, page = tab.page, format = tab.format) {
  if (busy || (text === tab.text && page === tab.page && format === tab.format)) return;
  if (text.length <= 50000) {
    tab.undo.push(snapshot(tab));
    if (tab.undo.length > 40) tab.undo.shift();
    tab.redo = [];
  }
  applyEdit(tab, text, page, format);
}
function applyEdit(tab: Tab, text: string, page: number, format: string) {
  if (busy) return;
  if (text.length > 50000) { tab.notice = 'Limit reached · 50,000 characters'; emit(); return; }
  Object.assign(tab, { text, page, format, dirty: true, png: '', notice: '' });
  if (tab.tracking) {
    window.clearTimeout(timers.get(tab.id));
    tab.status = text.trim() ? 'Updating recovery copy…' : 'Empty draft · Previous copy retained';
    if (text.trim()) timers.set(tab.id, window.setTimeout(() => void checkpoint(tab), 700));
  }
  emit();
}
export function showPage(tab: Tab, page: number) {
  Object.assign(tab, { page, png: '', notice: '' });
  emit();
}
async function checkpoint(tab: Tab) {
  if (!tab.tracking || !tab.text.trim() || writing.has(tab.id)) return;
  writing.add(tab.id);
  const saved = snapshot(tab);
  tab.status = 'Saving recovery copy…';
  emit();
  try {
    const data = await call({ operation: 'checkpoint', ...saved, document: tab.copy });
    if (data.document) {
      tab.copy = data.document;
      tab.status = 'Recovery copy saved';
    } else tab.status = 'Recovery full · Remove a copy and retry';
  } catch {
    tab.status = 'Recovery failed · Save a new file';
  } finally {
    writing.delete(tab.id);
    if (tab.text !== saved.text || tab.format !== saved.format) {
      window.clearTimeout(timers.get(tab.id));
      if (tab.text.trim()) void checkpoint(tab);
      else tab.status = 'Empty draft · Previous copy retained';
    }
    emit();
  }
}
export function toggle(tab: Tab) {
  if (writing.has(tab.id)) return;
  tab.tracking = !tab.tracking;
  if (tab.tracking) void checkpoint(tab);
  else {
    window.clearTimeout(timers.get(tab.id));
    tab.status = 'Stopped · Previous copy retained';
    tab.copy = undefined;
  }
  emit();
}
// Only one sandboxed render at a time. A queued save takes priority over the next idle preview.
let rendering: Promise<Reply> | undefined;
export async function livePreview(tab: Tab, cancelled: () => boolean) {
  while (rendering) {
    try { await rendering; } catch { /* reported by the initiating view */ }
  }
  if (busy || cancelled() || !tab.text.trim()) return;
  const source = snapshot(tab);
  rendering = call({ operation: 'preview', ...source });
  try {
    const reply = await rendering;
    if (cancelled() || busy || source.text !== tab.text || source.page !== tab.page || source.format !== tab.format) return;
    if (reply.png) tab.png = reply.png;
    else tab.notice = 'Live preview unavailable. Check the local engine.';
    emit();
  } catch {
    if (!cancelled() && !busy) { tab.notice = 'Live preview failed. Your draft is still here.'; emit(); }
  } finally { rendering = undefined; }
}
export async function run(tab: Tab, operation: 'preview' | 'save' | 'pdf' | 'resume') {
  if (busy || (operation === 'resume' && tabs.length >= 12)) return;
  busy = true;
  tab.notice = 'Waiting for the native dialog or LibreOffice…';
  emit();
  try {
    if (rendering) await rendering.catch(() => undefined);
    const data = await call(operation === 'resume' ? { operation, kind: tab.kind } : { operation, ...snapshot(tab) });
    if (data.png) tab.png = data.png;
    if (data.result === 'saved' && data.name) {
      if (operation === 'save') {
        tab.name = data.name;
        tab.dirty = false;
        recent.unshift({ ...snapshot(tab), name: tab.name });
        recent.splice(10);
      }
      tab.notice = 'Saved ' + data.name;
    } else if (data.result === 'restore' && data.kind) {
      tab.notice = '';
      create(data.kind, data.text, data.page, data.format);
    } else {
      const labels: Record<string, string> = { preview: 'Rendered from the exported file', cancelled: 'Cancelled',
        unknown: 'Choose an unchanged file from the last ten exports of this session.', refused: 'Choose a new local filename.',
        unavailable: 'Install the matching Engine folder beside the app.', busy: 'Another operation is running.' };
      tab.notice = labels[data.result] ?? 'Operation unavailable';
    }
  } catch { tab.notice = 'Operation failed. Check the engine and destination. Your draft is still here.'; }
  finally { busy = false; emit(); }
}
export function forget(index: number) { recent.splice(index, 1); emit(); }
export async function recover(operation: 'list' | 'restore' | 'remove', document?: string) {
  if (busy || (operation === 'restore' && tabs.length >= 12)) return;
  busy = true;
  message = '';
  emit();
  try {
    const data = await call({ operation, document });
    if (data.copies) copies = data.copies;
    if (data.result === 'restore' && data.kind) create(data.kind, data.text, data.page, data.format);
    if (data.result === 'removed') {
      copies = copies.filter(item => item.document !== document);
      for (const tab of tabs) if (tab.copy === document) {
        window.clearTimeout(timers.get(tab.id));
        Object.assign(tab, { tracking: false, copy: undefined, status: 'Recovery copy removed' });
      }
    }
  } catch { message = 'Could not read or update the recovery copy.'; }
  finally { busy = false; emit(); }
}
