import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { requestNew, requestOpen, takeNew, takeOpen } from '../lib/pendingOpen';
import { EngineProvider } from './documents';
import { EditorStage } from './editor';

const WRITER = { id: 'writer', name: 'Writer', summary: 'Letters', formats: 'DOCX' } as const;
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetchMock = vi.fn<typeof fetch>();
const status = (state: string, extra: Record<string, unknown> = {}) => {
  const base = { state, reason: '', kind: 'writer', title: 'Untitled', modified: false, timings: {}, ...extra };
  const open = state !== 'none';
  return {
    ...base, active: open ? 'doc-0000000000000001' : '',
    documents: open
      ? [{ id: 'doc-0000000000000001', kind: base.kind, title: base.title, state: state === 'ready' ? 'ready' : 'starting', modified: base.modified }]
      : [],
  };
};
let current = status('none');
let overrides: Record<string, () => Response> = {};
let engine: Record<string, unknown> = {};

const posts = (path: string) =>
  fetchMock.mock.calls.filter(([url, init]) => String(url) === path && init?.method === 'POST')
    .map(([, init]) => JSON.parse(String(init?.body)));

beforeEach(() => {
  fetchMock.mockReset();
  current = status('none');
  overrides = {};
  engine = { state: 'available', version: '26.8.3.1', opening_enabled: true, network_protection: 'protected' };
  takeOpen();
  fetchMock.mockImplementation(async (input) => {
    const path = String(input);
    if (overrides[path]) return overrides[path]();
    if (path === '/api/v1/engine/') return reply(engine);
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
  const bold = screen.getByRole('button', { name: 'Bold' });
  expect(bold.querySelector('svg')).toBeTruthy();
  bold.focus();
  await user.keyboard('{ArrowRight}');
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Italic' }));
  await user.click(bold);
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
          setTimeout(() => resolve(reply({ document_id: 'doc-0000000000000001' }, 202)), 20_000);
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

const THREE = [
  { id: 'doc-0000000000000001', kind: 'writer', title: 'Untitled', state: 'ready', modified: true },
  { id: 'doc-0000000000000002', kind: 'sheets', title: 'Untitled', state: 'ready', modified: true },
  { id: 'doc-0000000000000003', kind: 'slides', title: 'deck.pptx', state: 'ready', modified: false },
];
const withTabs = (active: string, kind: string) => ({ ...status('ready', { kind }), active, documents: THREE });

test('every open document is a tab; clicking one asks to show it and never saves or closes anything', async () => {
  current = withTabs('doc-0000000000000003', 'slides');
  const user = userEvent.setup();
  render(<EditorStage type={{ id: 'slides', name: 'Slides', summary: '', formats: 'PPTX' }} onClosed={() => undefined} />);
  const tabs = await screen.findAllByRole('tab');
  expect(tabs).toHaveLength(3);
  expect(tabs.map((tab) => tab.getAttribute('aria-selected'))).toEqual(['false', 'false', 'true']);
  await user.click(tabs[0] as HTMLElement);
  expect(posts('/api/v1/editor/activate/')).toEqual([{ document_id: 'doc-0000000000000001' }]);
  expect(posts('/api/v1/editor/save/')).toHaveLength(0);
  expect(posts('/api/v1/editor/close/')).toHaveLength(0);
  expect(posts('/api/v1/editor/documents/')).toHaveLength(0);
});

test('the arrow keys move between tabs', async () => {
  current = withTabs('doc-0000000000000001', 'writer');
  const user = userEvent.setup();
  render(<EditorStage type={WRITER} onClosed={() => undefined} />);
  const [first] = await screen.findAllByRole('tab');
  (first as HTMLElement).focus();
  await user.keyboard('{ArrowRight}');
  // While a switch is under way the tabs ignore keys (they stay focusable, so the keyboard is not lost).
  await waitFor(() => expect(first?.getAttribute('aria-disabled')).toBe('false'));
  expect(document.activeElement).toBe(first);
  await user.keyboard('{End}');
  await waitFor(() => expect(posts('/api/v1/editor/activate/')).toHaveLength(2));
  expect(posts('/api/v1/editor/activate/')).toEqual([
    { document_id: 'doc-0000000000000002' }, { document_id: 'doc-0000000000000003' },
  ]);
});

test('the toolbar follows the shown document, not the screen that was used to start', async () => {
  current = withTabs('doc-0000000000000002', 'sheets');
  render(<EditorStage type={WRITER} onClosed={() => undefined} />);
  await screen.findAllByRole('tab');
  expect(screen.queryByRole('button', { name: /Table 3/ })).toBeNull(); // Writer-only
  expect(screen.getByRole('button', { name: 'Sort A–Z' })).toBeTruthy(); // Sheets-only
});

test('closing one tab names that document, keeps the screen open and the others untouched', async () => {
  current = withTabs('doc-0000000000000001', 'writer');
  const onClosed = vi.fn();
  const user = userEvent.setup();
  render(<EditorStage type={WRITER} onClosed={onClosed} />);
  await user.click(await screen.findByRole('button', { name: 'Close deck.pptx' }));
  expect(posts('/api/v1/editor/close/')).toEqual([{ discard: false, document_id: 'doc-0000000000000003' }]);
  expect(onClosed).not.toHaveBeenCalled();
});

test('a tab with unsaved work asks first, shows that document, and Keep editing closes nothing', async () => {
  current = withTabs('doc-0000000000000003', 'slides');
  overrides['/api/v1/editor/close/'] = () => reply({ code: 'conflict', message: 'x', reason: 'unsaved_changes' }, 409);
  const user = userEvent.setup();
  render(<EditorStage type={{ id: 'slides', name: 'Slides', summary: '', formats: 'PPTX' }} onClosed={() => undefined} />);
  const closes = await screen.findAllByRole('button', { name: /^Close Untitled$/ });
  await user.click(closes[0] as HTMLElement);
  expect(await screen.findByRole('alertdialog')).toBeTruthy();
  expect(posts('/api/v1/editor/activate/')).toEqual([{ document_id: 'doc-0000000000000001' }]);
  await user.click(screen.getByRole('button', { name: 'Keep editing' }));
  expect(screen.queryByRole('alertdialog')).toBeNull();
  expect(posts('/api/v1/editor/close/').map((body) => body.discard)).toEqual([false]);
});

test('Save all saves each document that has changes, one after the other, and skips the clean one', async () => {
  current = withTabs('doc-0000000000000003', 'slides');
  overrides['/api/v1/editor/save/'] = () => reply({ result: 'saved' });
  const user = userEvent.setup();
  render(<EditorStage type={{ id: 'slides', name: 'Slides', summary: '', formats: 'PPTX' }} onClosed={() => undefined} />);
  await user.click(await screen.findByRole('button', { name: 'Save all' }));
  await waitFor(() => expect(screen.getByText('All documents saved.')).toBeTruthy());
  expect(posts('/api/v1/editor/activate/')).toEqual([
    { document_id: 'doc-0000000000000001' }, { document_id: 'doc-0000000000000002' },
  ]);
});

test('Save all stops at the first cancelled dialog and says so', async () => {
  current = withTabs('doc-0000000000000003', 'slides');
  overrides['/api/v1/editor/save/'] = () => reply({ result: 'cancelled' });
  const user = userEvent.setup();
  render(<EditorStage type={{ id: 'slides', name: 'Slides', summary: '', formats: 'PPTX' }} onClosed={() => undefined} />);
  await user.click(await screen.findByRole('button', { name: 'Save all' }));
  await waitFor(() => expect(screen.getByText(/were not saved/)).toBeTruthy());
  expect(posts('/api/v1/editor/activate/')).toHaveLength(1);
});

test('Close all never discards: it stops at the first document with unsaved work and asks', async () => {
  current = withTabs('doc-0000000000000001', 'writer');
  overrides['/api/v1/editor/close/'] = () => reply({ code: 'conflict', message: 'x', reason: 'unsaved_changes' }, 409);
  const onClosed = vi.fn();
  const user = userEvent.setup();
  render(<EditorStage type={WRITER} onClosed={onClosed} />);
  await user.click(await screen.findByRole('button', { name: 'Close all' }));
  expect(await screen.findByRole('alertdialog')).toBeTruthy();
  expect(onClosed).not.toHaveBeenCalled();
  expect(posts('/api/v1/editor/close/').every((body) => body.discard === false)).toBe(true);
});

test('a new document of any kind can be added without closing the open ones', async () => {
  current = withTabs('doc-0000000000000001', 'writer');
  overrides['/api/v1/editor/documents/'] = () => reply({ document_id: 'doc-0000000000000004' }, 202);
  const user = userEvent.setup();
  render(<EditorStage type={WRITER} onClosed={() => undefined} />);
  await user.click(await screen.findByRole('button', { name: '+ New' }));
  await user.click(screen.getByRole('menuitem', { name: 'Sheets' }));
  await waitFor(() => expect(posts('/api/v1/editor/documents/')).toHaveLength(1));
  expect(posts('/api/v1/editor/documents/')[0].type).toBe('sheets');
  expect(posts('/api/v1/editor/close/')).toHaveLength(0);
});

test('a screen for a kind that is already open shows that document instead of starting another', async () => {
  current = withTabs('doc-0000000000000003', 'slides');
  render(<EditorStage type={{ id: 'sheets', name: 'Sheets', summary: '', formats: 'XLSX' }} onClosed={() => undefined} />);
  await waitFor(() => expect(posts('/api/v1/editor/activate/')).toEqual([{ document_id: 'doc-0000000000000002' }]));
  expect(posts('/api/v1/editor/documents/')).toHaveLength(0);
});

test('New document from Home starts a fresh untitled document even when one of that kind is already open', async () => {
  takeNew('sheets');
  current = withTabs('doc-0000000000000003', 'slides');
  overrides['/api/v1/editor/documents/'] = () => reply({ document_id: 'doc-0000000000000009' }, 202);
  requestNew('sheets');
  render(<EditorStage type={{ id: 'sheets', name: 'Sheets', summary: '', formats: 'XLSX' }} onClosed={() => undefined} />);
  await waitFor(() => expect(posts('/api/v1/editor/documents/')).toHaveLength(1));
  expect(posts('/api/v1/editor/documents/')[0]).toMatchObject({ type: 'sheets' });
  expect(posts('/api/v1/editor/activate/')).toHaveLength(0);
  expect(posts('/api/v1/editor/save-as/')).toHaveLength(0);
  expect(posts('/api/v1/editor/close/')).toHaveLength(0);
});

test('a screen for a kind that is not open starts a new one and leaves the others open', async () => {
  current = { ...withTabs('doc-0000000000000003', 'slides'), documents: [THREE[2] as (typeof THREE)[number]] };
  overrides['/api/v1/editor/documents/'] = () => reply({ document_id: 'doc-0000000000000009' }, 202);
  render(<EditorStage type={WRITER} onClosed={() => undefined} />);
  await waitFor(() => expect(posts('/api/v1/editor/documents/')).toHaveLength(1));
  expect(posts('/api/v1/editor/close/')).toHaveLength(0);
});

test('a refused start (not enough memory) leaves the open document visible and says why', async () => {
  current = { ...withTabs('doc-0000000000000003', 'slides'), documents: [THREE[2] as (typeof THREE)[number]] };
  overrides['/api/v1/editor/documents/'] = () =>
    reply({ code: 'conflict', message: 'x', reason: 'not_enough_memory' }, 409);
  render(<EditorStage type={WRITER} onClosed={() => undefined} />);
  expect((await screen.findByText(/does not have enough free memory/)).textContent).toMatch(/Save and close one first/);
  await waitFor(() => expect(posts('/api/v1/editor/overlay/').some((body) => body.open === false)).toBe(true));
  expect(posts('/api/v1/editor/close/')).toHaveLength(0);
});

const stage = () => render(<EngineProvider connected><EditorStage type={WRITER} onClosed={() => undefined} /></EngineProvider>);

test('a file chosen on another screen opens in its own tab and no blank document is started', async () => {
  requestOpen({ recentId: 7 });
  stage();
  await waitFor(() => expect(posts('/api/v1/editor/open/')).toHaveLength(1));
  const [body] = posts('/api/v1/editor/open/');
  expect(body.recent_id).toBe(7);
  expect(Object.keys(body.region).sort()).toEqual(['height', 'viewport_width', 'width', 'x', 'y']);
  // the page never sends a path
  expect(JSON.stringify(body)).not.toMatch(/path|\\|:\//);
  expect(posts('/api/v1/editor/documents/')).toHaveLength(0);
});

test('Open and Ctrl+O ask for the system file dialog, only while the service allows opening', async () => {
  current = status('ready');
  overrides['/api/v1/editor/open/'] = () => reply({ opened: true, document_id: 'doc-0000000000000002' });
  const user = userEvent.setup();
  stage();
  await user.click(await screen.findByRole('button', { name: 'Open…' }));
  await waitFor(() => expect(posts('/api/v1/editor/open/')).toHaveLength(1));
  expect(posts('/api/v1/editor/open/')[0].recent_id).toBeUndefined();
  await user.keyboard('{Control>}o{/Control}');
  await waitFor(() => expect(posts('/api/v1/editor/open/')).toHaveLength(2));
});

test('while opening is off there is no Open button and Ctrl+O does nothing', async () => {
  engine = { state: 'available', version: '26.8.3.1', opening_enabled: false, network_protection: 'protected' };
  current = status('ready');
  const user = userEvent.setup();
  stage();
  await screen.findByRole('button', { name: 'Save' });
  expect(screen.queryByRole('button', { name: 'Open…' })).toBeNull();
  await user.keyboard('{Control>}o{/Control}');
  expect(posts('/api/v1/editor/open/')).toHaveLength(0);
});

test('a refused file says why, a cancelled dialog says nothing, and the open document stays', async () => {
  current = status('ready');
  overrides['/api/v1/editor/open/'] = () => reply({ code: 'unprocessable', message: 'x', reason: 'macros_refused' }, 422);
  const user = userEvent.setup();
  stage();
  await user.click(await screen.findByRole('button', { name: 'Open…' }));
  expect((await screen.findByRole('alert')).textContent).toMatch(/macros/);
  overrides['/api/v1/editor/open/'] = () => reply({ opened: false, document_id: '' });
  await user.click(screen.getByRole('button', { name: 'Open…' }));
  await waitFor(() => expect(posts('/api/v1/editor/open/')).toHaveLength(2));
  expect(screen.queryByRole('alert')).toBeNull();
  expect(posts('/api/v1/editor/close/')).toHaveLength(0);
});

test('a cancelled dialog with nothing else open leaves the editing screen', async () => {
  requestOpen({});
  overrides['/api/v1/editor/open/'] = () => reply({ opened: false, document_id: '' });
  const onClosed = vi.fn();
  render(<EngineProvider connected><EditorStage type={WRITER} onClosed={onClosed} /></EngineProvider>);
  await waitFor(() => expect(onClosed).toHaveBeenCalled());
  expect(posts('/api/v1/editor/documents/')).toHaveLength(0);
});

test('a recovery copy is restored through its own endpoint, with only its id and the measured area', async () => {
  requestOpen({ recoverId: 'o12-0a1b2c3d.doc-0123456789abcdef' });
  overrides['/api/v1/editor/recovery/restore/'] = () => reply({ opened: true, document_id: 'doc-0000000000000009' }, 202);
  stage();
  await waitFor(() => expect(posts('/api/v1/editor/recovery/restore/')).toHaveLength(1));
  const [body] = posts('/api/v1/editor/recovery/restore/');
  expect(Object.keys(body).sort()).toEqual(['id', 'region']);
  expect(body.id).toBe('o12-0a1b2c3d.doc-0123456789abcdef');
  expect(posts('/api/v1/editor/documents/')).toHaveLength(0);
  expect(posts('/api/v1/editor/open/')).toHaveLength(0);
});

test('a refused restore stays on screen with its reason and a way back, instead of vanishing', async () => {
  requestOpen({ recoverId: 'o12-0a1b2c3d.doc-0123456789abcdef' });
  overrides['/api/v1/editor/recovery/restore/'] = () => reply({ code: 'forbidden', message: 'x', reason: 'opening_disabled' }, 403);
  const onClosed = vi.fn();
  const user = userEvent.setup();
  render(<EngineProvider connected><EditorStage type={WRITER} onClosed={onClosed} /></EngineProvider>);
  const alert = await screen.findByRole('alert');
  expect(alert.textContent).toMatch(/turned off/);
  expect(onClosed).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Back' }));
  expect(onClosed).toHaveBeenCalled();
});

test('a tab with unsaved work says whether a recovery copy is kept', async () => {
  current = {
    ...status('ready', { modified: true }),
    documents: [{ id: 'doc-0000000000000001', kind: 'writer', title: 'Untitled', state: 'ready', modified: true, autosaved_at: '2026-12-22T10:00:00Z' }],
  } as unknown as typeof current;
  render(<EditorStage type={WRITER} onClosed={() => undefined} />);
  const dots = await screen.findAllByRole('img', { name: /recovery copy is kept/ });
  expect(dots.length).toBeGreaterThan(0);
});
