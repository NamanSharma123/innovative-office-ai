/**
 * Exact formula builder. The service assembles the formula from the choices below by fixed rules and, if sample rows
 * are pasted, calculates the result itself. No model is involved, and the screen says so.
 */
import { useRef, useState, useSyncExternalStore } from 'react';

import { ApiError, apiPost, isFormulaResult, type FormulaResult } from '../lib/api';

const FUNCTIONS: [string, string][] = [
  ['sum', 'Add up'], ['average', 'Average'], ['count', 'Count'], ['min', 'Smallest'], ['max', 'Largest'],
  ['counta', 'Count filled cells'], ['share', 'Share of the total'],
];
export const DESCRIPTIONS: Record<string, string> = {
  sum: 'SUM · जोड़ें', average: 'AVERAGE · औसत', count: 'COUNT · संख्याओं की गिनती',
  counta: 'COUNTA · भरे हुए सेल की गिनती', min: 'MIN · सबसे छोटा मान',
  max: 'MAX · सबसे बड़ा मान', share: 'SUMIF / SUM · कुल का हिस्सा',
};
const RANGE = /^([A-Z]{1,3})([0-9]{1,7}):\1([0-9]{1,7})$/;
const RANGE_ERROR = 'Write the range in one column, such as B2:B50.';
const SEPARATORS: [string, string][] = [[',', 'Comma (English settings)'], [';', 'Semicolon (decimal-comma settings)']];
const OPERATORS: [string, string][] = [
  ['=', 'is'], ['<>', 'is not'], ['>', 'is greater than'], ['>=', 'is at least'], ['<', 'is less than'], ['<=', 'is at most'],
];
const ERRORS: Record<string, string> = {
  bad_column: 'Use column letters such as B or AC.',
  bad_rows: 'The first row must be at least 1 and not after the last row.',
  bad_value: 'The text to match must be 1 to 100 characters on one line.',
  bad_sample: 'The sample rows could not be read. Paste up to 2,000 rows copied from the sheet.',
  bad_separator: 'Choose comma or semicolon.',
  share_needs_condition: 'A share needs at least one condition, for example the rows where the status is Paid.',
  too_many_conditions: 'At most three conditions.',
};

interface Rule { column: string; operator: string; value: string }

type Saved = {fn:string;column:string;first:number;last:number;separator:string;formula:string};
// Keep only condition-free ranges during this app session. Never retain example data or match values.
type Library = {recent:Saved[];favorites:Saved[]};
let snapshot:Library = {recent:[],favorites:[]};
const listeners=new Set<()=>void>();
function subscribe(update:()=>void) {
  listeners.add(update);
  return ()=>{listeners.delete(update);};
}
function save(change:Partial<Library>) {
  snapshot={...snapshot,...change};
  listeners.forEach(update=>update());
}
const read=()=>snapshot;
function validColumn(value:string) {
  return /^[A-Z]{1,3}$/.test(value) && (value.length < 3 || value <= 'XFD');
}

export function FormulaBuilder({ onCopy, onInsert, expanded = false, initial = 'sum' }: { expanded?: boolean; initial?: string; onCopy: (text: string) => void; onInsert?: (text: string) => void }) {
  const [fn, setFn] = useState(initial);
  const generation = useRef(0);
  const [pending, setPending] = useState(false);
  const invalidate = () => {
    generation.current++;
    setPending(false);
    setResult(null);
    setMessage('');
  };
  const [column, setColumn] = useState('B');
  const [first, setFirst] = useState(2);
  const [last, setLast] = useState(50);
  // What is being typed in the range box; null shows the range made from the column and row boxes.
  const [range, setRange] = useState<string | null>(null);
  const [separator, setSeparator] = useState(',');
  const [rules, setRules] = useState<Rule[]>([]);
  const [sample, setSample] = useState('');
  const [result, setResult] = useState<FormulaResult | null>(null);
  const [message, setMessage] = useState('');

  const library = useSyncExternalStore(subscribe,read);
  const typeRange = (text: string) => {
    const value = text.toUpperCase();
    setRange(value);
    const parts = RANGE.exec(value);
    if (!parts) return;
    setColumn(parts[1] ?? '');
    setFirst(Number(parts[2]));
    setLast(Number(parts[3]));
  };
  const issue = range !== null && !RANGE.test(range) ? RANGE_ERROR
    : ![column,...rules.map(r=>r.column)].every(validColumn) ? ERRORS.bad_column
    : !Number.isInteger(first) || !Number.isInteger(last) || first < 1 || last < first || last > 1048576
      ? 'Choose whole rows from 1 to 1,048,576 in ascending order.'
    : fn==='share' && !rules.length ? ERRORS.share_needs_condition
    : rules.some(r=>!r.value.trim()) ? ERRORS.bad_value : '';
  function restore(item:Saved) {
    invalidate();
    setFn(item.fn);
    setColumn(item.column);
    setFirst(item.first);
    setLast(item.last);
    setRange(null);
    setSeparator(item.separator);
    setRules([]);
  }
  function favorite(item:Saved) {
    const {favorites}=read();
    const remaining=favorites.filter(f=>f.formula!==item.formula);
    save({favorites:remaining.length===favorites.length ? [item,...remaining] : remaining});
  }
  const build = async () => {
    invalidate();
    const request = generation.current;
    setPending(true);
    try {
      const { data } = await apiPost('/api/v1/formulas/build/', isFormulaResult, {
        body: { function: fn, separator, column, first_row: first, last_row: last, conditions: rules, ...(sample.trim() ? { sample } : {}) },
      });
      if (request !== generation.current) return;
      setResult(data);
      if (expanded && !rules.length) {
        save({recent:[{fn,column,first,last,separator,formula:data.formula},
          ...read().recent.filter(item=>item.formula!==data.formula)].slice(0,8)});
      }
    } catch (error) {
      if (request !== generation.current) return;
      setMessage(error instanceof ApiError ? ERRORS[error.reason ?? ''] ?? 'Check the column letters, rows and conditions.' : 'The request failed.');
    } finally {
      if (request === generation.current) setPending(false);
    }
  };
  const change = (index: number, patch: Partial<Rule>) =>
    setRules((list) => list.map((rule, at) => (at === index ? { ...rule, ...patch } : rule)));

  return (
    <details open={expanded || undefined} className="formula-builder" onChangeCapture={invalidate}>
      <summary>Build a formula exactly (no AI)</summary>
      <p className="status-note">
        Made by fixed rules, so it is always the standard form. Paste a few rows from your sheet to see what it gives.
      </p>
      <p className="mt-2 font-semibold">{DESCRIPTIONS[fn]}</p>
      <div className="formula-row">
        <label>Cell range
          <input className="field" value={range ?? `${column}${first}:${column}${last}`} maxLength={19} spellCheck={false}
            onChange={(event) => typeRange(event.target.value)} />
        </label>
      </div>
      <div className="formula-row">
        <label>Calculate
          <select className="field" value={fn} onChange={(event) => setFn(event.target.value)}>
            {FUNCTIONS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </label>
        <label>of column
          <input className="field" value={column} maxLength={3} onChange={(event) => { setRange(null); setColumn(event.target.value.toUpperCase()); }} />
        </label>
        <label>from row
          <input className="field" type="number" min={1} value={first} onChange={(event) => { setRange(null); setFirst(Number(event.target.value)); }} />
        </label>
        <label>to row
          <input className="field" type="number" min={1} value={last} onChange={(event) => { setRange(null); setLast(Number(event.target.value)); }} />
        </label>
      </div>
      <div className="formula-row">
        <label>Argument separator
          <select className="field" value={separator} onChange={(event) => setSeparator(event.target.value)}>
            {SEPARATORS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </label>
      </div>
      <dl className="status-note formula-help" aria-label="What each part means">
        <dt className="font-semibold">Cell range, column and rows</dt>
        <dd>The cells to {fn === 'share' ? 'total and compare' : 'calculate'}, from the first row to the last in one column.</dd>
        <dt className="font-semibold">Argument separator</dt>
        <dd>The mark your spreadsheet puts between the parts of a formula.</dd>
        <dt className="font-semibold">Condition</dt>
        <dd>{fn === 'share' ? 'Needed here: it picks the rows whose share of the total you want.'
          : 'Optional: only rows that match are used. At most three.'}</dd>
      </dl>
      {rules.map((rule, index) => (
        <div className="formula-row" key={index}>
          <label>Only where column
            <input className="field" value={rule.column} maxLength={3} onChange={(event) => change(index, { column: event.target.value.toUpperCase() })} />
          </label>
          <label>
            <span className="sr-only">Comparison {index + 1}</span>
            <select className="field" value={rule.operator} onChange={(event) => change(index, { operator: event.target.value })}>
              {OPERATORS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select>
          </label>
          <label>
            <span className="sr-only">Value {index + 1}</span>
            <input className="field" value={rule.value} maxLength={100} placeholder="Pending, or 1000" onChange={(event) => change(index, { value: event.target.value })} />
          </label>
          <button type="button" className="button-quiet" onClick={() => { invalidate(); setRules((list) => list.filter((_, at) => at !== index)); }}>
            Remove condition
          </button>
        </div>
      ))}
      <div className="formula-row">
        {rules.length < 3 && (
          <button type="button" className="button-quiet" onClick={() => { invalidate(); setRules((list) => [...list, { column: 'C', operator: '=', value: '' }]); }}>
            Add a condition
          </button>
        )}
      </div>
      <label className="formula-sample">Sample rows copied from the sheet (optional, the first row is row {first})
        <textarea className="field" rows={4} value={sample} onChange={(event) => setSample(event.target.value)} />
      </label>
      <button type="button" className="button" disabled={pending || !!issue} onClick={() => void build()}>{pending ? 'Building…' : 'Build formula'}</button>
      <p role="status" className="status-note">{issue || message}</p>
      {result && (
        <div className="formula-result">
          <p><code>{result.formula}</code></p>
          <p>{result.explanation}</p>
          {result.result !== null && <p>On your {result.sample_rows} sample rows it gives <strong>{result.result}</strong>.</p>}
          {result.result === null && sample.trim() && <p>No sample row qualifies, so there is nothing to calculate.</p>}
          <button type="button" className="button-quiet" onClick={() => onCopy(result.formula)}>Copy formula</button>
          {onInsert && <button type="button" className="button-quiet" onClick={() => onInsert(result.formula)}>Insert into active cell</button>}
        </div>
      )}
      {expanded && (library.recent.length>0 || library.favorites.length>0) && (
        <section className="mt-3 border-t pt-2" aria-label="Session formulas">
          <p className="status-note">This session only. Ranges without conditions are remembered. Reusing a range keeps the current sample.</p>
          {(['favorites','recent'] as const).map(group=>library[group].length>0 && <div key={group}>
            <h3 className="mt-2 font-semibold">{group==='recent'?'Recent formulas':'Favorite formulas'}</h3>
            {library[group].map(item=>{
              const marked=library.favorites.some(f=>f.formula===item.formula);
              return <div key={item.formula} className="flex flex-wrap gap-1">
                <button type="button" className="button-quiet" onClick={()=>restore(item)}>Reuse {item.formula}</button>
                <button type="button" className="button-quiet" aria-pressed={marked}
                  onClick={()=>favorite(item)}>{marked?'Remove favorite':'Favorite'}</button>
              </div>;
            })}
          </div>)}
          <button type="button" className="button-quiet" onClick={()=>{
            save({recent:[],favorites:[]});
          }}>Clear session formulas</button>
        </section>
      )}
    </details>
  );
}
