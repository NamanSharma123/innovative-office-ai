import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { RecentList } from '../components/documents';
import type { RecentDocument } from '../lib/api';
import Recent from './Recent';

let listed: RecentDocument[];
const fetchMock = vi.fn<typeof fetch>();
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const names = () => screen.getAllByRole('listitem').map((item) => within(item).getByText(/\.(docx|xlsx)$/).textContent);
const sent = (path: string) => fetchMock.mock.calls.filter(([url]) => String(url).endsWith(path))
  .map(([, init]) => JSON.parse(String(init?.body)) as unknown);

beforeEach(() => {
  listed = [
    { id: 1, name: 'budget.xlsx', opened_at: '2026-12-03T10:00:00Z', size: 20480, modified_at: '2026-12-02T10:00:00Z' },
    { id: 2, name: 'पत्र.docx', opened_at: '2026-12-02T10:00:00Z', missing: true },
    { id: 3, name: 'annual.docx', opened_at: '2026-12-01T10:00:00Z' },
  ];
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (input, init) => {
    const path = String(input);
    if (path.endsWith('/forget/')) {
      const body = JSON.parse(String(init?.body)) as { recent_id?: number };
      const before = listed.length;
      listed = body.recent_id === undefined ? [] : listed.filter((item) => item.id !== body.recent_id);
      return reply({ removed: before - listed.length });
    }
    if (path.endsWith('/locate/')) {
      listed = listed.map((item) => item.missing ? { id: item.id, name: 'moved.docx', opened_at: item.opened_at } : item);
      return reply({ located: true });
    }
    if (path.endsWith('/recent/')) return reply(listed);
    return reply({ code: 'not_found', message: 'missing' }, 404);
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test('files show type, size and change time, and can be searched, filtered and sorted', async () => {
  const user = userEvent.setup();
  render(<Recent connected />);
  expect((await screen.findByText(/^XLSX, 20 KB, last used .*, changed /)).textContent).toContain('2026');
  expect(names()).toEqual(['budget.xlsx', 'पत्र.docx', 'annual.docx']);
  await user.selectOptions(screen.getByLabelText('Sort recent files'), 'name');
  expect(names()[0]).toBe('annual.docx');
  await user.selectOptions(screen.getByLabelText('File type'), 'DOCX');
  expect(names()).toHaveLength(2);
  await user.type(screen.getByLabelText('Search recent files'), 'पत्र');
  expect(names()).toEqual(['पत्र.docx']);
});

test('a missing file can be located, one entry removed, and the whole list cleared only after confirming', async () => {
  const user = userEvent.setup();
  render(<Recent connected />);
  await screen.findByText('The file was moved, renamed or deleted.');
  expect(screen.queryByRole('button', { name: 'Locate budget.xlsx' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Locate पत्र.docx' }));
  expect(await screen.findByText('moved.docx')).toBeTruthy();
  expect(sent('/locate/')).toEqual([{ recent_id: 2 }]);
  await user.click(screen.getByRole('button', { name: 'Remove annual.docx from the list' }));
  await vi.waitFor(() => expect(names()).toHaveLength(2));
  await user.click(screen.getByRole('button', { name: 'Clear the list' }));
  expect(sent('/forget/')).toEqual([{ recent_id: 3 }]);
  await user.click(screen.getByRole('button', { name: 'Clear now' }));
  expect(await screen.findByText('No recent files to show')).toBeTruthy();
});

test('Finder is offered only for files that are there', async () => {
  const reveal = vi.fn();
  render(<RecentList documents={listed} failed={false} onReveal={reveal}
    actions={{ busy: false } as Parameters<typeof RecentList>[0]['actions']} />);
  expect(screen.queryByRole('button', { name: 'Show पत्र.docx in Finder' })).toBeNull();
  await userEvent.setup().click(screen.getByRole('button', { name: 'Show budget.xlsx in Finder' }));
  expect(reveal).toHaveBeenCalledWith(1);
});
