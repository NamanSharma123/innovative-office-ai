import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { App, fetchScreens } from './App';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ROUTES } from './lib/router';
import { TEMPLATES } from './lib/templates';
import { setTheme } from './lib/theme';
import { clearTimings, recorded } from './lib/timing';
import { formatSize } from './lib/format';

const HEALTH = { status: 'ok', version: '0.1.0', api_version: 'v1' };
const RESOURCES = {
  backend_rss_bytes: 52_428_800,
  children_rss_bytes: null,
  child_processes: null,
  cpu_utilization_ratio: null,
  disk_free_bytes: 1_048_576,
  dropped_log_records: 0,
  latency: [],
};
function reply(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Server-Timing': 'app;dur=1.5, db;dur=0.00' } });
}

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  window.location.hash = '';
  clearTimings();
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (input) => {
    const path = String(input);
    if (path.includes('resources')) return reply(RESOURCES);
    if (path.includes('jobs') || path.includes('recent')) return reply([]);
    if (path.includes('engine')) return reply({ state: 'missing', version: null, opening_enabled: false, network_protection: 'unknown' });
    return reply(HEALTH);
  });
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  setTheme('system');
  vi.unstubAllGlobals();
});

// Runs first: jsdom keeps its sequential-focus position between renders. The browser check covers Tab order too.
test('the keyboard reaches the skip control first and it moves focus to the content', async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.tab();
  expect(document.activeElement?.textContent).toBe('Skip to content');
  await user.keyboard('{Enter}');
  expect(document.activeElement).toBe(screen.getByRole('main'));
});

test('a healthy service is reported from the real health reply', async () => {
  render(<App />);
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Local service ready'));
  const [path, init] = fetchMock.mock.calls[0] ?? [];
  expect(path).toBe('/api/v1/health/');
  // The credential is added by the desktop shell, never by page code.
  expect(new Headers(init?.headers).has('Authorization')).toBe(false);
});

test('a refused session and an unreachable service show distinct errors with retry', async () => {
  fetchMock.mockResolvedValueOnce(reply({ code: 'unauthorized', message: 'no', request_id: 'x' }, 401));
  const user = userEvent.setup();
  render(<App />);
  expect((await screen.findByRole('alert')).textContent).toContain('no secure session');
  expect(screen.getByRole('status').textContent).toBe('Not connected');
  fetchMock.mockRejectedValueOnce(new TypeError('refused'));
  await user.click(screen.getByRole('button', { name: 'Try again' }));
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('not responding (unreachable)'));
  await user.click(screen.getByRole('button', { name: 'Try again' }));
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
});

test('home lists every required tool without offering actions that do not exist', async () => {
  render(<App />);
  const main = screen.getByRole('main');
  const names = ['Writer', 'Sheets', 'Slides', 'Voice Reader and Typing',
    'Image Extractor', 'Draw', 'Batch'];
  for (const name of names) expect(within(main).getByRole('heading', { level: 3, name })).toBeTruthy();
  // One visible note per group of planned tools; every unavailable item still says so to screen readers.
  expect(within(main).getAllByText(/None of them can be used in this build yet/)).toHaveLength(2);
  // The three document tiles state their real reason instead of the general one.
  expect(within(main).getAllByText('Not available in this build')).toHaveLength(names.length - 3);
  await waitFor(() => expect(within(main).getAllByText('Needs the editor component, which is not installed.')).toHaveLength(3));
  expect(await within(main).findByText(/The editor component is not installed/)).toBeTruthy();
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Local service ready'));
  // Nothing offers an action that does not exist: with no editor, the screen has no button at all.
  expect(within(main).queryAllByRole('button')).toEqual([]);
  // The assistant is built, so drafting and asking are links to it and are no longer listed as planned.
  for (const name of [/Draft a letter or notice/, /Ask about a document/]) {
    expect(within(main).getByRole('link', { name })).toBeTruthy();
  }
  // Links lead to screens that exist and say themselves whether they can take files.
  expect(within(main).queryAllByRole('link').map((link) => link.getAttribute('href'))).toEqual(
    [...TEMPLATES.map(() => '#/templates'), '#/ai', '#/ai', '#/pdf', '#/ocr', '#/translator', '#/locker']);
});

test('every section is reachable, marks itself current, and receives focus', async () => {
  render(<App />);
  const nav = screen.getByRole('navigation', { name: 'Main' });
  expect(within(nav).getAllByRole('link').map((link) => link.textContent)).toEqual(
    ROUTES.map((route) => route.label),
  );
  for (const { id, label: name } of [...ROUTES.slice(1), ROUTES[0]]) {
    await act(async () => {
      window.location.hash = `#/${id}`;
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    });
    const heading = await screen.findByRole('heading', { level: 1, name });
    expect(within(nav).getByRole('link', { name }).getAttribute('aria-current')).toBe('page');
    await waitFor(() => expect(document.activeElement).toBe(heading));
    expect(document.title).toBe(`${name} - Innovative Office AI`);
  }
  await waitFor(() => expect(recorded().some((sample) => sample.action === 'navigate')).toBe(true));
  // Fifteen screens are opened one after another: more than the default 5 s on a busy computer. Nothing is relaxed.
}, 30_000);

test('the command palette opens with Ctrl+K, finds a screen by words and closes with Escape', async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.keyboard('{Control>}k{/Control}');
  const search = screen.getByRole('combobox', { name: 'Search commands' });
  expect(document.activeElement).toBe(search);
  await user.type(search, 'merge pdf');
  expect(screen.getAllByRole('option').map((item) => item.textContent)).toEqual(
    ['Merge, split or compress a PDFPDF Studio']);
  await user.keyboard('{Enter}');
  expect(window.location.hash).toBe('#/pdf');
  expect(screen.queryByRole('dialog')).toBeNull();
  await user.keyboard('{Control>}k{/Control}');
  await user.type(screen.getByRole('combobox', { name: 'Search commands' }), 'no such thing');
  expect(screen.getByRole('option').textContent).toBe('Nothing matches.');
  await user.keyboard('{Escape}');
  expect(screen.queryByRole('dialog')).toBeNull();
});

test('settings shows real diagnostics, unknown values as unavailable, and applies a theme', async () => {
  window.location.hash = '#/settings';
  const user = userEvent.setup();
  render(<App />);
  expect(await screen.findByText('50 MB')).toBeTruthy();
  const helper = screen.getByText('Memory used by its helper programs').parentElement;
  expect(helper?.textContent).toContain('Unavailable');
  expect(screen.getByText('0.1.0')).toBeTruthy();
  await user.click(screen.getByRole('radio', { name: 'Dark' }));
  expect(document.documentElement.dataset.theme).toBe('dark');
  await user.click(screen.getByRole('radio', { name: 'Light' }));
  expect(document.documentElement.dataset.theme).toBe('light');
  await user.click(screen.getByRole('radio', { name: 'Match Windows or system' }));
  expect(document.documentElement.dataset.theme).toBeUndefined();
  await user.click(screen.getByRole('button', { name: 'Refresh diagnostics' }));
  expect(await screen.findByRole('table')).toBeTruthy();
});

test('a diagnostics failure is shown, not hidden', async () => {
  fetchMock.mockImplementation(async (input) =>
    String(input).includes('resources') ? reply({ code: 'server_error', message: 'It failed.' }, 500) : reply(HEALTH),
  );
  window.location.hash = '#/settings';
  render(<App />);
  // Other panels on this screen also report their own failures; the diagnostics one must be among them.
  const alerts = await screen.findAllByRole('alert');
  expect(alerts.some((item) => item.textContent?.includes('Diagnostics could not be read. It failed.'))).toBe(true);
});

test('a screen that fails to render shows a recoverable error', () => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
  const Broken = (): never => {
    throw new Error('boom');
  };
  render(<ErrorBoundary><Broken /></ErrorBoundary>);
  expect(screen.getByRole('alert').textContent).toContain('could not be shown');
  expect(screen.getByRole('alert').textContent).not.toContain('boom');
  vi.restoreAllMocks();
});

test('unknown sizes are never shown as zero', () => {
  expect(formatSize(null)).toBe('Unavailable');
  expect([0, 52_428_800, 1023 * 1024 ** 2, 1024 ** 3, 159 * 1024 ** 3].map(formatSize)).toEqual(
    ['0.0 MB', '50 MB', '1023 MB', '1.0 GB', '159.0 GB'],
  );
});

test('desktop shortcut switches from pinned navigation to a drawer', async () => {
  const user = userEvent.setup();
  render(<App />);
  expect(screen.getByRole('button', { name: 'Hide dashboard' })).toBeTruthy();
  await user.keyboard('{Control>}{Shift>}b{/Shift}{/Control}');
  expect(screen.getByRole('button', { name: 'Open dashboard' }).getAttribute('aria-expanded')).toBe('false');
});

test('the other screens are fetched in turn, and one that fails does not stop the rest', async () => {
  const order: string[] = [];
  await fetchScreens([
    async () => { order.push('a'); },
    async () => { order.push('b'); throw new Error('missing'); },
    async () => { order.push('c'); },
  ]);
  expect(order).toEqual(['a', 'b', 'c']);
});
