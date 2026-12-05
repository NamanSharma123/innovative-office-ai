import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

import { PdfTools, resultText } from './pdf';

const JOB = 'a'.repeat(32);

function serve(enabled: boolean) {
  const sent: { path: string; body: unknown }[] = [];
  let picked = 0;
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    sent.push({ path, body: init?.body ? JSON.parse(init.body as string) : null });
    const reply = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
    if (path === '/api/v1/pdf/') return reply({ enabled });
    if (path === '/api/v1/pdf/pick/') {
      picked += 1;
      return reply({ selected: true, document: { id: `id${picked}`, name: `file${picked}.pdf` } });
    }
    if (path === '/api/v1/pdf/run/') return reply({ selected: true, job_id: JOB });
    return reply({
      id: JOB, kind: 'pdf_task', state: 'succeeded', cancel_requested: false, progress: 100, error_code: '',
      created_at: '2026-12-05T00:00:00Z', started_at: null, finished_at: null,
      measures: { pages: 3, input_bytes: 2048, output_bytes: 1024 },
    });
  }));
  return sent;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('a build that does not accept files offers no PDF controls', async () => {
  serve(false);
  render(<PdfTools />);
  expect(await screen.findByText('PDF tools are switched off')).toBeTruthy();
  expect(screen.queryAllByRole('button')).toHaveLength(0);
});

test('merge sends the opaque IDs in the listed order and reports the measured result', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<PdfTools />);
  const add = await screen.findByRole('button', { name: 'Add a PDF file' });
  const merge = screen.getByRole('button', { name: 'Merge' });
  await user.click(add);
  expect((merge as HTMLButtonElement).disabled).toBe(true);
  await user.click(add);
  await user.click(screen.getByRole('button', { name: 'Move file2.pdf up' }));
  await user.click(merge);
  await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Pages: 3.'));
  const run = sent.find((item) => item.path === '/api/v1/pdf/run/');
  expect(run?.body).toEqual({ operation: 'merge', documents: ['id2', 'id1'] });
});

test('a failed task says why and that nothing was saved', () => {
  const failed = { state: 'failed', error_code: 'not_smaller' } as Parameters<typeof resultText>[0];
  expect(resultText(failed)).toContain('nothing was saved');
});

test('the development test mode is labelled as one', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ enabled: true, test_only: true }))));
  render(<PdfTools />);
  expect((await screen.findByRole('note')).textContent).toContain('Development test mode');
});
