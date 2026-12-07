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
