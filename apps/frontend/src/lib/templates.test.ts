import { expect, test } from 'vitest';

import { TEMPLATES, fill } from './templates';

test('empty fields leave no empty headings, and every template names its document', () => {
  for (const template of TEMPLATES) {
    const first = template.fields[0]?.key ?? '';
    const { title, body } = fill(template, { [first]: '  A1  ' });
    expect(title).toContain('A1');
    expect(body).toBe('');
  }
});

test('a letter keeps the order of its parts', () => {
  const letter = TEMPLATES[0];
  expect(fill(letter, { subject: 'S', greeting: 'Dear A,', message: 'Hello', from: 'B' }).body)
    .toBe('Dear A,\n\nHello\n\nYours sincerely,\n\nB');
});
