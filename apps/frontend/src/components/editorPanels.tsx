/** Side panels, dialogs and rulers of the three editors. Everything here asks the engine; nothing is kept elsewhere. */
import { useEffect, useState, type ReactNode } from 'react';

import type { Heading, LiveDocument, Misspelt, Reply, Source } from '../lib/macLive';
import { MenuItems, RibbonMenu } from './RibbonMenu';
import { useDialog } from './ribbonParts';
import { computer, linux } from '../lib/device';

const picture = (png: string) => 'data:image/png;base64,' + png;

export function SidePanel({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  return (
    <aside className="ed-panel" aria-label={title}>
      <header><h2>{title}</h2>
        <button type="button" className="tool" aria-label={`Close ${title}`} onClick={close}>×</button></header>
      {children}
    </aside>
  );
}

function Dialog({ title, action, valid = true, run, close, children }: {
  title: string; action: string; valid?: boolean; run: () => void; close: () => void; children: ReactNode;
}) {
  const dialog = useDialog(true);
  return (
    <dialog ref={dialog} className="rb-dialog ed-dialog" aria-label={title} onClose={close}>
      <h2>{title}</h2>
      <form onSubmit={(event) => { event.preventDefault(); if (valid) { run(); close(); } }}>
        {children}
        <div className="rb-dialog-end">
          <button type="button" className="button-quiet" onClick={close}>Cancel</button>
          <button className="button" disabled={!valid}>{action}</button>
        </div>
      </form>
    </dialog>
  );
}

function Choice({ label, options, value, set }: {
  label: string; options: readonly string[]; value: number; set: (index: number) => void;
}) {
  return (
    <label className="ed-field">{label}
      <select value={value} onChange={(event) => set(Number(event.target.value))}>
        {options.map((name, index) => <option key={name + String(index)} value={index}>{name}</option>)}
      </select></label>
  );
}

// ---- Writer ----

export function NavigationPanel({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [headings, setHeadings] = useState<Heading[]>();
  const load = () => void doc.ask('outline').then((reply) =>
    setHeadings((reply?.headings ?? []).filter((item): item is Heading => typeof item !== 'string')));
  useEffect(load, [doc]);
  return (
    <SidePanel title="Navigation" close={close}>
      <button type="button" className="tool" disabled={doc.busy} onClick={load}>Refresh</button>
      {!headings ? <p role="status">Reading the headings…</p> : headings.length === 0
        ? <p>There are no headings yet. Give a line the style Heading 1, and it appears here.</p>
        : <nav aria-label="Headings">{headings.map((item, index) => (
          <button type="button" key={index} className="ed-heading" data-level={Math.min(item.level, 4)}
            onClick={() => doc.send('jump', item.text, item.skip)}>{item.text}</button>
        ))}</nav>}
    </SidePanel>
  );
}

export function SpellingPanel({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [language, setLanguage] = useState('en');
  const [words, setWords] = useState<Misspelt[]>();
  const [ignored, setIgnored] = useState<string[]>([]);
  const [failed, setFailed] = useState(false);
  const load = (name: string) => {
    void doc.ask('spelling', name).then((reply) => { setFailed(!reply); setWords(reply?.words ?? []); });
  };
  useEffect(() => load('en'), [doc]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = (words ?? []).filter((item) => !ignored.includes(item.word));
  const change = (word: string, value: string) => {
    doc.send('replace', `${word}\n${value}`);
    setWords((now) => now?.filter((item) => item.word !== word));
  };
  return (
    <SidePanel title="Spelling" close={close}>
      <label className="ed-field">Language
        <select value={language} disabled={doc.busy} onChange={(event) => { setLanguage(event.target.value); setWords(undefined); load(event.target.value); }}>
          <option value="en">English</option><option value="en_IN">English (India)</option>
          <option value="en_GB">English (UK)</option><option value="hi">हिन्दी</option>
        </select></label>
      {!words ? <p role="status">Checking…</p> : failed ? <p role="alert">The text could not be checked in this language.</p>
        : shown.length === 0 ? <p role="status">No unknown words.</p>
          : <ul>{shown.map((item) => (
            <li key={item.word}>
              <button type="button" className="ed-word" title="Show it in the document" onClick={() => doc.send('jump', item.word, 0)}>
                {item.word}</button>{item.count > 1 && <small> {item.count} times</small>}
              <div>{item.guesses.map((guess) => (
                <button type="button" className="tool" key={guess} disabled={doc.busy} aria-label={`Change ${item.word} to ${guess}`}
                  onClick={() => change(item.word, guess)}>{guess}</button>))}
                <button type="button" className="tool ed-quiet" aria-label={`Ignore ${item.word}`}
                  onClick={() => setIgnored([...ignored, item.word])}>Ignore</button></div>
            </li>))}</ul>}
      <p className="rb-note">Checked on this {computer} with {linux ? 'its installed' : 'the macOS'} dictionary. A change applies everywhere in the document.</p>
    </SidePanel>
  );
}

export const cite = (source: Source) => `(${source.author}, ${source.year})`;
export const reference = (source: Source) =>
  `${source.author} (${source.year}). ${source.title}.${source.publisher ? ` ${source.publisher}.` : ''}`;

export function SourcesPanel({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const empty: Source = { author: '', year: '', title: '', publisher: '' };
  const [draft, setDraft] = useState(empty);
  const list = doc.sources ?? [];
  const valid = draft.author.trim() && draft.title.trim() && /^(\d{4}[a-z]?|n\.d\.)$/.test(draft.year.trim());
  const field = (name: keyof Source, label: string) => (
    <label className="ed-field">{label}<input value={draft[name]} maxLength={160} autoComplete="off"
      onChange={(event) => setDraft({ ...draft, [name]: event.target.value })} /></label>
  );
  const sorted = [...list].sort((a, b) => a.author.localeCompare(b.author) || a.year.localeCompare(b.year));
  return (
    <SidePanel title="Citations" close={close}>
      {list.length > 0 && <>
        <ul>{list.map((source, index) => (
          <li key={index}><strong>{source.author}, {source.year}</strong><br />{source.title}
            <div><button type="button" className="tool" onClick={() => doc.send('text', cite(source))}>Insert citation</button>
              <button type="button" className="tool ed-quiet" aria-label={`Remove ${source.title}`}
                onClick={() => doc.setSources(list.filter((_, other) => other !== index))}>Remove</button></div></li>))}</ul>
        <button type="button" className="button" onClick={() => doc.send('text', `References\n${sorted.map(reference).join('\n')}`)}>
          Insert reference list</button></>}
      <form onSubmit={(event) => {
        event.preventDefault();
        if (!valid) return;
        doc.setSources([...list, { author: draft.author.trim(), year: draft.year.trim(), title: draft.title.trim(), publisher: draft.publisher.trim() }]);
        setDraft(empty);
      }}>
        <h3>New source</h3>
        {field('author', 'Author')}{field('year', 'Year, or n.d.')}{field('title', 'Title')}{field('publisher', 'Publisher or journal')}
        <button className="button-quiet" disabled={!valid || list.length >= 200}>Add source</button>
      </form>
      <p className="rb-note">Author and year style. The sources stay here until the document is closed; the citations are ordinary text.</p>
    </SidePanel>
  );
}

const EQUATIONS = [['Fraction', 'a over b'], ['Square root', 'sqrt{x}'], ['Power', 'x^2'], ['Index', 'x_1'],
  ['Sum', 'sum from{i=1} to{n} x_i'], ['Integral', 'int from{0} to{1} f(x) dx'], ['Not equal', 'a <> b'], ['Pi', '%pi r^2']] as const;

export function EquationDialog({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [text, setText] = useState('');
  const valid = text.trim() !== '' && /^[\x20-\x7e]{1,400}$/.test(text);
  return (
    <Dialog title="Equation" action="Insert" valid={valid} run={() => doc.send('equation', text.trim())} close={close}>
      <div className="ed-chips">{EQUATIONS.map(([name, part]) => (
        <button type="button" className="tool" key={name} onClick={() => setText((now) => `${now}${now && ' '}${part}`)}>{name}</button>))}</div>
      <label className="ed-field">Formula<textarea rows={3} value={text} maxLength={400} spellCheck={false}
        placeholder="x = {-b +- sqrt{b^2 - 4 a c}} over {2 a}" onChange={(event) => setText(event.target.value)} /></label>
      <p className="rb-note">Use English letters. Curly brackets keep parts together; they are not printed.</p>
    </Dialog>
  );
}

export const goodLink = (value: string) =>
  /^(https?:\/\/[^\s@/]+(\/\S*)?|mailto:[^\s@/?]+@[^\s@/?]+)$/.test(value) && /^[\x21-\x7e]+$/.test(value);

export function LinkDialog({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [label, setLabel] = useState('');
  const [target, setTarget] = useState('');
  const full = /^[^\s@:]+@[^\s@]+$/.test(target.trim()) ? `mailto:${target.trim()}` : target.trim();
  return (
    <Dialog title="Link" action="Insert" valid={goodLink(full)} close={close}
      run={() => doc.send('link', `${label.trim() || target.trim()}\n${full}`)}>
      <label className="ed-field">Text to show<input value={label} maxLength={200} onChange={(event) => setLabel(event.target.value)} /></label>
      <label className="ed-field">Web or mail address<input value={target} maxLength={500} placeholder="https://" autoComplete="off"
        onChange={(event) => setTarget(event.target.value)} /></label>
      {target.trim() && !goodLink(full) && <p role="alert">Start a web address with https:// or type a mail address.</p>}
    </Dialog>
  );
}

/** A scale in centimetres along the page, with the place of the cursor. The page comes from the engine. */
export function Ruler({ doc }: { doc: LiveDocument }) {
  const [width = 1, height = 1, offset = 0, , , , x = 0, y = 0] = doc.geometry;
  const CM = 567; // twentieths of a point
  const scale = (length: number, across: boolean) => {
    const page = across ? Math.max(0, (width - 12240) / 2) % 1000 : 0;
    const marks = [];
    for (let at = 0; page + at * CM < length; at++) marks.push(at);
    return <svg className={across ? 'ed-ruler' : 'ed-ruler ed-ruler-side'} aria-hidden="true" preserveAspectRatio="none"
      viewBox={across ? `0 0 ${length} 300` : `0 0 300 ${length}`}>
      {marks.map((at) => {
        const place = page + at * CM;
        return <g key={at}>
          <path d={across ? `M${place} 190V300M${place + CM / 2} 240V300` : `M190 ${place}H300M240 ${place + CM / 2}H300`} />
          {at > 0 && <text x={across ? place : 105} y={across ? 175 : place + 60}>{at}</text>}
        </g>;
      })}
      {across ? <path className="ed-here" d={`M${x - 80} 0H${x + 80}L${x} 130Z`} />
        : <path className="ed-here" d={`M0 ${y - offset - 20}V${y - offset + 220}L130 ${y - offset + 100}Z`} />}
    </svg>;
  };
  return <>{scale(width, true)}{scale(height, false)}</>;
}

// ---- All editors ----

export function PreviewDialog({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const dialog = useDialog(true);
  const [shown, setShown] = useState<Reply>();
  const [failed, setFailed] = useState(false);
  const show = (page: number) => void doc.ask('preview', '', page).then((reply) => {
    if (reply?.png) setShown(reply); else setFailed(true);
  });
  useEffect(() => show(0), [doc]); // eslint-disable-line react-hooks/exhaustive-deps
  const { page = 0, pages = 1, png } = shown ?? {};
  return (
    <dialog ref={dialog} className="ed-preview" aria-label="Print preview" onClose={close}>
      <header>
        <h2>Print preview</h2>
        <button type="button" className="tool" disabled={doc.busy || page === 0} onClick={() => show(page - 1)}>Previous page</button>
        <span aria-live="polite">Page {page + 1} of {pages}</span>
        <button type="button" className="tool" disabled={doc.busy || page + 1 >= pages} onClick={() => show(page + 1)}>Next page</button>
        <button type="button" className="button" disabled={doc.busy} onClick={() => { close(); doc.send('print'); }}>Print</button>
        <button type="button" className="button-quiet" onClick={close}>Close</button>
      </header>
      <div>{png ? <img src={picture(png)} alt={`Page ${page + 1} as it will be printed`} />
        : <p role="status">{failed ? 'The preview could not be made.' : 'Preparing the pages…'}</p>}</div>
    </dialog>
  );
}

// ---- Sheets ----

const RULES = ['Greater than', 'Less than', 'Equal to', 'Text that contains', 'Values that occur twice', 'Colour scale', 'Data bars'];
const isNumber = (value: string) => /^-?\d{1,15}(\.\d{1,10})?$/.test(value.trim());

export function RuleDialog({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [kind, setKind] = useState(0);
  const [value, setValue] = useState('');
  const valid = kind > 3 || (kind < 2 ? isNumber(value) : value.trim() !== '');
  return (
    <Dialog title="Conditional formatting" action="Add rule" valid={valid} close={close}
      run={() => doc.send('rule', kind > 3 ? '' : value.trim(), kind)}>
      <p>Colours the chosen cells, {doc.selection.address ?? 'A1'}, by what they hold.</p>
      <Choice label="Rule" options={RULES} value={kind} set={setKind} />
      {kind < 4 && <label className="ed-field">Value<input value={value} maxLength={60} onChange={(event) => setValue(event.target.value)} /></label>}
    </Dialog>
  );
}

export function ValidationDialog({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [kind, setKind] = useState(1);
  const [list, setList] = useState('');
  const [low, setLow] = useState('');
  const [high, setHigh] = useState('');
  const items = list.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
  const between = kind === 2 ? /^-?\d{1,9}$/ : /^\d{4}-\d{2}-\d{2}$/;
  const valid = kind === 0 || (kind === 1 ? items.length > 0 && items.length <= 40 && items.join(',').length <= 250 && !list.includes('"')
    : between.test(low) && between.test(high));
  return (
    <Dialog title="Data validation" action="Apply" valid={valid} close={close}
      run={() => doc.send('validation', kind === 0 ? '' : kind === 1 ? items.join(',') : `${low},${high}`, kind)}>
      <p>What may be entered in {doc.selection.address ?? 'A1'}.</p>
      <Choice label="Allow" options={['Anything', 'A value from a list', 'A whole number between', 'A date between']} value={kind}
        set={(next) => { setKind(next); setLow(''); setHigh(''); }} />
      {kind === 1 && <label className="ed-field">Choices, separated by commas<textarea rows={3} value={list} maxLength={600}
        placeholder="Yes, No, Maybe" onChange={(event) => setList(event.target.value)} /></label>}
      {kind > 1 && <div className="ed-pair">{([['From', low, setLow], ['To', high, setHigh]] as const).map(([label, value, set]) => (
        <label className="ed-field" key={label}>{label}<input type={kind === 3 ? 'date' : 'text'} inputMode="numeric" value={value}
          onChange={(event) => set(event.target.value)} /></label>))}</div>}
    </Dialog>
  );
}

function useHeadings(doc: LiveDocument) {
  const [names, setNames] = useState<string[]>();
  useEffect(() => {
    void doc.ask('headings').then((reply) => setNames((reply?.headings ?? []).filter((item): item is string => typeof item === 'string')));
  }, [doc]);
  return names;
}
const noTable = 'Click inside a table that has headings in its first row, then try again.';

export function PivotDialog({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const names = useHeadings(doc);
  const [row, setRow] = useState(0);
  const [column, setColumn] = useState(0);
  const [value, setValue] = useState(-1);
  const [total, setTotal] = useState(0);
  const last = value < 0 ? (names?.length ?? 1) - 1 : value;
  const valid = !!names && names.length > 1 && row !== last && column - 1 !== row && column - 1 !== last;
  return (
    <Dialog title="Pivot table" action="Create" valid={valid} close={close} run={() => doc.send('pivot', '', row, column, last, total)}>
      {!names ? <p role="status">Reading the headings…</p> : names.length < 2 ? <p role="alert">{noTable}</p> : <>
        <Choice label="Rows" options={names} value={row} set={setRow} />
        <Choice label="Columns" options={['None', ...names]} value={column} set={setColumn} />
        <Choice label="Values" options={names} value={last} set={setValue} />
        <Choice label="Show" options={['Sum', 'Count', 'Average', 'Largest', 'Smallest']} value={total} set={setTotal} />
        {!valid && <p role="alert">Choose a different heading for each part.</p>}
        <p className="rb-note">The summary is placed to the right of the data.</p></>}
    </Dialog>
  );
}

const TESTS = [['equal', 'is'], ['not', 'is not'], ['greater', 'is greater than'], ['less', 'is less than'], ['contains', 'contains'],
  ['begins', 'begins with']] as const;
const letter = (address: string, step: number) => {
  let number = 0;
  for (const char of /^[A-Z]+/.exec(address)?.[0] ?? 'A') number = number * 26 + char.charCodeAt(0) - 64;
  let name = '';
  for (let left = number + step; left > 0; left = Math.floor((left - 1) / 26)) name = String.fromCharCode(65 + (left - 1) % 26) + name;
  return name;
};

export function FilterDialog({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [names, setNames] = useState<string[]>();
  const [first, setFirst] = useState('A1');
  const [rows, setRows] = useState([{ column: 0, test: 0, value: '' }]);
  useEffect(() => {
    void doc.ask('headings').then((reply) => {
      setNames((reply?.headings ?? []).filter((item): item is string => typeof item === 'string'));
      setFirst(doc.selection.address ?? 'A1');
    });
  }, [doc]);
  const change = (index: number, part: Partial<(typeof rows)[number]>) =>
    setRows(rows.map((row, other) => other === index ? { ...row, ...part } : row));
  const valid = !!names?.length && rows.every((row) => row.value.trim() && (![2, 3].includes(row.test) || isNumber(row.value)));
  const text = rows.map((row) => `${letter(first, row.column)}\t${TESTS[row.test]?.[0]}\t${row.value.trim()}`).join('\n');
  return (
    <Dialog title="Advanced filter" action="Show matching rows" valid={valid} close={close} run={() => doc.send('hiderows', text)}>
      {!names ? <p role="status">Reading the headings…</p> : !names.length ? <p role="alert">{noTable}</p> : <>
        <p>A row stays in view when it meets every condition. Choose the whole table first.</p>
        {rows.map((row, index) => <div className="ed-condition" key={index}>
          <Choice label="Column" options={names} value={row.column} set={(column) => change(index, { column })} />
          <Choice label="Condition" options={TESTS.map(([, label]) => label)} value={row.test} set={(test) => change(index, { test })} />
          <label className="ed-field">Value<input value={row.value} maxLength={60} onChange={(event) => change(index, { value: event.target.value })} /></label>
        </div>)}
        <div className="ed-chips">
          <button type="button" className="tool" disabled={rows.length >= 5}
            onClick={() => setRows([...rows, { column: 0, test: 0, value: '' }])}>Add condition</button>
          <button type="button" className="tool" onClick={() => { close(); doc.send('hiderows', ''); }}>Show all rows</button></div></>}
    </Dialog>
  );
}

const KINDS = ['Column', 'Bar', 'Line', 'Pie', 'Area', 'Scatter'];
const TABLE = '\tNorth\tSouth\n2025\t4\t5\n2026\t7\t3';

/** Sheets draws the chosen cells. Slides takes a small table typed or pasted here. */
export function ChartDialog({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const slides = doc.kind === 'slides';
  const [kind, setKind] = useState(0);
  const [look, setLook] = useState(0);
  const [title, setTitle] = useState('');
  const [legend, setLegend] = useState(true);
  const [labels, setLabels] = useState(false);
  const [table, setTable] = useState(TABLE);
  const lines = table.split('\n').filter((line) => line.trim());
  const valid = !slides || (lines.length > 1 && /[\t,]/.test(lines[0] ?? ''));
  return (
    <Dialog title="Chart" action="Insert" valid={valid} close={close}
      run={() => doc.send('chartof', slides ? `${title.trim()}\n${table}` : title.trim(), kind, look, (legend ? 1 : 0) + (labels ? 2 : 0))}>
      {!slides && <p>From {doc.selection.address ?? 'A1'}. The first row and column can hold the names.</p>}
      <div className="ed-pair"><Choice label="Type" options={KINDS} value={kind} set={setKind} />
        <Choice label="Colours" options={['Office', 'Blue', 'Garden', 'Grey']} value={look} set={setLook} /></div>
      <label className="ed-field">Title<input value={title} maxLength={80} onChange={(event) => setTitle(event.target.value)} /></label>
      <label className="ed-check"><input type="checkbox" checked={legend} onChange={(event) => setLegend(event.target.checked)} />Legend</label>
      <label className="ed-check"><input type="checkbox" checked={labels} onChange={(event) => setLabels(event.target.checked)} />Values on the chart</label>
      {slides && <label className="ed-field">Data, as copied from a sheet<textarea rows={5} value={table} maxLength={5000} spellCheck={false}
        onChange={(event) => setTable(event.target.value)} /></label>}
    </Dialog>
  );
}

/** Jumps to a cell or range. Also shows which cells are chosen. */
export function NameBox({ doc, address }: { doc: LiveDocument; address: string }) {
  const [value, setValue] = useState<string>();
  const shown = doc.selection.address ?? address;
  return (
    <input className="ed-name-box" aria-label="Name box" title="Type a cell or range, such as B12 or A1:C9, then press Enter"
      value={value ?? shown} maxLength={21} spellCheck={false}
      onFocus={(event) => event.currentTarget.select()} onChange={(event) => setValue(event.target.value.toUpperCase())}
      onBlur={() => setValue(undefined)} onKeyDown={(event) => {
        if (event.key === 'Enter' && value && /^\$?[A-Z]{1,3}\$?\d{1,7}(:\$?[A-Z]{1,3}\$?\d{1,7})?$/.test(value)) doc.send('goto', value);
        if (['Enter', 'Escape'].includes(event.key)) {
          setValue(undefined);
          document.querySelector<HTMLTextAreaElement>('.lok-input')?.focus({ preventScroll: true });
        }
      }} />
  );
}

export function PickFromList({ doc }: { doc: LiveDocument }) {
  return <RibbonMenu op="bullets" label="Pick from list" mode="big">{(close) => <PickItems doc={doc} close={close} />}</RibbonMenu>;
}
function PickItems({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [choices, setChoices] = useState<string[]>();
  useEffect(() => {
    void doc.ask('choices').then((reply) => setChoices(reply?.choices ?? []));
  }, [doc]);
  if (!choices) return <p className="rb-note" role="status">Reading the list…</p>;
  if (!choices.length) return <p className="rb-note">This cell has no list. Add one with Data validation.</p>;
  return <MenuItems close={close} items={choices.map((item) => [item, () => doc.send('text', item)] as const)} />;
}

/** Another part of the same worksheet, under the main view. It follows every change. */
export function SplitPane({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [row, setRow] = useState(0);
  const [column, setColumn] = useState(0);
  const [reply, setReply] = useState<Reply>();
  const main = doc.png;
  useEffect(() => {
    const timer = window.setTimeout(() => void doc.ask('peek', '', row, column).then((next) => { if (next) setReply(next); }), 250);
    return () => window.clearTimeout(timer);
  }, [doc, main, row, column]);
  const rows = (reply?.headers?.rows ?? []).filter(([name]) => name !== '0');
  const columns = reply?.headers?.columns ?? [];
  return (
    <section className="ed-split" aria-label="Second view">
      <header><strong>Second view</strong>
        <button type="button" className="tool" disabled={!row} onClick={() => setRow(row - 1)}>Up</button>
        <button type="button" className="tool" disabled={row >= 399} onClick={() => setRow(row + 1)}>Down</button>
        <button type="button" className="tool" disabled={!column} onClick={() => setColumn(column - 1)}>Left</button>
        <button type="button" className="tool" disabled={column >= 59} onClick={() => setColumn(column + 1)}>Right</button>
        {rows.length > 0 && <span>From row {rows[0]?.[0]}, column {columns.find(([name]) => /[A-Z]/.test(name))?.[0] ?? 'A'}</span>}
        <button type="button" className="tool" aria-label="Close second view" onClick={close}>×</button></header>
      <div>{reply?.png && <img src={picture(reply.png)} alt="Another part of the worksheet" />}</div>
    </section>
  );
}

// ---- Slides ----

export function MasterDialog({ doc, close }: { doc: LiveDocument; close: () => void }) {
  const [text, setText] = useState('');
  const [band, setBand] = useState(1);
  const colours = ['No band', 'Blue', 'Red', 'Green', 'Purple', 'Orange', 'Grey'];
  return (
    <Dialog title="Slide master" action="Apply to all slides" close={close} run={() => doc.send('master', text.trim(), [12, 1, 2, 3, 4, 5, 8][band] ?? 12)}>
      <p>What every slide shares, also the slides you add later.</p>
      <label className="ed-field">Text at the foot<input value={text} maxLength={80} onChange={(event) => setText(event.target.value)} /></label>
      <Choice label="Band at the foot" options={colours} value={band} set={setBand} />
      <p className="rb-note">Leave the text empty and choose No band to remove both.</p>
    </Dialog>
  );
}

const CM = 567;
export function ObjectFields({ doc }: { doc: LiveDocument }) {
  const [place, setPlace] = useState<number[]>();
  const context = doc.selection.context ?? '';
  const chosen = ['Draw', 'DrawLine', 'TextObject', 'Graphic'].includes(context) && (doc.geometry[12] ?? 0) > 0;
  if (!chosen) return <p>Click a picture or shape to set its place, size and turn.</p>;
  if (!place) return <button type="button" className="tool" disabled={doc.busy} onClick={() =>
    void doc.ask('object').then((reply) => setPlace(reply?.place))}>Place, size and turn…</button>;
  const names = ['Across', 'Down', 'Width', 'Height', 'Turn'];
  return (
    <form className="ed-object" onSubmit={(event) => {
      event.preventDefault();
      const values = Array.from(new FormData(event.currentTarget).values(), Number);
      const [x = 0, y = 0, width = 0, height = 0] = values.map((value) => Math.round(value * CM));
      doc.send('place', String(Math.round(values[4] ?? 0)), x, y, width, height);
    }}>
      {names.map((name, index) => (
        <label className="ed-field" key={name}>{name}{index < 4 ? ' (cm)' : ' (degrees)'}
          <input name={name} type="number" required step={index < 4 ? 0.1 : 1} min={index < 2 ? 0 : index < 4 ? 0.1 : -360} max={index < 4 ? 80 : 360}
            defaultValue={index < 4 ? ((place[index] ?? 0) / CM).toFixed(1) : place[index]} /></label>))}
      <button className="button-quiet" disabled={doc.busy}>Apply</button>
    </form>
  );
}

/** Notes, section and timing of the slide in view. */
export function NotesPane({ doc }: { doc: LiveDocument }) {
  const slide = doc.geometry[4] ?? 0;
  const effect = doc.effects?.[slide];
  const [text, setText] = useState<string>();
  const store = () => {
    if (text !== undefined && text !== (effect?.notes ?? '')) doc.send('notes', text);
    setText(undefined);
  };
  return (
    <div className="ed-notes">
      <label htmlFor="speaker-notes">Speaker notes</label>
      <textarea id="speaker-notes" value={text ?? effect?.notes ?? ''} maxLength={5000} disabled={!effect || doc.mode === 'view'}
        placeholder={effect ? 'What you want to say. Only you see it.' : 'Reading the notes…'}
        onChange={(event) => setText(event.target.value)} onBlur={store} />
    </div>
  );
}

const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;

/** What only the speaker sees: the next slide, the notes and the time. */
export function PresenterView({ doc, look, go, restart }: { doc: LiveDocument; look: ReactNode; go: (index: number) => void; restart?: () => void }) {
  const [, , , total = 1, current = 0] = doc.geometry;
  const [started, setStarted] = useState(() => Date.now());
  const [now, setNow] = useState(started);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const next = doc.thumbnails.get(current + 1);
  const notes = doc.effects?.[current]?.notes;
  return (
    <div className="ed-presenter">
      <div className="ed-now">{look}</div>
      <aside>
        <p className="ed-clock" role="timer">{clock(Math.max(0, Math.floor((now - started) / 1000)))}
          <button type="button" onClick={() => { setStarted(Date.now()); setNow(Date.now()); restart?.(); }}>Start again</button></p>
        <h3>Next</h3>
        {current + 1 >= total ? <p>This is the last slide.</p>
          : <button type="button" className="ed-next" aria-label={`Go to slide ${current + 2}`} onClick={() => go(current + 1)}>
            {next ? <img src={picture(next)} alt="" /> : `Slide ${current + 2}`}</button>}
        <h3>Notes</h3>
        <p className="ed-spoken">{notes || 'There are no notes for this slide.'}</p>
      </aside>
    </div>
  );
}

/** Plays a sound or video of the slide. The engine hands it over; it is never fetched from anywhere else. */
export function Recordings({ doc, slide }: { doc: LiveDocument; slide: number }) {
  const list = doc.effects?.[slide]?.recordings ?? [];
  const [playing, setPlaying] = useState<{ url: string; video: boolean }>();
  const [failed, setFailed] = useState(false);
  useEffect(() => () => { if (playing) URL.revokeObjectURL(playing.url); }, [playing]);
  if (!list.length) return null;
  const play = (index: number) => void doc.ask('recording', '', slide, index).then((reply) => {
    if (!reply?.data || !reply.type) return setFailed(true);
    const bytes = Uint8Array.from(atob(reply.data), (char) => char.charCodeAt(0));
    setPlaying({ url: URL.createObjectURL(new Blob([bytes], { type: reply.type })), video: reply.type.startsWith('video/') });
  });
  return (
    <div className="ed-recordings">
      {list.map((ending, index) => <button type="button" className="tool" key={index} disabled={doc.busy} onClick={() => play(index)}>
        Play {['mp4', 'm4v', 'mov'].includes(ending) ? 'video' : 'sound'}{list.length > 1 ? ` ${index + 1}` : ''}</button>)}
      {failed && <span role="alert">It could not be played.</span>}
      {playing && (playing.video ? <video src={playing.url} controls autoPlay onError={() => setFailed(true)} />
        : <audio src={playing.url} controls autoPlay onError={() => setFailed(true)} />)}
    </div>
  );
}
