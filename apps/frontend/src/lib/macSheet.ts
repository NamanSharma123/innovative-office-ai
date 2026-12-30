// Restricted typed-draft formulas. Keep the allowlist and range rules in sync with engine/mac_documents.py.
// No general formula evaluation, external references, macros, arbitrary expressions or forward references.
type DraftError = '#DIV/0!' | '#NUM!';
export type DraftResult = number | DraftError;
type Aggregate = {
  fn: 'SUM' | 'AVERAGE' | 'COUNT' | 'COUNTA' | 'MIN' | 'MAX';
  first: number;
  last: number;
};

const letter = (i: number) => String.fromCharCode(65 + i);

export function draftAggregate(value: string, row: number, column: number): Aggregate | null {
  const match = /^=(SUM|AVERAGE|COUNT|COUNTA|MIN|MAX)\(([A-Z])([1-9]\d{0,2}):\2([1-9]\d{0,2})\)$/.exec(value);
  if (!match || match[0] !== value || match[2] !== letter(column)) return null;
  const first = Number(match[3]);
  const last = Number(match[4]);
  if (first > last || last > row) return null; // strictly earlier rows, no cycles
  return { fn: match[1] as Aggregate['fn'], first, last };
}

export function displayCell(rows: string[][], r: number, c: number, memo: Map<number, DraftResult>): string {
  const raw = rows[r]?.[c] ?? '';
  const spec = draftAggregate(raw, r, c);
  if (!spec) return raw;
  const key = r * 26 + c;
  if (memo.has(key)) return String(memo.get(key));
  const numbers: number[] = [];
  let filled = 0;
  let error: DraftError | null = null;
  for (let i = spec.first - 1; i < spec.last; i++) {
    const original = rows[i]?.[c] ?? '';
    const value = displayCell(rows, i, c, memo);
    const calculated = memo.get(i * 26 + c);
    if (original !== '') filled++;
    if (typeof calculated === 'number') numbers.push(calculated);
    else if (calculated !== undefined) error ??= calculated;
    else if (value.length <= 15 && /^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(value)) numbers.push(Number(value));
  }
  let result: DraftResult;
  const sum = numbers.reduce((total, value) => total + value, 0);
  switch (spec.fn) {
    case 'COUNT': result = numbers.length; break;
    case 'COUNTA': result = filled; break;
    case 'SUM': result = error ?? sum; break;
    case 'AVERAGE': result = error ?? (numbers.length ? sum / numbers.length : '#DIV/0!'); break;
    case 'MIN': result = error ?? (numbers.length ? Math.min(...numbers) : 0); break;
    case 'MAX': result = error ?? (numbers.length ? Math.max(...numbers) : 0); break;
  }
  if (typeof result === 'number' && !Number.isFinite(result)) result = '#NUM!';
  memo.set(key, result);
  return String(result);
}
