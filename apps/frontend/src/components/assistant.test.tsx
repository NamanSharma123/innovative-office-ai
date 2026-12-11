import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

import { requestTask } from '../lib/assistantTasks';
import { AssistantTool } from './assistant';
import { Markdown } from './markdown';

const JOB = 'c'.repeat(32);
const CONVERSATION = 'd'.repeat(32);
const STATE = {
  problem: null, model: 'Test model', model_licence: 'x', runtime: 'x', available_memory_bytes: 1_000_000_000,
  total_memory_bytes: 8_000_000_000, recommended_memory_bytes: 2_500_000_000, threads: 4, busy: false,
  max_characters: 8000, mode: 'balanced',
  models: [
    { id: 'standard', name: 'Qwen3.5-2B (Q4_K_M)', short_name: 'Standard', licence: 'Apache-2.0', status: 'ready',
      tasks: ['chat', 'write', 'summarize', 'ask'], limits: 'Drafts can be wrong.', need_bytes: 1_900_000_000, manifest: 'untrusted' },
    { id: 'lite', name: 'Qwen3.5-0.8B (Q4_K_M)', short_name: 'Lite', licence: 'Apache-2.0', status: 'missing',
      tasks: ['ask', 'summarize'], limits: 'Summarises and answers questions about a document only.', need_bytes: 1_000_000_000, manifest: 'unsigned' },
  ],
};

function serve(options: {
  problem?: string; jobState?: string; errorCode?: string; answer?: string; lite?: boolean; substituted?: boolean;
} = {}) {
  const { problem, jobState = 'succeeded', errorCode = '', answer = '## Notice\n\n- Closed on **Sunday**' } = options;
  const state = options.lite
    ? { ...STATE, models: STATE.models.map((model) => (model.id === 'lite' ? { ...model, status: 'ready' } : model)) }
    : STATE;
  const sent: { path: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    sent.push({ path, body: init?.body ? JSON.parse(init.body as string) : null });
    const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (path === '/api/v1/assistant/') return reply({ ...state, problem: problem ?? null });
    if (path === '/api/v1/assistant/conversations/') return reply([]);
    if (path === '/api/v1/assistant/run/') return reply({ job_id: JOB, conversation: CONVERSATION }, 202);
    if (path === `/api/v1/assistant/output/${JOB}/`) {
      return answer
        ? reply({ state: 'done', text: answer, conversation: CONVERSATION, document_shortened: false, first_text_ms: 1, total_ms: 2, saved: true,
          model: options.substituted ? 'lite' : 'standard', model_name: options.substituted ? 'Qwen3.5-0.8B (Q4_K_M)' : 'Qwen3.5-2B (Q4_K_M)',
          routing: options.substituted ? 'low_memory' : 'best_fit', substituted: !!options.substituted })
        : reply({ code: 'not_found', message: 'x', reason: 'result_gone' }, 404);
    }
    return reply({
      id: JOB, kind: 'assistant_answer', state: jobState, cancel_requested: false, progress: 0, error_code: errorCode,
      created_at: '2026-12-08T00:00:00Z', started_at: null, finished_at: null,
    });
  }));
  return sent;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('without the add-on there is no way to ask the model, but the exact formula builder is there', async () => {
  serve({ problem: 'model_missing' });
  render(<AssistantTool connected />);
  expect(await screen.findByText(/The assistant add-on is not installed/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Send' })).toBeNull();
  expect(screen.getByText('Build a formula exactly (no AI)')).toBeTruthy();
});

test('sends the chosen task and language and shows the answer the service wrote, as formatted text', async () => {
  const sent = serve();
  const user = userEvent.setup();
  render(<AssistantTool connected />);
  await user.type(await screen.findByRole('textbox'), 'Office closed on Sunday');
  await user.selectOptions(screen.getByRole('combobox', { name: /Answer in/ }), 'hi');
  await user.keyboard('{Tab}');
  await user.click(screen.getByRole('button', { name: 'Send' }));
  expect(await screen.findByRole('heading', { name: 'Notice' })).toBeTruthy();
  expect(screen.getByText('Sunday').tagName).toBe('STRONG');
  expect(sent.find((item) => item.path === '/api/v1/assistant/run/')?.body).toEqual(
    { task: 'write', language: 'hi', text: 'Office closed on Sunday' });
  for (const name of ['Copy', 'Save as Word', 'Save as text', 'Regenerate']) {
    expect(screen.getByRole('button', { name })).toBeTruthy();
  }
});

test('a failure is explained and the typed words are given back', async () => {
  serve({ jobState: 'failed', errorCode: 'out_of_memory', answer: '' });
  const user = userEvent.setup();
  render(<AssistantTool connected />);
  const box = (await screen.findByRole('textbox')) as HTMLTextAreaElement;
  await user.type(box, 'draft this{Enter}');
  expect(await screen.findByText(/not enough free memory/)).toBeTruthy();
  await waitFor(() => expect(box.value).toBe('draft this'));
});

test('another screen can choose the task, and a question about a document needs one', async () => {
  serve();
  requestTask('ask');
  const user = userEvent.setup();
  render(<AssistantTool connected />);
  await user.type(await screen.findByRole('textbox'), 'what is due?');
  expect((screen.getByRole('radio', { name: 'Ask a document' }) as HTMLInputElement).checked).toBe(true);
  expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).disabled).toBe(true);
});

test('an answer is never treated as HTML or as a link', () => {
  const { container } = render(<Markdown text={'<img src=x onerror=alert(1)> [open](http://example.test) <script>x</script>'} />);
  expect(container.querySelector('img, script, a')).toBeNull();
  expect(container.textContent).toContain('<img src=x onerror=alert(1)>');
});

test('says which mode memory allows, and sends a mode only when one was chosen', async () => {
  const sent = serve();
  const user = userEvent.setup();
  render(<AssistantTool connected />);
  expect(await screen.findByText(/Memory is limited, so answers use balanced mode/)).toBeTruthy();
  await user.type(screen.getByRole('textbox'), 'Notice');
  await user.click(screen.getByRole('button', { name: 'Send' }));
  await screen.findByRole('heading', { name: 'Notice' });
  expect((sent.find((item) => item.path === '/api/v1/assistant/run/')?.body as Record<string, unknown>)).not.toHaveProperty('mode');
  await user.type(screen.getByRole('textbox'), 'Again');
  await user.selectOptions(screen.getByRole('combobox', { name: /Speed/ }), 'compact');
  await user.click(screen.getByRole('button', { name: 'Send' }));
  await waitFor(() => expect(sent.filter((item) => item.path === '/api/v1/assistant/run/')).toHaveLength(2));
  expect(sent.filter((item) => item.path === '/api/v1/assistant/run/')[1]?.body).toMatchObject({ mode: 'compact' });
});

test('the formula builder shows the exact formula and the result it calculated, without the model', async () => {
  const sent: unknown[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (path === '/api/v1/assistant/') return reply(STATE);
    if (path === '/api/v1/assistant/conversations/') return reply([]);
    if (path === '/api/v1/formulas/build/') {
      sent.push(JSON.parse(init?.body as string));
      return reply({ formula: '=SUMIF(C2:C50,"Pending",B2:B50)', explanation: 'This adds up the values.', result: '6600', sample_rows: 5 });
    }
    return reply({});
  }));
  const user = userEvent.setup();
  render(<AssistantTool connected />);
  await user.click(await screen.findByRole('radio', { name: 'Formula' }));
  await user.click(screen.getByText('Build a formula exactly (no AI)'));
  await user.click(screen.getByRole('button', { name: 'Add a condition' }));
  await user.type(screen.getByPlaceholderText('Pending, or 1000'), 'Pending');
  await user.selectOptions(screen.getByRole('combobox', { name: 'Calculate' }), 'share');
  await user.selectOptions(screen.getByRole('combobox', { name: 'Argument separator' }), ';');
  await user.click(screen.getByRole('button', { name: 'Build formula' }));
  expect((await screen.findByText('=SUMIF(C2:C50,"Pending",B2:B50)')).tagName).toBe('CODE');
  expect(screen.getByText('6600')).toBeTruthy();
  expect(sent[0]).toMatchObject({ function: 'share', separator: ';', column: 'B', first_row: 2, last_row: 50,
    conditions: [{ column: 'C', operator: '=', value: 'Pending' }] });
});

test('the model is Auto unless chosen, an uninstalled model cannot be chosen, and the Lite limits are shown', async () => {
  const sent = serve({ lite: true });
  const user = userEvent.setup();
  render(<AssistantTool connected />);
  const choice = await screen.findByRole('combobox', { name: /Model/ });
  await user.type(screen.getByRole('textbox'), 'Notice');
  await user.click(screen.getByRole('button', { name: 'Send' }));
  await screen.findByRole('heading', { name: 'Notice' });
  expect(sent.find((item) => item.path === '/api/v1/assistant/run/')?.body).not.toHaveProperty('model');
  await user.selectOptions(choice, 'lite');
  expect(screen.getByText(/Summarises and answers questions about a document only/)).toBeTruthy();
  await user.type(screen.getByRole('textbox'), 'Again');
  await user.click(screen.getByRole('button', { name: 'Send' }));
  await waitFor(() => expect(sent.filter((item) => item.path === '/api/v1/assistant/run/')).toHaveLength(2));
  expect(sent.filter((item) => item.path === '/api/v1/assistant/run/')[1]?.body).toMatchObject({ model: 'lite' });
});

test('a model that is not installed is listed but cannot be chosen', async () => {
  serve();
  render(<AssistantTool connected />);
  const lite = (await screen.findByRole('option', { name: /Lite \(not installed\)/ })) as HTMLOptionElement;
  expect(lite.disabled).toBe(true);
  expect((screen.getByRole('option', { name: 'Standard' }) as HTMLOptionElement).disabled).toBe(false);
});

test('when the weaker model answers because of memory, the screen says so', async () => {
  serve({ lite: true, substituted: true });
  const user = userEvent.setup();
  render(<AssistantTool connected />);
  await user.type(await screen.findByRole('textbox'), 'Notice');
  await user.click(screen.getByRole('button', { name: 'Send' }));
  await screen.findByRole('heading', { name: 'Notice' });
  expect(await screen.findByText(/Answered by Qwen3.5-0.8B \(Q4_K_M\)\./)).toBeTruthy();
  expect(screen.getByText(/this weaker model answered: check it/)).toBeTruthy();
});
