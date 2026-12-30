import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, test } from 'vitest';

import { displayCell } from './MacGrid';
import { MacOffice } from './MacOffice';

afterEach(cleanup);

test('local sums only use numeric cells and earlier rows in the current column', () => {
  const rows = ['10', '32', '=SUM(A1:A2)', '001', '=SUM(A1:A4)', '=SUM(B1:B2)', '=SUM(A1:A7)', '=1+1'].map(v => [v]);
  expect(rows.map((_, i) => displayCell(rows, i, 0, new Map()))).toEqual(
    ['10', '32', '42', '001', '84', '=SUM(B1:B2)', '=SUM(A1:A7)', '=1+1']);
});

test('slide edits and undo history survive navigation', () => {
  const editor = render(<MacOffice kind="slides" />);
  fireEvent.change(screen.getByLabelText('Slide title'), { target: { value: 'भारत' } });
  fireEvent.click(screen.getByText('Duplicate'));
  fireEvent.change(screen.getByLabelText('Slide title'), { target: { value: 'Review' } });
  editor.rerender(<MacOffice kind="writer" />);
  fireEvent.change(screen.getByLabelText('Document text'), { target: { value: 'Report' } });
  editor.rerender(<MacOffice kind="slides" />);
  fireEvent.click(screen.getByText('Undo'));
  expect((screen.getByLabelText('Slide title') as HTMLInputElement).value).toBe('भारत');
  fireEvent.click(screen.getByText('Redo'));
  expect((screen.getByLabelText('Slide title') as HTMLInputElement).value).toBe('Review');
  fireEvent.click(screen.getByText('Move up'));
  fireEvent.click(screen.getByLabelText('Slide 2'));
  expect((screen.getByLabelText('Slide title') as HTMLInputElement).value).toBe('भारत');
  fireEvent.click(screen.getByText('Close document'));
  fireEvent.click(screen.getByText('Cancel'));
  expect(screen.getByLabelText('Slide title')).toBeTruthy();
});
