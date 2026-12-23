import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

import { Vault } from './vault';

type State = { exists: boolean; unlocked: boolean; count: number; idle_minutes: number; seconds_left: number; retry_after: number };

function serve(initial: Partial<State>) {
  let state: State = { exists: false, unlocked: false, count: 0, idle_minutes: 5, seconds_left: 0, retry_after: 0, ...initial };
  let items = [{ id: 'a'.repeat(32), name: 'salary.xlsx', size: 2048, added: 1 }];
  const sent: { path: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(init.body as string) : null;
    sent.push({ path, body });
    const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
    if (path === '/api/v1/vault/create/') { state = { ...state, exists: true, unlocked: true }; return reply(state, 201); }
    if (path === '/api/v1/vault/unlock/') {
      if (body.password !== 'right password!') return reply({ reason: 'wrong_password' }, 401);
      state = { ...state, unlocked: true, count: items.length, seconds_left: 300 };
      return reply(state);
    }
    if (path === '/api/v1/vault/lock/') { state = { ...state, unlocked: false }; return reply(state); }
    if (path === '/api/v1/vault/items/') return reply({ items });
    if (path === '/api/v1/vault/import/') return reply({ imported: true, name: 'new.docx' }, 201);
    if (path === '/api/v1/vault/export/') return reply({ saved: true, name: 'back.xlsx' });
    if (path === '/api/v1/vault/verify/') return reply({ verified: true });
    if (path === '/api/v1/vault/remove/') { items = []; return reply({ removed: true }); }
    return reply(state);
  }));
  return sent;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('a new locker needs a matching password of at least ten characters, and says it cannot be recovered', async () => {
  const sent = serve({});
  const user = userEvent.setup();
  render(<Vault />);
  const create = await screen.findByRole('button', { name: 'Create locker' });
  expect(screen.getByText(/forgotten password cannot be recovered/i)).toBeTruthy();
  await user.type(screen.getByLabelText('Password'), 'short');
  await user.type(screen.getByLabelText(/^Password again/), 'short');
  expect((create as HTMLButtonElement).disabled).toBe(true);
  await user.clear(screen.getByLabelText('Password'));
  await user.clear(screen.getByLabelText(/^Password again/));
  await user.type(screen.getByLabelText('Password'), 'a long enough password');
  await user.type(screen.getByLabelText(/^Password again/), 'a different password');
  expect((create as HTMLButtonElement).disabled).toBe(true);
  await user.clear(screen.getByLabelText(/^Password again/));
  await user.type(screen.getByLabelText(/^Password again/), 'a long enough password');
  await user.click(create);
  await waitFor(() => expect(screen.getByRole('status').textContent).toContain('ready'));
  expect(sent.find((item) => item.path === '/api/v1/vault/create/')?.body).toEqual({ password: 'a long enough password' });
});

test('a locked locker shows nothing but the password box; a wrong password says so and keeps it locked', async () => {
  serve({ exists: true });
  const user = userEvent.setup();
  render(<Vault />);
  await user.type(await screen.findByLabelText('Password'), 'wrong password');
  await user.click(screen.getByRole('button', { name: 'Unlock' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('The password is wrong.'));
  expect(screen.queryByRole('list')).toBeNull();
  expect((screen.getByLabelText<HTMLInputElement>('Password')).value).toBe('wrong password');
});

test('unlock, add, save a copy, check, lock, and remove only after a second confirmation', async () => {
  const sent = serve({ exists: true });
  const user = userEvent.setup();
  render(<Vault />);
  await user.type(await screen.findByLabelText('Password'), 'right password!');
  await user.click(screen.getByRole('button', { name: 'Unlock' }));
  expect(await screen.findByText('salary.xlsx')).toBeTruthy();
  expect(sent.find((item) => item.path === '/api/v1/vault/unlock/')?.body).toEqual({ password: 'right password!' });

  await user.click(screen.getByRole('button', { name: 'Add a file' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Added new.docx'));
  await user.click(screen.getByRole('button', { name: 'Save a copy of salary.xlsx' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Saved back.xlsx'));
  await user.click(screen.getByRole('button', { name: 'Check salary.xlsx' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('salary.xlsx is intact.'));

  await user.click(screen.getByRole('button', { name: 'Remove salary.xlsx' }));
  expect(sent.some((item) => item.path === '/api/v1/vault/remove/')).toBe(false);     // not until confirmed
  await user.click(screen.getByRole('button', { name: 'Remove salary.xlsx permanently' }));
  await waitFor(() => expect(sent.find((item) => item.path === '/api/v1/vault/remove/')?.body)
    .toEqual({ id: 'a'.repeat(32), confirm: true }));

  await user.click(screen.getByRole('button', { name: 'Lock now' }));
  await waitFor(() => expect(screen.getByText('The locker is locked')).toBeTruthy());
});
