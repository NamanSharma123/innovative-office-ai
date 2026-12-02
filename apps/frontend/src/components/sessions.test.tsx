import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { RecoveryNotice, SessionsPanel } from './sessions';

const ID = `session-${'a'.repeat(32)}`;
const session = (state: string, extra: object = {}) => ({
  id: ID, name: 'पत्र.docx', suffix: '.docx', state, copy_modified: state !== 'clean', original: 'unchanged',
  editor_open: false, macros_bearing: false, macro_parts: 0, macro_events: 0, macros_signed: false,
  opened_at: '2026-12-02T10:00:00Z', saved_back_at: null, ...extra,
});
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetchMock = vi.fn<typeof fetch>();
const posts = () => fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST');

function serve(list: unknown[], overrides: Record<string, () => Response> = {}) {
  fetchMock.mockImplementation(async (input) => {
    const path = String(input);
    if (overrides[path]) return overrides[path]();
    if (path === '/api/v1/documents/sessions/') return reply(list);
    return reply({ code: 'not_found', message: 'x' }, 404);
  });
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('an empty list explains where documents in progress come from', async () => {
  serve([]);
  render(<SessionsPanel connected />);
  expect(await screen.findByText('No documents in progress')).toBeTruthy();
});

test('a document with unsaved changes can be saved back, saved as, reopened or discarded', async () => {
  serve([session('edited')]);
  render(<SessionsPanel connected />);
  expect(await screen.findByText(/not saved to the original file/)).toBeTruthy();
  const names = [
    /Save changes to the original/, /Save a copy of .* under a new name/, /Open .* again/, /Discard the working copy/,
  ];
  for (const name of names) expect(screen.getByRole('button', { name })).toBeTruthy();
  expect(screen.queryByRole('button', { name: /Replace their version/ })).toBeNull();
});

test('saving back sends the explicit action and reports success', async () => {
  serve([session('edited')], {
    [`/api/v1/documents/sessions/${ID}/save-back/`]: () => reply({ done: true, result: 'saved' }),
  });
  const user = userEvent.setup();
  render(<SessionsPanel connected />);
  await user.click(await screen.findByRole('button', { name: /Save changes to the original/ }));
  expect(await screen.findByText(/Saved to the original file/)).toBeTruthy();
  expect(posts()[0]?.[1]?.body).toBe('{}');
});

test('a conflict explains itself, never writes on its own, and offers Save as or an explicit replace', async () => {
  serve([session('conflict', { original: 'modified' })], {
    [`/api/v1/documents/sessions/${ID}/save-back/`]: () => reply({ done: true, result: 'saved' }),
  });
  const user = userEvent.setup();
  render(<SessionsPanel connected />);
  expect(await screen.findByText(/Someone else changed the original file, and this copy has changes too/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /Save changes to the original/ })).toBeNull();
  expect(posts()).toHaveLength(0);
  await user.click(screen.getByRole('button', { name: 'Replace their version…' }));
  expect(screen.getByRole('alertdialog').textContent).toContain('kept as a backup');
  expect(posts()).toHaveLength(0);
  await user.click(screen.getByRole('button', { name: 'Replace their version' }));
  await waitFor(() => expect(posts()).toHaveLength(1));
  expect(posts()[0]?.[1]?.body).toBe('{"replace_modified_original":true}');
});

test('discarding needs a confirmation and warns that unsaved changes are lost', async () => {
  serve([session('edited')], {
    [`/api/v1/documents/sessions/${ID}/discard/`]: () => reply({ done: true, result: 'discarded' }),
  });
  const user = userEvent.setup();
  render(<SessionsPanel connected />);
  await user.click(await screen.findByRole('button', { name: /Discard the working copy/ }));
  expect(screen.getByRole('alertdialog').textContent).toContain('will be lost');
  expect(posts()).toHaveLength(0);
  await user.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(posts()).toHaveLength(0);
  await user.click(screen.getByRole('button', { name: /Discard the working copy/ }));
  await user.click(screen.getByRole('button', { name: 'Discard working copy' }));
  await waitFor(() => expect(posts()).toHaveLength(1));
  expect(posts()[0]?.[1]?.body).toBe('{"confirm":true}');
});

test('refusals are explained in plain words, including macros that would change', async () => {
  serve([session('edited')], {
    [`/api/v1/documents/sessions/${ID}/save-back/`]: () =>
      reply({ code: 'conflict', message: 'x', request_id: 'r', reason: 'macros_would_change' }, 409),
  });
  const user = userEvent.setup();
  render(<SessionsPanel connected />);
  await user.click(await screen.findByRole('button', { name: /Save changes to the original/ }));
  expect((await screen.findByRole('alert')).textContent).toContain('never changed silently');
});

test('a document with macros says they are kept and not run; an open editor blocks discard', async () => {
  serve([session('clean', { macros_bearing: true, macro_parts: 3, editor_open: true })]);
  render(<SessionsPanel connected />);
  expect(await screen.findByText(/Contains macros \(3 parts\)\. They are kept as they are and are not run/)).toBeTruthy();
  expect(screen.getByRole('button', { name: /Discard the working copy/ }).hasAttribute('disabled')).toBe(true);
});

test('Home tells you when documents from earlier still hold unsaved changes, and stays silent otherwise', async () => {
  serve([session('edited')]);
  render(<RecoveryNotice connected />);
  expect((await screen.findByRole('status')).textContent).toContain('has changes that are not saved to the original file');
  cleanup();
  serve([session('clean')]);
  render(<RecoveryNotice connected />);
  await waitFor(() => expect(fetchMock).toHaveBeenCalled());
  expect(screen.queryByRole('status')).toBeNull();
});
