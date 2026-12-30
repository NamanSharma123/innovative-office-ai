import { expect, test } from 'vitest';
import { displayCell, draftAggregate } from './macSheet';

test('restricted aggregates handle numbers, text, blanks and nested results', () => {
  const rows = ['10', '20', 'text', '', '001', '=SUM(A1:A5)', '=AVERAGE(A1:A5)',
    '=COUNT(A1:A7)', '=COUNTA(A1:A7)', '=MIN(A1:A7)', '=MAX(A1:A7)'].map(value => [value]);
  expect(rows.slice(5).map((_, i) => displayCell(rows, i + 5, 0, new Map()))).toEqual(
    ['30', '15', '4', '6', '10', '30']);
});

test('division error propagates through arithmetic aggregates but not counts', () => {
  const rows = ['', '=AVERAGE(A1:A1)', '=SUM(A1:A2)', '=COUNT(A1:A3)', '=COUNTA(A1:A3)'].map(value => [value]);
  expect(rows.map((_, i) => displayCell(rows, i, 0, new Map()))).toEqual(['', '#DIV/0!', '#DIV/0!', '0', '2']);
});

test('unsafe, conditional, cyclic and cross-column formulas remain literal', () => {
  for (const value of ['=SUM(B1:B2)', '=AVERAGE(A1:A3)', '=SUM(A2:A1)', '=WEBSERVICE("https://example.invalid")',
    '=MAX(A1:A2)+1', '=SUM(A1:A2)\n', '=SUMIF(A1:A2,"x",A1:A2)']) {
    expect(draftAggregate(value, 2, 0)).toBeNull();
  }
});
