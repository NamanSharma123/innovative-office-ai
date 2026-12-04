import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { EngineProvider } from '../components/documents';
import Templates from './Templates';

const JOB_ID = 'c'.repeat(32);
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetchMock = vi.fn<typeof fetch>();

function service(protection: string) {
  fetchMock.mockImplementation(async (input) => {
    const path = String(input);
    if (path === '/api/v1/engine/') {
      return reply({ state: 'available', version: '26.8.3.1', opening_enabled: false, network_protection: protection });
    }
    if (path === '/api/v1/generate/document/') return reply({ selected: true, job_id: JOB_ID }, 202);
    return reply({
      id: JOB_ID, kind: 'document_generate', state: 'succeeded', cancel_requested: false, progress: 100, error_code: '',
      notice: '', created_at: '2026-12-03T10:00:00Z', started_at: null, finished_at: null,
    });
  });
}

const show = () => render(<EngineProvider connected><Templates /></EngineProvider>);

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('the title and text are sent, and success is reported after the job succeeds', async () => {
  service('protected');
  const user = userEvent.setup();
  show();
  const save = await screen.findByRole('button', { name: 'Save as Word document' });
  expect(save).toHaveProperty('disabled', true);
  await user.type(screen.getByLabelText('Title'), 'सूचना');
  await user.type(screen.getByLabelText(/^Text/), 'one{Enter}two');
  await user.click(save);
  expect(await screen.findByText(/Document saved/, {}, { timeout: 4000 })).toBeTruthy();
  const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST');
  expect(String(post?.[0])).toBe('/api/v1/generate/document/');
  expect(post?.[1]?.body).toBe(JSON.stringify({ title: 'सूचना', body: 'one\ntwo' }));
});

test('without verified network protection nothing can be saved, and the screen says why', async () => {
  service('missing');
  show();
  expect(await screen.findByText(/network protection for it is verified/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /Save/ })).toBeNull();
  expect(screen.queryByLabelText(/^Text/)).toBeNull();
});

test('a template arranges the typed words, previews them and sends exactly that text', async () => {
  service('protected');
  const user = userEvent.setup();
  show();
  const save = await screen.findByRole('button', { name: 'Save template as Word document' });
  expect(save).toHaveProperty('disabled', true);
  await user.selectOptions(screen.getByLabelText('Template'), 'invoice');
  await user.type(screen.getByLabelText('Invoice number'), '7');
  await user.type(screen.getByLabelText(/^Items/), 'Paper 2 x 50');
  await user.type(screen.getByLabelText(/^Total/), '100');
  expect(screen.getByRole('region', { name: 'Preview' }).textContent).toContain('Paper 2 x 50');
  await user.click(save);
  expect(await screen.findByText(/Document saved/, {}, { timeout: 4000 })).toBeTruthy();
  const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST');
  expect(post?.[1]?.body).toBe(JSON.stringify({ title: 'Invoice 7', body: 'Items\nPaper 2 x 50\n\nTotal: 100' }));
});
