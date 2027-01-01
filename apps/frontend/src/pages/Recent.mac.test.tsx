import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

vi.mock('../lib/macDrafts', async (original) => ({ ...await original<typeof import('../lib/macDrafts')>(), mac: true }));

import type { RecentDocument } from '../lib/api';
import Recent from './Recent';

const sent: { path: string; body: Record<string, unknown> }[] = [];
let listed: RecentDocument[] = [
  { id: 1, name: 'made.docx', opened_at: '2026-12-03T10:00:00Z', created_at: '2026-12-03T10:00:00Z', folder: 'Work' },
  { id: 2, name: 'used.xlsx', opened_at: '2026-12-02T10:00:00Z', last_opened_at: '2026-12-02T10:00:00Z', folder: 'Accounts', favorite: false },
  { id: 3, name: 'scan.pdf', opened_at: '2026-12-01T10:00:00Z', folder: 'Work' },
];

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test('created, opened and favourite files, their folder, a copy, and opening again', async () => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : {};
    sent.push({ path, body });
    const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
    if (path.endsWith('/recent/')) return reply(listed);
    if (path.endsWith('/favorite/')) {
      listed = listed.map((item) => item.id === body.recent_id ? { ...item, favorite: true } : item);
      return reply(body);
    }
    if (path.endsWith('/duplicate/')) return body.recent_id === 1 ? reply({ saved: true, name: 'made copy.docx' }) : reply({}, 409);
    if (path.endsWith('/macos/live/')) return reply({ result: 'unknown' });
    return reply({}, 404);
  }));
  const user = userEvent.setup();
  render(<Recent connected />);
  expect(await screen.findByText(/^In folder Work, created here/)).toBeTruthy();
  const show = screen.getByLabelText('Show');
  await user.selectOptions(show, 'created');
  expect(screen.queryByText('used.xlsx')).toBeNull();
  await user.selectOptions(show, 'opened');
  expect(screen.queryByText('made.docx')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Add used.xlsx to favourites' }));
  await user.selectOptions(show, 'favorite');
  expect(await screen.findByRole('button', { name: 'Remove used.xlsx from favourites' })).toBeTruthy();
  expect(screen.queryByText('scan.pdf')).toBeNull();
  await user.selectOptions(show, '');
  await user.click(screen.getByRole('button', { name: 'Duplicate made.docx' }));
  expect(await screen.findByText('Saved a copy as made copy.docx.')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Duplicate used.xlsx' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Nothing was replaced');
  expect(screen.queryByRole('button', { name: 'Open scan.pdf' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Open made.docx' }));
  await waitFor(() => expect(sent.find((item) => item.path.endsWith('/macos/live/'))?.body)
    .toMatchObject({ kind: 'writer', operation: 'resume', recent: 1 }));
  expect(window.location.hash).toBe('#/writer');
  await user.click(screen.getByRole('button', { name: 'Open made.docx' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Close the document that is open');
});
