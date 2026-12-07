import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

import { TranslatorTool } from './translate';

const JOB = 'c'.repeat(32);

function serve(directions: string[], differ = false) {
  const sent: { path: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    sent.push({ path, body: init?.body ? JSON.parse(init.body as string) : null });
    const reply = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
    if (path === '/api/v1/translate/') return reply({ directions, max_characters: 5000 });
    if (path === '/api/v1/translate/run/') return reply({ job_id: JOB });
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
