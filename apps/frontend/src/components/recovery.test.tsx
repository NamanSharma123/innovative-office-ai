import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { RecoveryPanel } from './recovery';

const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetchMock = vi.fn<typeof fetch>();
const ITEM = { set_id: `editor-${'a'.repeat(32)}`, name: 'letter.docx_0.odt', suffix: '.odt', size: 2048, preserved_at: '2026-12-07T10:00:00Z' };

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('with nothing recovered it explains, and offers no buttons', async () => {
  fetchMock.mockImplementation(async () => reply([]));
  render(<RecoveryPanel connected />);
  expect(await screen.findByText('Nothing to recover')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
});

test('saving a copy reports the new name; removing asks first', async () => {
  const sent: [string, unknown][] = [];
  fetchMock.mockImplementation(async (input, init) => {
    if (init?.method !== 'POST') return reply([ITEM]);
    sent.push([String(input), JSON.parse(String(init.body))]);
    return reply({ done: true, result: 'saved', name: 'saved.odt' });
  });
  const user = userEvent.setup();
  render(<RecoveryPanel connected />);
  await user.click(await screen.findByRole('button', { name: /Save a copy of recovered/ }));
  expect(await screen.findByText(/Saved saved.odt/)).toBeTruthy();
  await user.click(screen.getByRole('button', { name: /Remove recovered/ }));
  expect(sent).toHaveLength(1);
  await user.click(screen.getByRole('button', { name: 'Remove' }));
  expect(sent[1]).toEqual(['/api/v1/documents/recovery/discard/', { set_id: ITEM.set_id, confirm: true }]);
});

const SNAP = { id: 'o12-0a1b2c3d.doc-0123456789abcdef', kind: 'sheets', title: 'Accounts', saved_at: '2026-12-22T10:00:00Z', size: 4096, origin: 'new', source_name: '' };

test('recovery copies are listed with metadata only; Recover hands the opaque id to the editor screen', async () => {
  fetchMock.mockImplementation(async () => reply([SNAP]));
  const { AutosavePanel } = await import('./recovery');
  const { takeOpen } = await import('../lib/pendingOpen');
  takeOpen();
  const user = userEvent.setup();
  render(<AutosavePanel connected />);
  expect(await screen.findByText('Accounts')).toBeTruthy();
  expect(screen.getByText(/Sheets · kept/)).toBeTruthy();
  const link = screen.getByRole('link', { name: 'Recover Accounts (Sheets)' });
  expect(link.getAttribute('href')).toBe('#/sheets');
  await user.click(link);
  expect(takeOpen()).toEqual({ recoverId: SNAP.id });
  // nothing was posted: bringing it back is the editor screen's job, and no path is ever involved
  expect(fetchMock.mock.calls.every(([, init]) => init?.method !== 'POST')).toBe(true);
});

test('removing a recovery copy asks first and sends only its id and the confirmation', async () => {
  const sent: [string, unknown][] = [];
  fetchMock.mockImplementation(async (input, init) => {
    if (init?.method !== 'POST') return reply([SNAP]);
    sent.push([String(input), JSON.parse(String(init.body))]);
    return reply({});
  });
  const { AutosavePanel } = await import('./recovery');
  const user = userEvent.setup();
  render(<AutosavePanel connected />);
  await user.click(await screen.findByRole('button', { name: /Remove recovery copy of Accounts \(Sheets\)/ }));
  expect(sent).toHaveLength(0);
  await user.click(screen.getByRole('button', { name: 'Keep' }));
  expect(sent).toHaveLength(0);
  await user.click(screen.getByRole('button', { name: /Remove recovery copy of Accounts \(Sheets\)/ }));
  await user.click(screen.getByRole('button', { name: 'Remove' }));
  expect(sent).toEqual([['/api/v1/editor/recovery/discard/', { id: SNAP.id, confirm: true }]]);
});

test('with no recovery copies it says so and offers no buttons; a failed read is reported', async () => {
  const { AutosavePanel } = await import('./recovery');
  fetchMock.mockImplementation(async () => reply([]));
  const view = render(<AutosavePanel connected />);
  expect(await screen.findByText('Nothing was left unsaved')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
  view.unmount();
  fetchMock.mockImplementation(async () => reply({ code: 'x', message: 'x' }, 500));
  render(<AutosavePanel connected />);
  expect((await screen.findByRole('alert')).textContent).toMatch(/could not be read/);
});

test('Home tells about unsaved work from the last session, and says nothing when there is none', async () => {
  const { AutosaveNotice } = await import('./recovery');
  fetchMock.mockImplementation(async () => reply([SNAP, { ...SNAP, id: 'o12-0a1b2c3d.doc-0123456789abcde0' }]));
  const view = render(<AutosaveNotice connected />);
  expect((await screen.findByRole('status')).textContent).toMatch(/2 documents had unsaved work/);
  view.unmount();
  fetchMock.mockImplementation(async () => reply([]));
  const empty = render(<AutosaveNotice connected />);
  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(empty.container.textContent).toBe('');
});
