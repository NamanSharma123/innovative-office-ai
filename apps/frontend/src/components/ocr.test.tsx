import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

import { OcrTool, summary } from './ocr';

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
    if (path === `/api/v1/ocr/result/${JOB}/`) return reply({ text: 'a\tb', truncated: false, pages: 1, confidence: 82, doubtful: ['b'] });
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

test('a part of the page is marked by dragging or by numbers, and only that part is sent', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<OcrTool />);
  await user.click(await screen.findByRole('button', { name: 'Choose a picture' }));
  const surface = (await screen.findByAltText('Preview of page.png, page 1')).parentElement as HTMLElement;
  surface.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 100 }) as DOMRect;
  const point = (type: string, clientX: number, clientY: number) =>
    fireEvent(surface, new MouseEvent(type, { bubbles: true, clientX, clientY }));
  point('pointerdown', 100, 75);
  point('pointermove', 60, 50);
  point('pointerup', 20, 25);
  expect(['From left %', 'From top %', 'Width %', 'Height %']
    .map((name) => (screen.getByLabelText(name) as HTMLInputElement).value)).toEqual(['10', '25', '40', '50']);
  fireEvent.change(screen.getByLabelText('Width %'), { target: { value: '100' } });
  await user.click(screen.getByRole('button', { name: 'Read text' }));
  await screen.findByRole('textbox', { name: 'Recognised text' });
  const { region } = sent.find((item) => item.path === '/api/v1/ocr/run/')?.body as { region: Record<string, number> };
  expect(region).toEqual({ left: 0.1, top: 0.25, width: 0.9, height: 0.5 });
  await user.click(screen.getByRole('button', { name: 'Read the whole page' }));
  await user.click(screen.getByRole('button', { name: 'Read text' }));
  await waitFor(() => expect(sent.filter((item) => item.path === '/api/v1/ocr/run/')).toHaveLength(2));
  expect(sent.filter((item) => item.path === '/api/v1/ocr/run/')[1]?.body).not.toHaveProperty('region');
});

test('certainty and doubtful words are shown, and the text is copied', async () => {
  serve(true);
  const user = userEvent.setup();
  const write = vi.spyOn(navigator.clipboard, 'writeText');
  render(<OcrTool />);
  await user.click(await screen.findByRole('button', { name: 'Choose a picture' }));
  await user.click(await screen.findByRole('button', { name: 'Read text' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Certainty: 82%.'));
  expect(screen.getByText('Check these words first:').parentElement?.textContent).toContain('b');
  await user.click(screen.getByRole('button', { name: 'Copy text' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Copied.'));
  expect(write).toHaveBeenCalledWith('a\tb');
});

test('several files are read one after another into one text', async () => {
  const sent = serve(true);
  const user = userEvent.setup();
  render(<OcrTool />);
  await user.click(await screen.findByRole('button', { name: 'Choose a picture' }));
  await user.click(await screen.findByRole('button', { name: 'Add another picture' }));
  await user.click(await screen.findByRole('button', { name: 'Read text' }));
  const box = await screen.findByRole('textbox', { name: 'Recognised text' }) as HTMLTextAreaElement;
  expect(box.value).toBe('--- page.png ---\na\tb\n\n--- page.png ---\na\tb');
  expect(screen.getByRole('status').textContent).toContain('Read 2 pages from 2 files.');
  expect(sent.filter((item) => item.path === '/api/v1/ocr/run/')).toHaveLength(2);
  expect(screen.queryByRole('button', { name: 'Save as searchable PDF' })).toBeNull();
});

test('a searchable PDF asks for the place first; one bad file does not hide the others', async () => {
  const sent = serve(true, 'scan.pdf');
  const user = userEvent.setup();
  render(<OcrTool />);
  await user.click(await screen.findByRole('button', { name: 'Choose a scanned PDF' }));
  await user.click(await screen.findByRole('button', { name: 'Save as searchable PDF' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toContain('The searchable PDF was saved.'));
  expect(sent.find((item) => item.path === '/api/v1/ocr/run/')?.body)
    .toEqual({ document: 'id1', language: 'hin+eng', columns: false, searchable: true });
  const good = { text: 'word', pages: 1, truncated: false, confidence: 90, doubtful: [] };
  expect(summary([good], ['b.png: The text could not be read.'], false))
    .toBe('Read 1 page. Certainty: 90%. Check the text before using it. b.png: The text could not be read.');
  expect(summary([{ ...good, text: '', confidence: null }], [], false)).toBe('No text was found.');
});
