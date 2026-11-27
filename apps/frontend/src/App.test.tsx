import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { App } from './App';
import { ErrorBoundary } from './components/ErrorBoundary';
import { setTheme } from './lib/theme';
import { clearTimings, recorded } from './lib/timing';
import { megabytes } from './pages/Settings';

const TOKEN = 'T'.repeat(43);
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
const noSession = () => Promise.resolve(null);
const withSession = () => Promise.resolve(TOKEN);

function reply(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Server-Timing': 'app;dur=1.5, db;dur=0.00' } });
}

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  window.location.hash = '';
  clearTimings();
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (input) => reply(String(input).includes('resources') ? RESOURCES : HEALTH));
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
  render(<App tokenSource={withSession} />);
  await user.tab();
  expect(document.activeElement?.textContent).toBe('Skip to content');
  await user.keyboard('{Enter}');
  expect(document.activeElement).toBe(screen.getByRole('main'));
});

test('without a desktop session nothing is requested and the screen says why', async () => {
  render(<App tokenSource={noSession} />);
  expect((await screen.findByRole('alert')).textContent).toContain('no secure session');
  expect(screen.getByRole('status').textContent).toBe('Not connected');
  expect(fetchMock).not.toHaveBeenCalled();
});

test('a healthy service is reported from the real health reply', async () => {
  render(<App tokenSource={withSession} />);
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Local service ready'));
  const [path, init] = fetchMock.mock.calls[0] ?? [];
  expect(path).toBe('/api/v1/health/');
  expect(new Headers(init?.headers).get('Authorization')).toBe(`Bearer ${TOKEN}`);
  expect(document.body.innerHTML).not.toContain(TOKEN);
});

test('a refused session and an unreachable service show distinct errors with retry', async () => {
  fetchMock.mockResolvedValueOnce(reply({ code: 'unauthorized', message: 'no', request_id: 'x' }, 401));
  const user = userEvent.setup();
  render(<App tokenSource={withSession} />);
  expect((await screen.findByRole('alert')).textContent).toContain('did not accept this session');
  fetchMock.mockRejectedValueOnce(new TypeError('refused'));
  await user.click(screen.getByRole('button', { name: 'Try again' }));
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('not responding (unreachable)'));
  await user.click(screen.getByRole('button', { name: 'Try again' }));
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
});

test('home lists every required tool without offering actions that do not exist', async () => {
  render(<App tokenSource={withSession} />);
  const main = screen.getByRole('main');
  const names = ['Writer', 'Sheets', 'Slides', 'PDF', 'Photo to Word or Excel', 'Translator', 'Voice Reader and Typing',
    'Generator', 'Image Extractor', 'Assistant', 'Draw', 'Locker', 'Batch'];
  for (const name of names) expect(within(main).getByRole('heading', { level: 3, name })).toBeTruthy();
  expect(within(main).getAllByText('Not available in this build')).toHaveLength(names.length);
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Local service ready'));
  expect(within(main).queryAllByRole('button')).toHaveLength(0);
  expect(within(main).queryAllByRole('link')).toHaveLength(0);
});

test('every section is reachable, marks itself current, and receives focus', async () => {
  render(<App tokenSource={withSession} />);
  const nav = screen.getByRole('navigation', { name: 'Main' });
  expect(within(nav).getAllByRole('link').map((link) => link.textContent)).toEqual(
    ['Home', 'Recent', 'Templates', 'Tools', 'AI', 'Jobs', 'Settings'],
  );
  for (const name of ['Recent', 'Templates', 'Tools', 'AI', 'Jobs', 'Settings', 'Home']) {
    await act(async () => {
      window.location.hash = `#/${name.toLowerCase()}`;
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    });
    const heading = await screen.findByRole('heading', { level: 1, name });
    expect(within(nav).getByRole('link', { name }).getAttribute('aria-current')).toBe('page');
    await waitFor(() => expect(document.activeElement).toBe(heading));
    expect(document.title).toBe(`${name} - Innovative Office AI`);
  }
  await waitFor(() => expect(recorded().some((sample) => sample.action === 'navigate')).toBe(true));
});

test('settings shows real diagnostics, unknown values as unavailable, and applies a theme', async () => {
  window.location.hash = '#/settings';
  const user = userEvent.setup();
  render(<App tokenSource={withSession} />);
  expect(await screen.findByText('50.0 MB')).toBeTruthy();
  const helper = screen.getByText('Helper process memory').parentElement;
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
  render(<App tokenSource={withSession} />);
  expect((await screen.findByRole('alert')).textContent).toContain('Diagnostics could not be read. It failed.');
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
  expect(megabytes(null)).toBe('Unavailable');
  expect(megabytes(0)).toBe('0.0 MB');
});
