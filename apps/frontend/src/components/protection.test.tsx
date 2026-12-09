import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

import { ProtectionSetup, SETUP_ERRORS } from './protection';

const JOB = 'a'.repeat(32);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** `after` is what the check finds once a setup job has ended. */
function service({ state = 'missing', after = 'protected', error = '', available = true } = {}) {
  const sent: { path: string; body: unknown }[] = [];
  let finished = false;
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    sent.push({ path, body: init?.body ? JSON.parse(init.body as string) : null });
    const reply = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
    if (path.startsWith('/api/v1/protection/') && path !== '/api/v1/protection/setup/') {
      const now = finished && !error ? after : state;
      return reply({
        network_protection: now, problems: now === 'protected' ? [] : ['no network isolation rules are installed'],
        programs: 29, rule_group: 'Innovative Office AI - engine network isolation', setup_available: available,
      });
    }
    if (path === '/api/v1/protection/setup/') return reply({ job_id: JOB });
    finished = true;
    return reply({
      id: JOB, kind: 'protection_setup', state: error ? 'failed' : 'succeeded', cancel_requested: false, progress: 100,
      error_code: error, created_at: '2026-12-08T00:00:00Z', started_at: null, finished_at: null,
    });
  }));
  return sent;
}

const button = (name: string) => screen.queryByRole('button', { name });

test('nothing is changed until the person has read what changes and confirmed', async () => {
  const sent = service();
  const changed = vi.fn();
  render(<ProtectionSetup onChanged={changed} />);
  await userEvent.click(await screen.findByRole('button', { name: 'Set up protection' }));
  expect(screen.getByText(/also applies when you use LibreOffice without this application/)).toBeTruthy();
  expect(screen.getByText(/not yet been proven on a separate test computer/)).toBeTruthy();
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(sent.some((call) => call.path === '/api/v1/protection/setup/')).toBe(false);
  await userEvent.click(screen.getByRole('button', { name: 'Set up protection' }));
  await userEvent.click(screen.getByRole('button', { name: 'Continue and ask Windows' }));
  expect(await screen.findByText('Protection is in place')).toBeTruthy();
  expect(sent.find((call) => call.path === '/api/v1/protection/setup/')?.body).toEqual({ action: 'install', confirm: true });
  expect(changed).toHaveBeenCalled();
});

test('a refused permission prompt is reported and success is not shown', async () => {
  service({ error: 'consent_declined' });
  render(<ProtectionSetup onChanged={() => undefined} />);
  await userEvent.click(await screen.findByRole('button', { name: 'Set up protection' }));
  await userEvent.click(screen.getByRole('button', { name: 'Continue and ask Windows' }));
  expect(await screen.findByText(SETUP_ERRORS.consent_declined ?? '')).toBeTruthy();
  expect(screen.queryByText('Protection is in place')).toBeNull();
});

test('damaged protection offers repair and removal, each confirmed', async () => {
  const sent = service({ state: 'ineffective', after: 'missing' });
  render(<ProtectionSetup onChanged={() => undefined} />);
  await screen.findByRole('button', { name: 'Repair protection' });
  await userEvent.click(screen.getByRole('button', { name: 'Remove protection' }));
  await userEvent.click(screen.getByRole('button', { name: 'Remove the rules' }));
  expect(await screen.findByText('The protection rules were removed.')).toBeTruthy();
  expect(sent.find((call) => call.path === '/api/v1/protection/setup/')?.body).toEqual({ action: 'remove', confirm: true });
});

test('where setup is not possible no setup button is shown, and checking still works', async () => {
  const sent = service({ available: false });
  render(<ProtectionSetup onChanged={() => undefined} />);
  await screen.findByText('Protection is not set up yet');
  expect(button('Set up protection')).toBeNull();
  await userEvent.click(screen.getByRole('button', { name: 'Check again' }));
  expect(sent.some((call) => call.path === '/api/v1/protection/check/')).toBe(true);
});
