import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

vi.mock('../lib/macDrafts', async (original) => ({ ...await original<typeof import('../lib/macDrafts')>(), mac: true }));

import { OFFICE_TEMPLATES, templatePicture } from '../lib/officeTemplates';
import { forgetPreferences, loadPreferences } from '../lib/preferences';
import Templates from './Templates';

const OWN = 'b'.repeat(32);
const sent: { path: string; body: Record<string, unknown> }[] = [];
let settings: Record<string, unknown>;
let own: unknown[];
let answer: Record<string, unknown>;

beforeEach(async () => {
  sent.length = 0;
  own = [{ kind: 'writer', template: OWN, name: 'दफ़्तर पत्र', png: 'AAAA' }];
  answer = { result: 'ok', name: 'Office letter.docx' };
  settings = { theme: 'light', retention_hours: 24, low_disk_gb: 2, autosave_minutes: 5, live_autosave_seconds: 15, recovery_days: 0,
    favorite_templates: ['invoice'] };
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : {};
    if (init?.body) sent.push({ path, body });
    if (path.endsWith('/settings/')) { settings = { ...settings, ...body }; return new Response(JSON.stringify(settings)); }
    if (path.endsWith('/macos/templates/')) {
      return new Response(JSON.stringify(body.operation === 'list' ? { result: 'ok', templates: own, blocked: 0 } : answer));
    }
    if (path.endsWith('/macos/live/')) return new Response(JSON.stringify({ result: 'ok', document: 'c'.repeat(32) }));
    return new Response('{}', { status: 404 });
  }));
  await loadPreferences();
});
afterEach(() => { cleanup(); forgetPreferences(); vi.unstubAllGlobals(); });

const uses = () => screen.queryAllByRole('button', { name: /^Use / }).map((item) => item.getAttribute('aria-label'));

test('every built-in template has its own drawn first page', () => {
  expect(new Set(OFFICE_TEMPLATES.map((item) => templatePicture(item.id))).size).toBe(33);
  expect(OFFICE_TEMPLATES.every((item) => templatePicture(item.id))).toBe(true);
});

test('templates are found by words, type, category and favourites', async () => {
  const user = userEvent.setup();
  render(<Templates />);
  await screen.findByRole('button', { name: 'Use दफ़्तर पत्र' });
  expect(uses()).toHaveLength(34);
  await user.type(screen.getByLabelText('Search templates'), 'tax');
  expect(uses()).toEqual(['Use Income tax estimate', 'Use दफ़्तर पत्र']);
  await user.clear(screen.getByLabelText('Search templates'));
  await user.selectOptions(screen.getByLabelText('Template type'), 'slides');
  expect(uses()).toHaveLength(7);
  await user.selectOptions(screen.getByLabelText('Template type'), '');
  await user.click(screen.getByRole('button', { name: 'Registers' }));
  expect(uses()).toContain('Use Stock management');
  expect(uses()).toHaveLength(7);
  await user.click(screen.getByRole('button', { name: 'Favourites' }));
  expect(uses()).toEqual(['Use Invoice', 'Use दफ़्तर पत्र']);
  await user.click(screen.getByRole('button', { name: 'Remove Invoice from favourites' }));
  await waitFor(() => expect(settings.favorite_templates).toEqual([]));
  expect(screen.getByText(/Choose the star/)).toBeTruthy();
});

test('own templates are renamed, exported, imported and deleted after a question', async () => {
  const user = userEvent.setup();
  render(<Templates />);
  const last = () => sent.filter((item) => item.body.operation !== 'list').at(-1)?.body;
  await user.click(await screen.findByRole('button', { name: 'Rename दफ़्तर पत्र' }));
  const name = screen.getByLabelText('New name');
  await user.clear(name);
  await user.type(name, 'a/b');
  expect(screen.getByRole('button', { name: 'Save name' })).toHaveProperty('disabled', true);
  await user.clear(name);
  await user.type(name, 'Office letter{Enter}');
  await waitFor(() => expect(last()).toEqual({ operation: 'rename', kind: 'writer', template: OWN, name: 'Office letter' }));
  await user.click(await screen.findByRole('button', { name: 'Export दफ़्तर पत्र' }));
  expect(await screen.findByText('Saved Office letter.docx.')).toBeTruthy();
  answer = { result: 'unknown' };
  await user.click(screen.getByRole('button', { name: 'Import for Sheets' }));
  expect(await screen.findByText(/Choose a file that the editor on this Mac saved/)).toBeTruthy();
  expect(last()).toEqual({ operation: 'import', kind: 'sheets' });
  await user.click(screen.getByRole('button', { name: 'Delete दफ़्तर पत्र' }));
  expect(last()?.operation).toBe('import');
  answer = { result: 'ok' };
  own = [];
  await user.click(screen.getByRole('button', { name: 'Delete' }));
  expect(await screen.findByText('You have not saved a template yet.')).toBeTruthy();
  expect(last()).toEqual({ operation: 'remove', kind: 'writer', template: OWN });
});

test('using a template opens it in its editor, and never replaces an open document', async () => {
  const user = userEvent.setup();
  render(<Templates />);
  await user.click(screen.getByRole('button', { name: 'Use EMI calculator' }));
  expect(window.location.hash).toBe('#/sheets');
  await waitFor(() => expect(sent.at(-1)?.body).toMatchObject({ kind: 'sheets', operation: 'start', template: 'emi-calculator' }));
  await user.click(screen.getByRole('button', { name: 'Use Salary sheet' }));
  expect(within(screen.getByRole('alert')).getByText(/already open in Sheets/)).toBeTruthy();
  expect(sent.filter((item) => item.body.operation === 'start')).toHaveLength(1);
});
