import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import type { Tab } from './macDrafts';
import { convertToPdf, LiveDocument, openLive, useLive } from './macLive';

const post = vi.hoisted(() => vi.fn());
const chosen = vi.hoisted(() => ({ value: null as { live_autosave_seconds?: number } | null }));
vi.mock('./api', () => ({ apiPost: post }));
vi.mock('./preferences', () => ({ currentPreferences: () => chosen.value }));

beforeEach(() => {
  vi.useFakeTimers();
  post.mockResolvedValue({ data: { document: 'a'.repeat(32), result: 'ok' } });
});
afterEach(() => {
  post.mockReset();
  vi.useRealTimers();
});

const tab = (kind: string) => ({ kind, text: '', format: 'plain', page: 0 }) as Tab;
const copies = () => post.mock.calls.filter(([, , options]) => options.body.operation === 'checkpoint').length;

async function edited(seconds: number | null) {
  chosen.value = seconds === null ? null : { live_autosave_seconds: seconds };
  const doc = new LiveDocument(tab('writer'), false);
  await vi.advanceTimersByTimeAsync(0);
  doc.send('text', 'A');
  await vi.advanceTimersByTimeAsync(0);
  return doc;
}

test('the saved interval decides when a copy is made; without settings the safest one is used', async () => {
  await edited(null);
  await vi.advanceTimersByTimeAsync(4100);
  expect(copies()).toBe(1);
  post.mockClear();
  const doc = await edited(60);
  await vi.advanceTimersByTimeAsync(30_000);
  doc.send('text', 'B');
  await vi.advanceTimersByTimeAsync(29_000);
  expect(copies()).toBe(0);
  // Typing again does not postpone the copy: a minute after the first change it is made.
  await vi.advanceTimersByTimeAsync(1100);
  expect(copies()).toBe(1);
});

test('off means no copies until the document itself is switched on', async () => {
  const doc = await edited(0);
  await vi.advanceTimersByTimeAsync(700_000);
  expect([doc.autosave, copies()]).toEqual([false, 0]);
  doc.toggleAutosave();
  await vi.advanceTimersByTimeAsync(4100);
  expect([doc.autosave, copies()]).toEqual([true, 1]);
});

test('switching autosave off in one document leaves the other one on', async () => {
  const first = await edited(15);
  const second = await edited(15);
  first.toggleAutosave();
  post.mockClear();
  await vi.advanceTimersByTimeAsync(16_000);
  expect([first.autosave, second.autosave, copies()]).toEqual([false, true, 1]);
  expect(first.recovery).toContain('Autosave off');
});

test('several copies are restored together, one of them as an earlier version', async () => {
  chosen.value = null;
  openLive(tab('writer'), false, 'b'.repeat(32), undefined, 1_700_000_000_000);
  openLive(tab('sheets'), false, 'c'.repeat(32));
  openLive(tab('slides'), false, 'd'.repeat(32));
  await vi.advanceTimersByTimeAsync(0);
  const sent = post.mock.calls.map(([, , options]) => options.body).filter((body) => body.operation === 'restore');
  expect(sent.map((body) => [body.kind, body.document[0], body.version])).toEqual([
    ['writer', 'b', 1_700_000_000_000], ['sheets', 'c', undefined], ['slides', 'd', undefined]]);
});

test('Office to PDF reports what happened, including a file from elsewhere', async () => {
  post.mockResolvedValue({ data: { result: 'ok', name: 'a.pdf' } });
  expect(await convertToPdf('writer')).toBe('Saved a.pdf.');
  post.mockResolvedValue({ data: { result: 'unknown' } });
  expect(await convertToPdf('sheets')).toContain('saved by this Mac');
  post.mockRejectedValue(new Error('gone'));
  expect(await convertToPdf('slides')).toContain('Nothing was saved');
});

test('an autosave right after a command does not leave the toolbar with an old state', async () => {
  chosen.value = { live_autosave_seconds: 15 };
  let redo = 'enabled';
  post.mockImplementation((_path, _check, { body }) => Promise.resolve({ data: {
    document: 'a'.repeat(32), result: body.operation === 'close' ? 'closed' : 'ok',
    ...(body.operation === 'checkpoint' ? {} : { geometry: Array(15).fill(1), png: 'AAAA', selection: { canredo: redo } }),
  } }));
  for (const open of renderHook(() => useLive('writer')).result.current.documents) open.send('close');
  await vi.advanceTimersByTimeAsync(0);
  openLive(tab('writer'));
  const doc = renderHook(() => useLive('writer')).result.current.doc as LiveDocument;
  await vi.advanceTimersByTimeAsync(0);
  doc.send('redo');
  await vi.advanceTimersByTimeAsync(100);
  // The engine reports the new state a moment after its answer, and meanwhile the copy is made.
  redo = 'disabled';
  doc.send('checkpoint');
  await vi.advanceTimersByTimeAsync(1000);
  expect(doc.selection.canredo).toBe('disabled');
  await vi.advanceTimersByTimeAsync(5000);
  const reads = post.mock.calls.length;
  await vi.advanceTimersByTimeAsync(20_000);
  expect(post.mock.calls.length).toBe(reads);
});

test.each([1000, 3000])('a state that the engine reports %i ms late still reaches the toolbar', async (late) => {
  chosen.value = { live_autosave_seconds: 0 };
  let redo = 'enabled';
  post.mockImplementation((_path, _check, { body }) => Promise.resolve({ data: {
    document: 'a'.repeat(32), result: body.operation === 'close' ? 'closed' : 'ok',
    geometry: Array(15).fill(1), png: 'AAAA', selection: { canredo: redo },
  } }));
  for (const open of renderHook(() => useLive('writer')).result.current.documents) open.send('close');
  await vi.advanceTimersByTimeAsync(0);
  openLive(tab('writer'));
  const doc = renderHook(() => useLive('writer')).result.current.doc as LiveDocument;
  await vi.advanceTimersByTimeAsync(10_000);
  doc.send('redo');
  await vi.advanceTimersByTimeAsync(late);
  redo = 'disabled';
  await vi.advanceTimersByTimeAsync(4000);
  expect(doc.selection.canredo).toBe('disabled');
});
