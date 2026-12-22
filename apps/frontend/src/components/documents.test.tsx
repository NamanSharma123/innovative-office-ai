import { hasPendingOpen, kindOfFile, takeOpen } from '../lib/pendingOpen';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import Home from '../pages/Home';
import { EngineProvider } from './documents';

const JOB_ID = 'b'.repeat(32);
const job = (state: string, extra: object = {}) => ({
  id: JOB_ID, kind: 'document_create', state, cancel_requested: false, progress: 0, error_code: '', notice: '',
  created_at: '2026-11-27T10:00:00Z', started_at: null, finished_at: null, ...extra,
});
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetchMock = vi.fn<typeof fetch>();

const OPEN_ENGINE = { state: 'available', version: '26.8.3.1', opening_enabled: true, network_protection: 'protected' };

function service(overrides: Record<string, () => Response> = {}, engine: object = OPEN_ENGINE) {
  fetchMock.mockImplementation(async (input) => {
    const path = String(input);
    const override = overrides[path];
    if (override) return override();
    if (path === '/api/v1/engine/') return reply(engine);
    if (path === '/api/v1/documents/recent/') return reply([{ id: 7, name: 'पत्र.docx', opened_at: '2026-11-27T10:00:00Z' }]);
    return reply({ code: 'not_found', message: 'missing' }, 404);
  });
}

const show = () => render(<EngineProvider connected><Home connected /></EngineProvider>);
const posts = () => fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST');

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test.each([
  [{ state: 'missing', version: null, opening_enabled: false, network_protection: 'unknown' }, 'The editor component is not installed'],
  [{ state: 'untrusted', version: '26.8.3.1', opening_enabled: false, network_protection: 'unknown' }, 'other accounts can change'],
  [{ state: 'unsupported', version: '7.6.4.1', opening_enabled: true, network_protection: 'unknown' }, 'LibreOffice 7.6.4.1 is not a supported version'],
])('without a supported engine (%o) no document action is offered', async (engine, text) => {
  service({}, engine);
  show();
  expect(await screen.findByText(new RegExp(text))).toBeTruthy();
  expect(screen.queryByRole('button', { name: /New .* document|Open a file|^Open / })).toBeNull();
  expect(await screen.findByText('पत्र.docx')).toBeTruthy();
});

test('creating sends only the type and reports success after the job succeeds', async () => {
  let polls = 0;
  service({
    '/api/v1/documents/create/': () => reply({ selected: true, job_id: JOB_ID }, 202),
    [`/api/v1/jobs/${JOB_ID}/`]: () => reply(job(++polls < 2 ? 'running' : 'succeeded')),
  });
  const user = userEvent.setup();
  show();
  await user.click(await screen.findByRole('button', { name: 'New Sheets document' }));
  expect(await screen.findByText(/Document saved/, {}, { timeout: 4000 })).toBeTruthy();
  expect(posts()[0]?.[1]?.body).toBe('{"type":"sheets"}');
});

test.each([
  [job('failed', { error_code: 'target_exists' }), 'Nothing was replaced'],
  [job('failed', { error_code: 'engine_error' }), 'not created (engine_error)'],
  [job('succeeded', { notice: 'editor_not_started' }), 'could not be started'],
  [job('cancelled'), 'was cancelled'],
])('a job that ends %o is reported truthfully', async (final, text) => {
  service({
    '/api/v1/documents/create/': () => reply({ selected: true, job_id: JOB_ID }, 202),
    [`/api/v1/jobs/${JOB_ID}/`]: () => reply(final),
  });
  const user = userEvent.setup();
  show();
  await user.click(await screen.findByRole('button', { name: 'New Writer document' }));
  expect(await screen.findByText(new RegExp(text.replace(/[()]/g, '\\$&')), {}, { timeout: 4000 })).toBeTruthy();
  expect(screen.queryByText(/LibreOffice is opening it/)).toBeNull();
});

test('opening a file hands the request to the editing screen, never starts a separate editor window', async () => {
  service({ '/api/v1/documents/create/': () => reply({ code: 'conflict', message: 'x' }, 409) });
  const user = userEvent.setup();
  show();
  await user.click(await screen.findByRole('button', { name: 'Open a file' }));
  expect(hasPendingOpen()).toBe(true);
  expect(takeOpen()).toEqual({});
  expect(window.location.hash).toBe('#/writer');
  await user.click(screen.getByRole('button', { name: 'New Writer document' }));
  expect((await screen.findByRole('alert')).textContent).toContain('never replaced');
  await user.click(screen.getByRole('button', { name: 'Open पत्र.docx' }));
  expect(takeOpen()).toEqual({ recentId: 7 });
  // The old route that opened a standalone LibreOffice window is not used any more.
  expect(posts().some(([url]) => String(url).includes('/api/v1/documents/open/'))).toBe(false);
});

test.each([['a.xlsx', 'sheets'], ['b.PPTX', 'slides'], ['c.docx', 'writer'], ['d.odp', 'slides'], ['e', 'writer']])(
  'a recent file %s is shown on the %s screen', (name, kind) => {
    expect(kindOfFile(name)).toBe(kind);
  },
);

test('while opening is off there is no way to open a file, and the screen says why', async () => {
  service({}, { ...OPEN_ENGINE, opening_enabled: false });
  show();
  expect(await screen.findByText(/Opening existing files is turned off/)).toBeTruthy();
  expect(await screen.findByText('पत्र.docx')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /^Open/ })).toBeNull();
  expect(screen.getByRole('button', { name: 'New Writer document' })).toBeTruthy();
});

test.each(['missing', 'ineffective', 'unknown', 'unsupported'])(
  'without verified network protection (%s) no document can be created or opened, and the screen says why',
  async (protection) => {
    service({}, { ...OPEN_ENGINE, network_protection: protection });
    show();
    expect(await screen.findByText(/network protection for it is verified/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /New .* document/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Open a file|^Open / })).toBeNull();
    expect(posts()).toHaveLength(0);
  },
);

test('a slow engine check is waited for, not reported as failed', async () => {
  vi.useFakeTimers();
  try {
    fetchMock.mockImplementation((input, init) => {
      if (String(input) !== '/api/v1/engine/') return Promise.resolve(reply([]));
      return new Promise((resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(new Error('aborted')));
        setTimeout(() => resolve(reply(OPEN_ENGINE)), 8000);
      });
    });
    show();
    await vi.advanceTimersByTimeAsync(8500);
    expect(screen.getByText(/LibreOffice 26\.8\.3\.1 found/)).toBeTruthy();
  } finally {
    vi.useRealTimers();
  }
});
