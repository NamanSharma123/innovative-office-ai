import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

import { TranslatorTool, writtenIn } from './translate';

const JOB = 'c'.repeat(32);

function serve(directions: string[], differ = false, limit = 5000) {
  const sent: { path: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    sent.push({ path, body: init?.body ? JSON.parse(init.body as string) : null });
    const reply = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
    if (path === '/api/v1/translate/') return reply({ directions, max_characters: limit });
    if (path === '/api/v1/translate/run/') return reply({ job_id: JOB });
    if (path === '/api/v1/translate/save/') return reply({ saved: true, name: 'out.docx' });
    if (path === `/api/v1/translate/result/${JOB}/`) return reply({ text: 'अनुवाद', numbers_differ: differ });
    return reply({
      id: JOB, kind: 'translate_task', state: 'succeeded', cancel_requested: false, progress: 100, error_code: '',
      created_at: '2026-12-07T00:00:00Z', started_at: null, finished_at: null,
    });
  }));
  return sent;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('without the add-on there is no text box and no button', async () => {
  serve([]);
  render(<TranslatorTool />);
  expect(await screen.findByText('Translation files are not installed')).toBeTruthy();
  expect(screen.queryAllByRole('textbox')).toHaveLength(0);
  expect(screen.queryAllByRole('button')).toHaveLength(0);
});

test('shows what the service returned, with the direction sent, and warns when numbers differ', async () => {
  const sent = serve(['en-hi', 'hi-en'], true);
  const user = userEvent.setup();
  render(<TranslatorTool />);
  await user.click(await screen.findByRole('radio', { name: 'Hindi to English' }));
  await user.type(screen.getByRole('textbox', { name: 'Hindi text' }), 'शब्द');
  await user.click(screen.getByRole('button', { name: 'Translate' }));
  const output = screen.getByRole('textbox', { name: 'English translation' }) as HTMLTextAreaElement;
  await waitFor(() => expect(output.value).toBe('अनुवाद'));
  expect(screen.getByRole('alert').textContent).toContain('numbers do not match');
  expect(sent.find((item) => item.path === '/api/v1/translate/run/')?.body).toEqual({ direction: 'hi-en', text: 'शब्द' });
});

test('swap moves the translation into the source box for the other direction; clear empties both; save sends the edited text', async () => {
  const sent = serve(['en-hi', 'hi-en']);
  const user = userEvent.setup();
  render(<TranslatorTool />);
  await user.type(await screen.findByRole('textbox', { name: 'English text' }), 'word');
  await user.click(screen.getByRole('button', { name: 'Translate' }));
  const output = screen.getByRole('textbox', { name: 'Hindi translation' }) as HTMLTextAreaElement;
  await waitFor(() => expect(output.value).toBe('अनुवाद'));
  await user.click(screen.getByRole('button', { name: 'Save as Word' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Saved out.docx.'));
  expect(sent.find((item) => item.path === '/api/v1/translate/save/')?.body).toEqual({ format: 'docx', text: 'अनुवाद' });

  await user.click(screen.getByRole('button', { name: 'Swap languages' }));
  expect((screen.getByRole('textbox', { name: 'Hindi text' }) as HTMLTextAreaElement).value).toBe('अनुवाद');
  expect((screen.getByRole('radio', { name: 'Hindi to English' }) as HTMLInputElement).checked).toBe(true);
  await user.click(screen.getByRole('button', { name: 'Clear' }));
  expect((screen.getByRole('textbox', { name: 'Hindi text' }) as HTMLTextAreaElement).value).toBe('');
  expect((screen.getByRole('button', { name: 'Save as text' }) as HTMLButtonElement).disabled).toBe(true);
});

test('manual edits recheck English and Hindi amounts and clear stale save status', async () => {
  serve(['en-hi']);
  const user = userEvent.setup();
  render(<TranslatorTool />);
  await user.type(await screen.findByRole('textbox', {name:'English text'}), 'Total 1,234');
  await user.click(screen.getByRole('button', {name:'Translate'}));
  const output = await screen.findByDisplayValue('अनुवाद');
  await user.type(output, ' १२३');
  expect(screen.getByRole('alert')).toBeTruthy();
  await user.type(output, '४');
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.getByRole('status').textContent).toContain('Edited');
});

test('restore returns the original translation and warning without restarting the job',async()=>{
  const sent=serve(['en-hi'],true);
  const user=userEvent.setup();
  render(<TranslatorTool/>);
  await user.type(await screen.findByLabelText('English text'),'word');
  await user.click(screen.getByText('Translate'));
  await user.type(await screen.findByDisplayValue('अनुवाद'),' changed');
  await user.click(screen.getByText('Restore translation'));
  expect(screen.getByDisplayValue('अनुवाद')).toBeTruthy();
  expect(screen.getByRole('alert').textContent).toContain('numbers');
  expect(sent.filter(req=>req.path.endsWith('/run/'))).toHaveLength(1);
});

test('swap never silently truncates a translation longer than the input limit',async()=>{
  serve(['en-hi','hi-en'],false,4);
  const user=userEvent.setup();
  render(<TranslatorTool/>);
  await user.type(await screen.findByLabelText('English text'),'word');
  await user.click(screen.getByText('Translate'));
  await screen.findByDisplayValue('अनुवाद');
  await user.click(screen.getByText('Swap languages'));
  expect(screen.getByDisplayValue('अनुवाद')).toBeTruthy();
  expect(screen.getByDisplayValue('word')).toBeTruthy();
  expect(screen.getByRole('status').textContent).toContain('input limit');
});

test.each([
  ['Please send the bill today', 'en'], ['कृपया आज बिल भेजें', 'hi'], ['कृपया GST बिल आज ही भेज दीजिए', 'hi'],
  ['Meeting बैठक room कमरा', null], ['1,234', null], ['', null],
])('"%s" is recognised as %s', (value, language) => expect(writtenIn(value)).toBe(language));

test('text in the other language offers the right direction and changes nothing until chosen', async () => {
  serve(['en-hi', 'hi-en']);
  const user = userEvent.setup();
  render(<TranslatorTool />);
  await user.type(await screen.findByLabelText('English text'), 'कृपया बिल भेजें');
  expect(screen.getByRole<HTMLInputElement>('radio', { name: 'English to Hindi' }).checked).toBe(true);
  await user.click(screen.getByRole('button', { name: 'Change to Hindi to English' }));
  expect(screen.getByRole<HTMLInputElement>('radio', { name: 'Hindi to English' }).checked).toBe(true);
  expect(screen.getByLabelText<HTMLTextAreaElement>('Hindi text').value).toBe('कृपया बिल भेजें');
  expect(screen.queryByText(/looks like/)).toBeNull();
});

test('no direction is offered when its files are not installed', async () => {
  serve(['en-hi']);
  const user = userEvent.setup();
  render(<TranslatorTool />);
  await user.type(await screen.findByLabelText('English text'), 'कृपया बिल भेजें');
  expect(screen.queryByText(/looks like/)).toBeNull();
});

test('the source stays beside the translation, and copy takes the edited text', async () => {
  serve(['en-hi']);
  const user = userEvent.setup();
  render(<TranslatorTool />);
  await user.type(await screen.findByLabelText('English text'), 'word');
  await user.click(screen.getByText('Translate'));
  await user.type(await screen.findByDisplayValue('अनुवाद'), ' two');
  expect(screen.getByDisplayValue('word')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Copy translation' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Copied.'));
  expect(await navigator.clipboard.readText()).toBe('अनुवाद two');
});

test('a document is translated beside its text and saved with its job, also as PDF', async () => {
  const sent: { path: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    sent.push({ path, body: init?.body ? JSON.parse(init.body as string) : null });
    const reply = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
    if (path === '/api/v1/translate/') return reply({ directions: ['en-hi'], max_characters: 5000, documents: true, pdf: true });
    if (path === '/api/v1/translate/document/') return reply({ selected: true, job_id: JOB, name: 'notice.docx' });
    if (path === '/api/v1/translate/save/') return reply({ saved: true, name: 'out.pdf' });
    if (path === `/api/v1/translate/result/${JOB}/`) return reply({ text: 'सूचना\nबंद', numbers_differ: false, source: 'Notice\nClosed' });
    return reply({
      id: JOB, kind: 'translate_task', state: 'succeeded', cancel_requested: false, progress: 100, error_code: '',
      created_at: '2026-12-07T00:00:00Z', started_at: null, finished_at: null,
    });
  }));
  const user = userEvent.setup();
  render(<TranslatorTool />);
  await user.click(await screen.findByRole('button', { name: 'Translate a document' }));
  await waitFor(() => expect(screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Hindi translation' }).value).toBe('सूचना\nबंद'));
  expect(screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'English text' }).value).toBe('Notice\nClosed');
  expect(sent.find((item) => item.path === '/api/v1/translate/document/')?.body).toEqual({ direction: 'en-hi' });
  await user.click(screen.getByRole('button', { name: 'Save as PDF' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Saved out.pdf.'));
  expect(sent.find((item) => item.path === '/api/v1/translate/save/')?.body)
    .toEqual({ format: 'pdf', text: 'सूचना\nबंद', job_id: JOB });
});

test('documents and PDF are not offered where the service cannot do them', async () => {
  serve(['en-hi']);
  render(<TranslatorTool />);
  await screen.findByRole('button', { name: 'Translate' });
  expect(screen.queryByRole('button', { name: 'Translate a document' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Save as PDF' })).toBeNull();
});
