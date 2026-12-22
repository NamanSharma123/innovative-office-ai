import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { forgetPreferences, loadPreferences } from '../lib/preferences';
import { StorageManagement } from './storage';

const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetchMock = vi.fn<typeof fetch>();
let removable = 2;
let preferences = { theme: 'system', retention_hours: 24, low_disk_gb: 2 };

const sent = (path: string) => fetchMock.mock.calls
  .filter(([input, init]) => String(input) === path && init?.method === 'POST')
  .map(([, init]) => JSON.parse(String(init?.body)) as unknown);

beforeEach(() => {
  removable = 2;
  preferences = { theme: 'system', retention_hours: 24, low_disk_gb: 2 };
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (input, init) => {
    const path = String(input);
    if (path === '/api/v1/settings/') {
      if (init?.method === 'POST') preferences = JSON.parse(String(init.body)) as typeof preferences;
      return reply(preferences);
    }
    if (path === '/api/v1/system/storage/clean/') {
      removable = 0;
      return reply({ freed_bytes: 5 * 1024 ** 2 });
    }
    return reply({
      custom_location: false, free_bytes: 1024 ** 3, low_space: true, jobs_active: false,
      categories: [
        { id: 'temporary', bytes: 6 * 1024 ** 2, removable_bytes: removable ? 5 * 1024 ** 2 : 0, removable_items: removable },
        { id: 'recovery', bytes: 1024, removable_bytes: 0, removable_items: 0 },
      ],
    });
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  forgetPreferences();
  vi.unstubAllGlobals();
});

test('nothing is removed until the cleanup is confirmed', async () => {
  const user = userEvent.setup();
  render(<StorageManagement />);
  await user.click(await screen.findByRole('button', { name: 'Clean up' }));
  expect(screen.getByText(/Remove 2 unused items \(5\.0 MB\)/)).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Keep them' }));
  expect(sent('/api/v1/system/storage/clean/')).toEqual([]);
  await user.click(screen.getByRole('button', { name: 'Clean up' }));
  await user.click(screen.getByRole('button', { name: 'Remove now' }));
  expect(await screen.findByText('Cleanup finished. 5.0 MB freed.')).toBeTruthy();
  expect(sent('/api/v1/system/storage/clean/')).toEqual([{ confirm: true }]);
  expect(await screen.findByText('There is nothing to clean up.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Clean up' })).toBeNull();
});

test('low space is announced and changed limits are saved', async () => {
  await loadPreferences();
  const user = userEvent.setup();
  render(<StorageManagement />);
  expect(await screen.findByText(/Free space is running low/)).toBeTruthy();
  const hours = screen.getByLabelText('Keep unused files for (hours)');
  await user.clear(hours);
  await user.type(hours, '72');
  await user.click(screen.getByRole('button', { name: 'Save limits' }));
  expect(await screen.findByText('Saved.')).toBeTruthy();
  expect(sent('/api/v1/settings/')).toEqual([{ theme: 'system', retention_hours: 72, low_disk_gb: 2, autosave_minutes: 5 }]);
});

test('unread settings are not presented as saved', async () => {
  render(<StorageManagement />);
  expect(screen.getByText('Saved settings have not been read yet.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Save limits' })).toBeNull();
});
