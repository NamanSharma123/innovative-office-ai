import { useRef, useState } from 'react';

import { edit, type Tab } from '../lib/macDrafts';
import { FormulaBuilder } from './formulas';

const letter = (i: number) => String.fromCharCode(65 + i);

// Match the restricted local column sums in mac_documents._cell. Other input stays literal.
export function displayCell(rows: string[][], r: number, c: number, memo: Map<number, number>): string {
  const raw = rows[r]?.[c] ?? '';
  const match = /^=SUM\(([A-Z])([1-9]\d{0,2}):\1([1-9]\d{0,2})\)$/.exec(raw);
  if (!match || match[1] !== letter(c) || Number(match[2]) > Number(match[3]) || Number(match[3]) > r) return raw;
  const key = r * 26 + c;
  if (!memo.has(key)) {
    let sum = 0;
    for (let i = Number(match[2]) - 1; i < Number(match[3]); i++) {
      const value = displayCell(rows, i, c, memo);
      if (memo.has(i * 26 + c) || (value.length <= 15 && /^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(value))) sum += Number(value);
    }
    memo.set(key, sum);
  }
  return String(memo.get(key));
}

export function MacGrid({ tab }: { tab: Tab }) {
  const rows = tab.text.split('\n').map(line => line.split('\t'));
  const [[row, col], select] = useState([0, 0] as [number, number]);
  const [focused, focus] = useState(false);
  const [size, resize] = useState(40);
  const [message, report] = useState('');
  const [builder, toggle] = useState(false);
  const table = useRef<HTMLTableElement>(null);
  const height = Math.max(size, rows.length, row + 1);
  const memo = new Map<number, number>();
  const address = letter(col) + (row + 1);
  function enter(r: number, c: number, value: string) {
    const cells = value.replace(/\r\n?/g, '\n').replace(/\n$/, '').split('\n').map(line => line.split('\t'));
    if (r + cells.length > 500 || cells.some(line => c + line.length > 26 || line.some(cell => cell.length > 2000))) {
      report('Maximum 500 rows, 26 columns and 2,000 characters per cell.');
      return;
    }
    const next = rows.map(line => line.slice());
    cells.forEach((line, i) => line.forEach((cell, j) => { (next[r + i] ??= [])[c + j] = cell; }));
    report('');
    edit(tab, next.map(line => line.join('\t').replace(/\t+$/, '')).join('\n').replace(/\n+$/, ''));
  }
  function move(r: number, c: number) {
    if (r < 0 || r >= 500 || c < 0 || c >= 26) return;
    if (r >= height) resize(r + 1);
    requestAnimationFrame(() => table.current?.rows[r + 1]?.cells[c + 1]?.querySelector('input')?.focus());
  }
  return <div className="mac-grid">
    <div className="mac-fx">
      <strong>{address}</strong><i>ƒx</i>
      <input aria-label="Formula bar" maxLength={2000} value={rows[row]?.[col] ?? ''}
        onChange={e => enter(row, col, e.target.value)} onKeyDown={e => { if (e.key === 'Enter') move(row + 1, col); }} />
      <button className="tool" disabled={!row} onClick={() => enter(row, col, '=SUM(' + letter(col) + '1:' + letter(col) + row + ')')}>Σ AutoSum</button>
      <button className="tool" aria-expanded={builder} onClick={() => toggle(!builder)}>Formula Builder</button>
    </div>
    {message && <p role="status">{message}</p>}
    {builder && <div className="mac-builder"><FormulaBuilder onCopy={value => {
      if (!navigator.clipboard) return report('Select the formula and press ⌘C.');
      void navigator.clipboard.writeText(value).then(() => report('Copied'), () => report('Select the formula and press ⌘C.'));
    }} /></div>}
    <div className="mac-cells">
      <table ref={table}><thead><tr><th />{Array.from({ length: 26 }, (_, c) =>
        <th key={c} data-active={c === col}>{letter(c)}</th>)}</tr></thead>
        <tbody>{Array.from({ length: height }, (_, r) => <tr key={r}>
          <th data-active={r === row}>{r + 1}</th>
          {Array.from({ length: 26 }, (_, c) => {
            const active = r === row && c === col;
            return <td key={c} data-active={active}><input aria-label={letter(c) + (r + 1)} maxLength={2000}
              value={active && focused ? rows[r]?.[c] ?? '' : displayCell(rows, r, c, memo)}
              onFocus={() => { select([r, c]); focus(true); }} onBlur={() => focus(false)}
              onChange={e => enter(r, c, e.target.value)}
              onPaste={e => { e.preventDefault(); enter(r, c, e.clipboardData.getData('text/plain')); }}
              onKeyDown={e => {
                if (e.nativeEvent.isComposing) return;
                if (['Enter', 'ArrowUp', 'ArrowDown'].includes(e.key)) {
                  e.preventDefault();
                  move(r + (e.key === 'ArrowUp' || e.shiftKey ? -1 : 1), c);
                }
              }} /></td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
    <div className="mac-sheet-foot"><strong>Sheet1</strong>
      <button className="tool" disabled={height >= 500} onClick={() => resize(Math.min(500, height + 20))}>+ Rows</button>
      <span>SUM supports preceding rows in this column. Other formulas stay text.</span></div>
  </div>;
}
