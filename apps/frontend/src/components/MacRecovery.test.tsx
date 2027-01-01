import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { loadPreferences } from '../lib/preferences';
import { MacRecovery } from './MacOffice';

const sent: Record<string, unknown>[] = [];
const now = Date.now();
const copy = (kind: string, letter: string, age: number, versions: number[] = []) =>
  ({ kind, document: letter.repeat(32), modified: now - age * 60_000, versions });

beforeEach(async () => {
  sent.length = 0;
  let settings = { theme: 'light', retention_hours: 24, low_disk_gb: 2, autosave_minutes: 5, live_autosave_seconds: 15, recovery_days: 0 };
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(init.body as string) : null;
    const reply = (value: unknown) => new Response(JSON.stringify(value), { status: 200 });
    if (body) sent.push({ path, ...body });
    if (path === '/api/v1/settings/') {
      if (body) settings = { ...settings, ...body };
      return reply(settings);
    }
    if (body?.operation === 'copies') {
      return reply({ result: 'ok', blocked: 0, copies: [
        copy('writer', 'a', 1, [now - 600_000, now - 1_200_000]), copy('sheets', 'b', 2), copy('writer', 'c', 3),
      ] });
    }
    return reply({ result: 'ok', document: 'e'.repeat(32), copies: [] });
  }));
  await loadPreferences();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('the recovery page changes the interval at once but asks before a limit deletes copies', async () => {
  const user = userEvent.setup();
  render(<MacRecovery />);
  await user.selectOptions(await screen.findByLabelText('Autosave'), 'Every minute');
  await waitFor(() => expect(sent.at(-1)).toMatchObject({ operation: 'copies' }));
  expect(sent.find((item) => item.path === '/api/v1/settings/')).toMatchObject({ live_autosave_seconds: 60, recovery_days: 0 });
  const saves = () => sent.filter((item) => item.path === '/api/v1/settings/').length;
  await user.selectOptions(screen.getByLabelText('Keep recovery copies'), '30 days');
  const question = screen.getByRole('group', { name: 'Confirm the change' });
  expect(question.textContent).toContain('including work you never saved');
  await user.click(within(question).getByRole('button', { name: 'Keep them' }));
  expect(saves()).toBe(1);
  await user.selectOptions(screen.getByLabelText('Keep recovery copies'), '30 days');
  await user.click(screen.getByRole('button', { name: 'Delete older copies' }));
  await waitFor(() => expect(sent.filter((item) => item.path === '/api/v1/settings/').at(-1)).toMatchObject({ recovery_days: 30 }));
});

test('earlier versions are offered, and the newest copy of each type is restored together', async () => {
  const user = userEvent.setup();
  render(<MacRecovery />);
  const versions = await screen.findByLabelText(/Earlier versions of writer/);
  expect(within(versions).getAllByRole('option')).toHaveLength(3);
  await user.click(screen.getByRole('button', { name: 'Restore the newest of each type (2)' }));
  await waitFor(() => expect(sent.filter((item) => item.operation === 'restore')).toHaveLength(2));
  expect(sent.filter((item) => item.operation === 'restore').map((item) => [item.kind, String(item.document)[0]]))
    .toEqual([['writer', 'a'], ['sheets', 'b']]);
  expect(window.location.hash).toBe('#/writer');
});
