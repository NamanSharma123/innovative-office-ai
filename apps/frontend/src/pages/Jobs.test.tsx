import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import type { Job } from '../lib/api';
import Jobs from './Jobs';

const BASE: Job = {
  id: 'a'.repeat(32), kind: 'database_backup', state: 'running', cancel_requested: false, progress: 40,
  error_code: '', created_at: '2026-11-27T10:00:00Z', started_at: '2026-11-27T10:00:01Z', finished_at: null,
};
const fetchMock = vi.fn<typeof fetch>();
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('an empty list says so and offers no controls', async () => {
  fetchMock.mockImplementation(async () => reply([]));
  render(<Jobs />);
  expect(await screen.findByText('No jobs yet')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
});

test('a running job shows real progress, and cancel is requested before it is confirmed', async () => {
  let current: Job = BASE;
  fetchMock.mockImplementation(async (_input, init) => {
    if (init?.method === 'POST') {
      current = { ...BASE, cancel_requested: true };
      return reply(current, 202);
    }
    return reply([current]);
  });
  const user = userEvent.setup();
  render(<Jobs />);
  const bar = await screen.findByRole('progressbar');
  expect(bar.getAttribute('value')).toBe('40');
  await user.click(screen.getByRole('button', { name: /^Cancel / }));
  await screen.findByText('Cancelling');
  expect(screen.queryByRole('button')).toBeNull();
  const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST');
  expect(post?.[0]).toBe(`/api/v1/jobs/${BASE.id}/cancel/`);
  expect(post?.[1]).toMatchObject({ body: '{}', credentials: 'same-origin' });
});

test('a failed job explains itself and can be run again; a refusal is shown', async () => {
  fetchMock.mockImplementation(async (_input, init) =>
    init?.method === 'POST'
      ? reply({ code: 'too_many_requests', message: 'Too many requests. Try again shortly.' }, 429)
      : reply([{ ...BASE, state: 'failed', error_code: 'interrupted' }]),
  );
  const user = userEvent.setup();
  render(<Jobs />);
  expect(await screen.findByText('The application closed before this finished.')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: /^Run again/ }));
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Too many requests'));
});

test('a list failure or a malformed list is an error, not an empty list', async () => {
  fetchMock.mockImplementation(async () => reply([{ id: 1 }]));
  render(<Jobs />);
  expect((await screen.findByRole('alert')).textContent).toContain('Jobs could not be read');
  expect(screen.queryByText('No jobs yet')).toBeNull();
});

test('a full page offers older jobs, and the last page does not', async () => {
  const many = (count: number, letter: string): Job[] => Array.from({ length: count }, (_, index) => ({
    ...BASE, state: 'succeeded', id: letter.repeat(29) + String(index).padStart(3, '0'),
  }));
  fetchMock.mockImplementation(async (input) => reply(String(input).endsWith('/jobs/pages/2/') ? many(3, 'b') : many(50, 'a')));
  const user = userEvent.setup();
  render(<Jobs />);
  expect(await screen.findAllByRole('listitem')).toHaveLength(50);
  expect(screen.getByRole('button', { name: 'Newer' }).hasAttribute('disabled')).toBe(true);
  await user.click(screen.getByRole('button', { name: 'Older' }));
  await waitFor(() => expect(screen.getAllByRole('listitem')).toHaveLength(3));
  expect(screen.getByRole('button', { name: 'Older' }).hasAttribute('disabled')).toBe(true);
  await user.click(screen.getByRole('button', { name: 'Newer' }));
  await waitFor(() => expect(screen.getAllByRole('listitem')).toHaveLength(50));
});
