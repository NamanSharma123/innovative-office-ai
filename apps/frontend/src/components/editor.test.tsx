import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { EditorStage } from './editor';

const WRITER = { id: 'writer', name: 'Writer', summary: 'Letters', formats: 'DOCX' } as const;
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetchMock = vi.fn<typeof fetch>();
const status = (state: string, extra: object = {}) => ({
  state, reason: '', kind: 'writer', title: 'Untitled', modified: false, timings: {}, ...extra,
});
let current = status('none');
let overrides: Record<string, () => Response> = {};

const posts = (path: string) =>
  fetchMock.mock.calls.filter(([url, init]) => String(url) === path && init?.method === 'POST')
    .map(([, init]) => JSON.parse(String(init?.body)));

beforeEach(() => {
  fetchMock.mockReset();
  current = status('none');
  overrides = {};
  fetchMock.mockImplementation(async (input) => {
    const path = String(input);
    if (overrides[path]) return overrides[path]();
    if (path === '/api/v1/editor/status/') return reply(current);
    return reply({});
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} unobserve() {} });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('opening starts the document inside the window with the measured area, and nothing else', async () => {
  render(<EditorStage type={WRITER} onClosed={() => undefined} />);
  await waitFor(() => expect(posts('/api/v1/editor/documents/')).toHaveLength(1));
  const [body] = posts('/api/v1/editor/documents/');
  expect(Object.keys(body).sort()).toEqual(['region', 'type']);
  expect(body.type).toBe('writer');
  expect(Object.keys(body.region).sort()).toEqual(['height', 'viewport_width', 'width', 'x', 'y']);
  // no save dialog, no create job, no separate window
  expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/documents/create/'))).toBe(false);
});

test('a document that is already open is picked up again instead of started twice', async () => {
  current = status('ready');
  render(<EditorStage type={WRITER} onClosed={() => undefined} />);
  await waitFor(() => expect(posts('/api/v1/editor/overlay/').some((body) => body.open === false)).toBe(true));
  expect(posts('/api/v1/editor/documents/')).toHaveLength(0);
});

test('toolbar buttons send only the name of a command, and are off until the editor is ready', async () => {
  current = status('starting');
  const user = userEvent.setup();
  const { rerender } = render(<EditorStage type={WRITER} onClosed={() => undefined} />);
  expect((screen.getByRole('button', { name: 'Bold' }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
  current = status('ready');
  rerender(<EditorStage type={WRITER} onClosed={() => undefined} />);
  await waitFor(() => expect((screen.getByRole('button', { name: 'Bold' }) as HTMLButtonElement).disabled).toBe(false));
  await user.click(screen.getByRole('button', { name: 'Bold' }));
  await user.click(screen.getByRole('button', { name: /Table 3/ }));
  expect(posts('/api/v1/editor/command/')).toEqual([
    { name: 'bold', arguments: {} }, { name: 'insert_table', arguments: { columns: 3, rows: 3 } },
  ]);
});

test('the formatting toolbar offers only what the document type supports', async () => {
  current = status('ready', { kind: 'sheets' });
  render(<EditorStage type={{ id: 'sheets', name: 'Sheets', summary: '', formats: 'XLSX' }} onClosed={() => undefined} />);
  expect(screen.getByRole('button', { name: 'Bold' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: /Table 3/ })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Bullet list' })).toBeNull();
});

test('closing with unsaved changes asks first, hides the editor while asking, and can discard', async () => {
  current = status('ready', { modified: true });
  overrides['/api/v1/editor/close/'] = () => reply({ code: 'conflict', message: 'x', reason: 'unsaved_changes' }, 409);
  const onClosed = vi.fn();
  const user = userEvent.setup();
  render(<EditorStage type={WRITER} onClosed={onClosed} />);
  await waitFor(() => expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(false));
  await user.click(screen.getByRole('button', { name: 'Close document' }));
  expect(await screen.findByRole('alertdialog')).toBeTruthy();
  await waitFor(() => expect(posts('/api/v1/editor/overlay/').some((body) => body.open === true)).toBe(true));
  expect(onClosed).not.toHaveBeenCalled();
  overrides['/api/v1/editor/close/'] = () => reply({});
  await user.click(screen.getByRole('button', { name: 'Close without saving' }));
  await waitFor(() => expect(onClosed).toHaveBeenCalled());
  expect(posts('/api/v1/editor/close/').map((body) => body.discard)).toEqual([false, true]);
});

test('an editor that stops answering is reported and the rest of the screen stays usable', async () => {
  current = status('unresponsive', { reason: 'editor_not_answering' });
  const onClosed = vi.fn();
  const user = userEvent.setup();
  render(<EditorStage type={WRITER} onClosed={onClosed} />);
  expect((await screen.findByRole('alert')).textContent).toMatch(/The editor is not answering/);
  expect((screen.getByRole('button', { name: 'Bold' }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole('button', { name: 'Close document' }) as HTMLButtonElement).disabled).toBe(false);
  await user.click(screen.getByRole('button', { name: 'Close document' }));
  expect(posts('/api/v1/editor/close/')).toHaveLength(1);
});

test('a start that takes longer than the ordinary 5 seconds is not shown as a failed request', async () => {
  // The server checks the firewall before it starts the editor; on a busy computer that took 10 to 20 seconds.
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  try {
    let startSignal: AbortSignal | undefined;
    fetchMock.mockImplementation(async (input, init) => {
      const path = String(input);
      if (path === '/api/v1/editor/documents/') {
        startSignal = init?.signal ?? undefined;
        return new Promise<Response>((resolve, reject) => {
          startSignal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
          setTimeout(() => resolve(reply({}, 202)), 20_000);
        });
      }
      return path === '/api/v1/editor/status/' ? reply(current) : reply({});
    });
    render(<EditorStage type={WRITER} onClosed={() => undefined} />);
    await vi.advanceTimersByTimeAsync(8_000);
    expect(startSignal).toBeDefined();
    expect(startSignal?.aborted).toBe(false);
    expect(screen.queryByText('The request failed.')).toBeNull();
    await vi.advanceTimersByTimeAsync(15_000);
    expect(screen.queryByText('The request failed.')).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});
