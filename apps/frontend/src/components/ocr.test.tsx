import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

import { OcrTool } from './ocr';

const JOB = 'b'.repeat(32);

function serve(enabled: boolean, name = 'page.png', retry = false) {
  const sent: { path: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    sent.push({ path, body: init?.body ? JSON.parse(init.body as string) : null });
    const reply = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
    if (path === '/api/v1/ocr/') return reply({ enabled, test_only: false, languages: ['eng', 'hin', 'hin+eng'] });
    if (path === '/api/v1/ocr/pick/') return reply({ selected: true, document: { id: 'id1', name } });
    if (path === '/api/v1/ocr/look/') {
      if (retry && sent.filter(item=>item.path===path).length===1) throw new Error('Temporary failure');
      const page = (sent.at(-1)?.body as {page:number}).page;
      return reply({ pages: retry ? 10 : 1, page, png: 'iVBORw0KGgo=' });
    }
    if (path === '/api/v1/ocr/run/') return reply({ job_id: JOB });
    if (path === `/api/v1/ocr/result/${JOB}/`) return reply({ text: 'a\tb', truncated: false, pages: 1 });
    if (path === '/api/v1/ocr/save/') return reply({ saved: true, name: 'out.xlsx' });
    return reply({
      id: JOB, kind: 'ocr_task', state: 'succeeded', cancel_requested: false, progress: 100, error_code: '',
      created_at: '2026-12-05T00:00:00Z', started_at: null, finished_at: null, measures: { pages: 1 },
    });
  }));
  return sent;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('a build that does not accept files offers no controls', async () => {
  serve(false);
  render(<OcrTool />);
  expect(await screen.findByText('Reading text from pictures is switched off')).toBeTruthy();
  expect(screen.queryAllByRole('button')).toHaveLength(0);
});

test('the text can be edited and the edited text is what gets saved', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<OcrTool />);
  await user.click(await screen.findByRole('button', { name: 'Choose a picture' }));
  await user.click(await screen.findByRole('button', { name: 'Read text' }));
  const box = await screen.findByRole('textbox');
  await user.type(box, ' c');
  await user.click(screen.getByRole('button', { name: 'Save as Excel' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Saved out.xlsx.'));
  expect(sent.find((item) => item.path === '/api/v1/ocr/run/')?.body)
    .toEqual({ document: 'id1', language: 'hin+eng', columns: false });
  expect(sent.find((item) => item.path === '/api/v1/ocr/save/')?.body).toEqual({ format: 'xlsx', text: 'a\tb c' });
});

test('a scanned PDF can be read for chosen pages only; a picture offers no page list', async () => {
  const sent = serve(true, 'scan.pdf');
  const user = userEvent.setup();
  render(<OcrTool />);
  await user.click(await screen.findByRole('button', { name: 'Choose a scanned PDF' }));
  await user.type(await screen.findByLabelText('Pages to read'), '2-3');
  await user.click(await screen.findByRole('button', { name: 'Read text' }));
  await screen.findByRole('textbox', {name:'Recognised text'});
  expect(sent.find((item) => item.path === '/api/v1/ocr/run/')?.body)
    .toEqual({ document: 'id1', language: 'hin+eng', columns: false, pages: '2-3' });
  cleanup();
  serve(true, 'page.png');
  render(<OcrTool />);
  await user.click(await screen.findByRole('button', { name: 'Choose a picture' }));
  await screen.findByRole('button', { name: 'Read text' });
  expect(screen.queryByLabelText('Pages to read')).toBeNull();
});

test('restore OCR output after an edit without another worker job', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<OcrTool />);
  await user.click(await screen.findByRole('button', { name:'Choose a picture' }));
  await user.click(await screen.findByRole('button', { name:'Read text' }));
  const output = await screen.findByRole('textbox') as HTMLTextAreaElement;
  await user.clear(output);
  await user.click(screen.getByRole('button', {name:'Restore recognised text'}));
  expect(output.value).toBe('a\tb');
  expect(sent.filter(item=>item.path.endsWith('/run/'))).toHaveLength(1);
});

test('retry and jump through a scanned PDF without reopening it', async()=>{
  const sent = serve(true, 'scan.pdf', true);
  const user = userEvent.setup();
  render(<OcrTool/>);
  await user.click(await screen.findByRole('button', {name:'Choose a scanned PDF'}));
  await user.click(await screen.findByText('Retry preview'));
  const input = await screen.findByLabelText('Scan page');
  await user.clear(input);
  await user.type(input,'8');
  await user.click(screen.getByText('Go'));
  expect(await screen.findByAltText('Preview of scan.pdf, page 8')).toBeTruthy();
  expect(sent.filter(item=>item.path.endsWith('/pick/'))).toHaveLength(1);
});
