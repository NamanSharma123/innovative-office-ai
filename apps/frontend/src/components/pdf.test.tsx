import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

import { OcrTool } from './ocr';
import { PdfTools, resultText } from './pdf';

const JOB = 'a'.repeat(32);

function serve(enabled: boolean, pages = 3) {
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
    if (path === '/api/v1/pdf/result/') return reply({ selected: true, document: { id: 'result1', name: 'joined.pdf' } });
    if (path === '/api/v1/pdf/print/') return reply({ printing: true });
    if (path === '/api/v1/pdf/look/') {
      const body = init?.body ? JSON.parse(init.body as string) : {};
      if (body.query) return reply({ pages: 3, total: 3, matches: [{ page: 2, count: 2 }, { page: 3, count: 1 }] });
      if (body.page) return reply({ pages, page: body.page, png: 'iVBORw0KGgo=' });
      return reply({ pages, bytes: 2048, metadata: {} });
    }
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

test('a chosen file is shown with thumbnails, zoom and a word search that jumps to the pages found', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<PdfTools />);
  await user.click(await screen.findByRole('radio', { name: /Extract text/ }));
  await user.click(screen.getByRole('button', { name: 'Choose a PDF file' }));
  expect(await screen.findByRole('button', { name: 'Go to page 3' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Zoom in' }));
  await waitFor(() => expect(sent.some((item) => (item.body as { side?: number } | null)?.side === 1300)).toBe(true));
  await user.type(screen.getByLabelText('Find words in this file'), 'invoice');
  await user.click(screen.getByRole('button', { name: 'Find' }));
  await waitFor(() => expect(screen.getByText(/Found 3 times/)).toBeTruthy());
  expect(sent.some((item) => (item.body as { query?: string } | null)?.query === 'invoice')).toBe(true);
  await waitFor(() => expect(screen.getByText('Page 2 of 3')).toBeTruthy());
});

test('a saved PDF result can be read in the same window', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<PdfTools />);
  const add = await screen.findByRole('button', { name: 'Add a PDF file' });
  await user.click(add);
  await user.click(add);
  await user.click(screen.getByRole('button', { name: 'Merge' }));
  await user.click(await screen.findByRole('button', { name: 'View the result here' }));
  expect(await screen.findByText('Result: joined.pdf')).toBeTruthy();
  const shown = sent.find((item) => item.path === '/api/v1/pdf/result/');
  expect(shown?.body).toEqual({ job_id: JOB });
});

test('compress says how much smaller the file is, in percent, and says so when it is not smaller', () => {
  const done = (before: number, after: number) => (
    { state: 'succeeded', measures: { pages: 2, input_bytes: before, output_bytes: after } } as Parameters<typeof resultText>[0]
  );
  expect(resultText(done(1000, 600), 'compress')).toContain('Smaller by 40%.');
  expect(resultText(done(1000, 1000), 'compress')).toContain('Not smaller');
  expect(resultText(done(1000, 600), 'merge')).not.toContain('Smaller by');
});

test('large PDF navigation loads only the selected group of thumbnails', async () => {
  const sent = serve(true, 100);
  const user = userEvent.setup();
  render(<PdfTools />);
  await user.click(await screen.findByRole('radio', { name: /Extract text/ }));
  await user.click(screen.getByRole('button', { name: 'Choose a PDF file' }));
  const box = await screen.findByRole('spinbutton', { name: 'Page number' });
  await user.clear(box);
  await user.type(box, '61');
  await user.click(screen.getByRole('button', { name: 'Go' }));
  expect(await screen.findByRole('img', { name: 'Page 61 of file1.pdf' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Go to page 61' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Go to page 1' })).toBeNull();
  expect(sent.filter(item => (item.body as { side?: number } | null)?.side === 140).length).toBeLessThanOrEqual(12);
});

test('End and Home navigate the focused PDF preview', async()=>{
  serve(true, 100);
  const user=userEvent.setup();
  render(<PdfTools/>);
  await user.click(await screen.findByRole('radio',{name:/Extract text/}));
  await user.click(screen.getByText('Choose a PDF file'));
  (await screen.findByRole('region',{name:'PDF preview'})).focus();
  await user.keyboard('{End}');
  expect(await screen.findByAltText('Page 100 of file1.pdf')).toBeTruthy();
});

const runs = (sent: { path: string; body: unknown }[]) =>
  sent.filter((item) => item.path === '/api/v1/pdf/run/').map((item) => item.body);

test('a password is typed twice, sent once and not kept on the screen', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<PdfTools />);
  await user.click(await screen.findByRole('radio', { name: 'Add a password' }));
  await user.click(screen.getByRole('button', { name: 'Choose a PDF file' }));
  const button = screen.getByRole('button', { name: 'Protect' }) as HTMLButtonElement;
  const first = screen.getByLabelText('Password') as HTMLInputElement;
  expect(first.type).toBe('password');
  await user.type(first, 'long enough');
  await user.type(screen.getByLabelText('Password again'), 'long enouhg');
  expect(button.disabled).toBe(true);
  expect(screen.getByText('The two passwords are not the same.')).toBeTruthy();
  await user.clear(screen.getByLabelText('Password again'));
  await user.type(screen.getByLabelText('Password again'), 'long enough');
  await user.click(button);
  await waitFor(() => expect(runs(sent)).toEqual([{ operation: 'protect', documents: ['id1'], password: 'long enough' }]));
  await waitFor(() => expect(first.value).toBe(''));
});

test('watermark takes several files; a note goes on the page being shown', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<PdfTools />);
  await user.click(await screen.findByRole('radio', { name: 'Watermark' }));
  await user.click(screen.getByRole('button', { name: 'Choose a PDF file' }));
  await user.click(await screen.findByRole('button', { name: 'Add a PDF file' }));
  expect(await screen.findByText(/2 files: the results are saved together/)).toBeTruthy();
  await user.type(screen.getByLabelText('Words to write'), 'गोपनीय');
  await user.click(screen.getByRole('button', { name: 'Add watermark' }));
  await waitFor(() => expect(runs(sent)).toHaveLength(1));
  expect(runs(sent)[0]).toEqual({ operation: 'watermark', documents: ['id1', 'id2'], text: 'गोपनीय' });

  await user.click(screen.getByRole('radio', { name: 'Add a note' }));
  await user.click(await screen.findByRole('button', { name: 'Next page' }));
  await user.type(screen.getByRole('textbox', { name: /Note/ }), 'Check');
  await user.click(screen.getByRole('button', { name: 'Add note' }));
  await waitFor(() => expect(runs(sent)).toHaveLength(2));
  expect(runs(sent)[1]).toEqual({ operation: 'note', documents: ['id1'], text: 'Check', page: 2 });
});

test('delete, highlight and numbering send only what they need', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<PdfTools />);
  await user.click(await screen.findByRole('radio', { name: 'Delete pages' }));
  await user.click(screen.getByRole('button', { name: 'Choose a PDF file' }));
  expect((screen.getByRole('button', { name: 'Save without them' }) as HTMLButtonElement).disabled).toBe(true);
  await user.type(screen.getByRole('textbox', { name: 'Pages' }), '2');
  await user.click(screen.getByRole('button', { name: 'Save without them' }));
  await user.click(screen.getByRole('radio', { name: 'Highlight words' }));
  await user.type(screen.getByLabelText('Words to highlight'), 'budget');
  await user.click(screen.getByRole('button', { name: 'Highlight' }));
  await user.click(screen.getByRole('radio', { name: 'Page numbers' }));
  await user.click(screen.getByRole('button', { name: 'Add numbers' }));
  await user.click(screen.getByRole('radio', { name: 'Pages to pictures' }));
  await user.click(screen.getByRole('button', { name: 'Make pictures' }));
  await waitFor(() => expect(runs(sent)).toEqual([
    { operation: 'delete', documents: ['id1'], pages: '2' },
    { operation: 'highlight', documents: ['id1'], text: 'budget' },
    { operation: 'number', documents: ['id1'], start: 1 },
    { operation: 'to_images', documents: ['id1'] },
  ]));
});

test('print sends only the opaque ID, and a scan is handed to OCR without choosing it again', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<PdfTools />);
  await user.click(await screen.findByRole('radio', { name: 'Extract text' }));
  await user.click(screen.getByRole('button', { name: 'Choose a PDF file' }));
  await user.click(await screen.findByRole('button', { name: 'Print' }));
  expect(sent.find((item) => item.path === '/api/v1/pdf/print/')?.body).toEqual({ document: 'id1' });
  await user.click(screen.getByRole('button', { name: 'Read text with OCR' }));
  expect(window.location.hash).toBe('#/ocr');
  cleanup();
  vi.stubGlobal('fetch', vi.fn(async (path: string) => new Response(JSON.stringify(
    path === '/api/v1/ocr/' ? { enabled: true, test_only: false, languages: ['eng'] } : { pages: 1, page: 1, png: 'iVBORw0KGgo=' },
  ), { status: 200 })));
  render(<OcrTool />);
  expect(await screen.findByText('file1.pdf')).toBeTruthy();
});
