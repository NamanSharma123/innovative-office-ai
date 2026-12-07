import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { MacroEditor, MacroManager, MacroSecurityCenter } from './macros';

const ID = `session-${'b'.repeat(32)}`;
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetchMock = vi.fn<typeof fetch>();
const POLICY = {
  mode: 'disabled',
  execution_enabled: false,
  gate: {
    network_protection: 'missing', isolation_boundary: 'not_available', signature_verification: 'not_implemented',
    administrator_policy: 'not_implemented',
  },
  modes: [
    { id: 'disabled', title: 'Disable all macros', description: 'Nothing runs.', available: true, reasons: [] },
    {
      id: 'approve', title: 'Approve per document or session', description: 'Run macros you approve.', available: false,
      reasons: ['Requires a verified filesystem and process boundary for LibreOffice, which does not exist yet.'],
    },
  ],
};
const SESSION = {
  id: ID, name: 'book.ods', suffix: '.ods', state: 'clean', copy_modified: false, original: 'unchanged',
  editor_open: false, macros_bearing: true, macro_parts: 1, macro_events: 1, macros_signed: false,
  opened_at: '2026-12-02T10:00:00Z', saved_back_at: null,
};

function serve(sessions: unknown[]) {
  fetchMock.mockImplementation(async (input) => {
    const path = String(input);
    if (path === '/api/v1/macros/policy/') return reply(POLICY);
    if (path === '/api/v1/documents/sessions/') return reply(sessions);
    if (path === `/api/v1/documents/sessions/${ID}/macros/`) {
      return reply({
        bearing: true, events: 1, signed: false,
        parts: [{ name: 'Basic/Standard/Module1.xml', kind: 'basic', size: 342, sha256: 'f'.repeat(64) }],
      });
    }
    return reply({ code: 'not_found', message: 'x' }, 404);
  });
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('the security center says macros are off, and only the disable mode can be chosen', async () => {
  serve([]);
  render(<MacroSecurityCenter connected />);
  expect(await screen.findByText('Macros are turned off.')).toBeTruthy();
  const radios = screen.getAllByRole('radio') as HTMLInputElement[];
  expect(radios.map((radio) => [radio.disabled, radio.checked])).toEqual([[false, true], [true, false]]);
  expect(screen.getByText(/Not available: Requires a verified filesystem and process boundary/)).toBeTruthy();
  expect(screen.getByText('Not installed')).toBeTruthy();
  expect(screen.getAllByText('Not implemented yet')).toHaveLength(2);
  expect(screen.queryByRole('button')).toBeNull();
});

test('the manager lists the macros a document carries, and offers no way to run them', async () => {
  serve([SESSION, { ...SESSION, id: `session-${'c'.repeat(32)}`, name: 'plain.docx', suffix: '.docx', macros_bearing: false }]);
  const user = userEvent.setup();
  render(<MacroManager connected />);
  expect(await screen.findByText('book.ods')).toBeTruthy();
  expect(screen.queryByText('plain.docx')).toBeNull();
  await user.click(screen.getByRole('button', { name: /Show the macros in book.ods/ }));
  expect(await screen.findByText('Basic/Standard/Module1.xml')).toBeTruthy();
  expect(screen.getByText('Basic module')).toBeTruthy();
  expect(screen.getByText(/1 event binding .* Nothing runs/)).toBeTruthy();
  expect(screen.getByText(/No signature is present./)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /run|record/i })).toBeNull();
});

test('with no macro documents the manager is an explanation, not an empty table', async () => {
  serve([{ ...SESSION, name: 'plain.docx', suffix: '.docx', macros_bearing: false }]);
  render(<MacroManager connected />);
  expect(await screen.findByText('No documents to manage macros for')).toBeTruthy();
});

test('a module is shown as text, edited and sent to the working copy only', async () => {
  const sent: unknown[] = [];
  fetchMock.mockImplementation(async (input, init) => {
    const path = String(input);
    if (path.endsWith('/modules/read/')) return reply({ library: 'Standard', module: 'Module1', source: 'Sub A\nEnd Sub' });
    if (path.endsWith('/modules/') && init?.method === 'POST') {
      sent.push(JSON.parse(String(init.body)));
      return reply({ done: true, result: 'saved' });
    }
    return reply([{ library: 'Standard', module: 'Module1' }]);
  });
  const user = userEvent.setup();
  render(<MacroEditor id={ID} editorOpen={false} />);
  await user.click(await screen.findByRole('button', { name: 'Standard.Module1' }));
  await user.type(screen.getByRole('textbox', { name: /Basic source/ }), "\n' note");
  await user.click(screen.getByRole('button', { name: 'Save module' }));
  expect(await screen.findByText(/the original is not replaced/)).toBeTruthy();
  expect(sent).toEqual([{ library: 'Standard', module: 'Module1', source: "Sub A\nEnd Sub\n' note", create: false }]);
});

test('while the document is open in LibreOffice its macros cannot be changed', async () => {
  fetchMock.mockImplementation(async () => reply([]));
  render(<MacroEditor id={ID} editorOpen />);
  const button = screen.getByRole('button', { name: 'New module' }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
});
