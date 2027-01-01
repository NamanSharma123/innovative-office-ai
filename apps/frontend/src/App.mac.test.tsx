import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

vi.mock('./lib/macDrafts', async (original) => ({ ...await original<typeof import('./lib/macDrafts')>(), mac: true }));

import { App } from './App';
import { forgetPreferences } from './lib/preferences';

const sent: { path: string; body: Record<string, unknown> }[] = [];
let settings: Record<string, unknown>;
let files: Record<string, unknown>[];

beforeEach(() => {
  window.location.hash = '';
  sent.length = 0;
  settings = { theme: 'light', retention_hours: 24, low_disk_gb: 2, autosave_minutes: 5, live_autosave_seconds: 15, recovery_days: 0,
    favorite_actions: ['translate'], favorite_templates: ['emi-calculator'] };
  files = [{ id: 1, name: 'Offer.docx', opened_at: '2026-12-30T10:00:00Z', pinned: true },
    { id: 2, name: 'Budget.xlsx', opened_at: '2026-12-29T10:00:00Z' }];
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : {};
    if (init?.body) sent.push({ path, body });
    const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
    if (path.endsWith('/settings/')) { settings = { ...settings, ...body }; return reply(settings); }
    if (path.endsWith('/recent/pin/')) { files = files.map((item) => item.id === body.recent_id ? { ...item, pinned: body.pinned } : item); return reply(body); }
    if (path.endsWith('/documents/recent/')) return reply(files);
    if (path.endsWith('/macos/live/')) return reply({ result: 'ok', document: 'd'.repeat(32), name: 'Budget.xlsx', copies: [] });
    if (path.includes('jobs')) return reply([]);
    if (path.includes('health')) return reply({ status: 'ok', version: '0.1.0', api_version: 'v1' });
    return reply({}, 503);
  }));
});
afterEach(() => { cleanup(); forgetPreferences(); vi.unstubAllGlobals(); });

test('Home starts documents, templates, pinned and recent files, and keeps favourite actions first', async () => {
  const user = userEvent.setup();
  render(<App />);
  const main = screen.getByRole('main');
  const pinned = await within(main).findByRole('region', { name: 'Pinned documents' });
  expect(within(pinned).getByText('Offer.docx')).toBeTruthy();
  for (const name of ['Open Writer', 'Open Sheets', 'Open Slides']) expect(within(main).getByRole('link', { name })).toBeTruthy();
  const quick = within(main).getByRole('region', { name: 'Quick actions' });
  await waitFor(() => expect(within(quick).getAllByRole('link')[0]?.textContent).toContain('Translate'));
  await user.click(within(quick).getByRole('button', { name: 'Add Lock a file with a password to favourites' }));
  await waitFor(() => expect(settings.favorite_actions).toEqual(['translate', 'lock']));
  const templates = within(main).getByRole('region', { name: 'Start from a template' });
  expect(within(templates).getAllByRole('button')[0]?.getAttribute('aria-label')).toBe('Use EMI calculator');
  expect(within(templates).getByRole('link', { name: 'All 33 templates' }).getAttribute('href')).toBe('#/templates');
  await user.click(within(pinned).getByRole('button', { name: 'Unpin Offer.docx' }));
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Pinned documents' })).toBeNull());
  // The state of the local service and the version are always in view.
  expect(screen.getByText('Local service ready')).toBeTruthy();
  expect(screen.getByText(/Version 0\.1\.0/)).toBeTruthy();
});

test('the command palette makes a document, finds a template and opens a recent file', async () => {
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole('region', { name: 'Pinned documents' });
  const find = async (words: string) => {
    await user.keyboard('{Control>}k{/Control}');
    await user.type(screen.getByRole('combobox', { name: 'Search commands' }), words);
  };
  await find('new slides');
  expect(screen.getAllByRole('option')[0]?.textContent).toContain('New Slides document');
  await user.keyboard('{Escape}');
  await find('gst');
  expect(screen.getByRole('option').textContent).toContain('GST calculator template');
  await user.keyboard('{Escape}');
  await find('budget.xlsx');
  await waitFor(() => expect(screen.getByRole('option').textContent).toContain('Budget.xlsx'));
  await user.keyboard('{Enter}');
  expect(window.location.hash).toBe('#/sheets');
  await waitFor(() => expect(sent.some((item) => item.body.operation === 'resume' && item.body.recent === 2)).toBe(true));
});
