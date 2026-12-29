import { useEffect, useState } from 'react';

import { DOCUMENT_TYPES } from '../lib/catalog';
import { close, create, discard, edit, forget, recover, run, select, showPage, toggle, useDrafts, type Kind } from '../lib/macDrafts';
import { FormulaBuilder } from './formulas';
import { Page, Section } from './ui';

function Grid({ text, change }: { text: string; change: (text: string) => void }) {
  const rows = text.split('\n').map(line => line.split('\t'));
  const [size, setSize] = useState<[number, number]>([10, 5]);
  const height = Math.max(size[0], rows.length);
  const width = Math.max(size[1], ...rows.map(row => row.length));
  const [error, setError] = useState('');
  const letter = (i: number) => String.fromCharCode(65 + i);
  function enter(r: number, c: number, value: string) {
    const cells = value.replace(/\r\n?/g, '\n').replace(/\n$/, '').split('\n').map(line => line.split('\t'));
    if (r + cells.length > 500 || cells.some(row => c + row.length > 26 || row.some(cell => cell.length > 2000))) {
      setError('Maximum 500 rows, 26 columns and 2,000 characters per cell.');
      return;
    }
    const next = rows.map(row => row.slice());
    cells.forEach((row, i) => row.forEach((cell, j) => { (next[r + i] ??= [])[c + j] = cell; }));
    setError('');
    change(next.map(row => row.join('\t').replace(/\t+$/, '')).join('\n').replace(/\n+$/, ''));
  }
  return <>
    <div className="flex gap-2 mb-2">
      <button className="button-quiet" disabled={height >= 500} onClick={() => setSize([Math.min(500, height + 10), width])}>Add rows</button>
      <button className="button-quiet" disabled={width >= 26} onClick={() => setSize([height, width + 1])}>Add column</button>
    </div>
    {error && <p role="alert">{error}</p>}
    <div className="max-h-[54vh] overflow-auto rounded-lg border">
      <table className="w-full border-collapse text-sm">
        <thead><tr><th />{Array.from({ length: width }, (_, c) => <th className="p-2" key={c}>{letter(c)}</th>)}</tr></thead>
        <tbody>{Array.from({ length: height }, (_, r) => <tr key={r}>
          <th className="px-3">{r + 1}</th>
          {Array.from({ length: width }, (_, c) => <td className="border border-line" key={c}>
            <input className="min-w-24 w-full p-2" aria-label={letter(c) + (r + 1)} maxLength={2000}
              value={rows[r]?.[c] ?? ''} onChange={event => enter(r, c, event.target.value)}
              onPaste={event => { event.preventDefault(); enter(r, c, event.clipboardData.getData('text/plain')); }} />
          </td>)}
        </tr>)}</tbody>
      </table>
    </div>
  </>;
}

export function MacOffice({ kind }: { kind: Kind }) {
  const { tabs, current, busy, full } = useDrafts();
  const tab = current(kind);
  const { text, page, format, png } = tab;
  const [confirm, setConfirm] = useState(0);
  const [copy, setCopy] = useState('');
  const slides = text.split('\f');
  const type = DOCUMENT_TYPES.find(item => item.id === kind);
  const intro = { writer: 'First page preview · Plain paragraphs and basic formatting', sheets: 'Paste a table or enter a sum below its range, e.g. =SUM(A1:A3) in A4. Other formulas stay text.', slides: 'First line is the title · Up to 30 slides' };
  return <Page title={type?.name ?? kind} icon={kind} intro={intro[kind]}>
    <nav aria-label="Open drafts" className="flex flex-wrap gap-2">
      {tabs.map(item => <button key={item.id} className={item === tab ? 'button' : 'button-quiet'} aria-pressed={item === tab}
        onClick={() => { setConfirm(0); select(item); }}>{item.kind} · {item.name}{item.dirty && ' *'}</button>)}
    </nav>
    <fieldset key={tab.id} disabled={busy} className="space-y-3 min-w-0" onKeyDown={event => {
      if (event.metaKey && event.key.toLowerCase() === 's') { event.preventDefault(); if (text.trim()) void run(tab, 'save'); }
    }}>
      <div className="panel flex flex-wrap items-center gap-2 p-3">
        <button className="button-quiet" disabled={full} onClick={() => create(kind)}>New</button>
        <button className="button" disabled={!text.trim()} onClick={() => void run(tab, 'save')}>Save {type?.formats} as…</button>
        <button className="button-quiet" disabled={!text.trim()} onClick={() => void run(tab, 'preview')}>Preview</button>
        <button className="button-quiet" disabled={!text.trim()} onClick={() => void run(tab, 'pdf')}>Export PDF…</button>
        <button className="button-quiet" disabled={full} onClick={() => void run(tab, 'resume')}>Reopen session export…</button>
        <button className="button-quiet" onClick={() => tab.dirty ? setConfirm(tab.id) : close(tab)}>Close</button>
        {confirm === tab.id && tab.dirty && <>
          <button className="button-quiet" onClick={() => { setConfirm(0); discard(tab); }}>Discard changes</button>
          <button className="link" onClick={() => setConfirm(0)}>Cancel</button>
        </>}
        {kind === 'writer' && <select aria-label="Formatting" className="field max-w-52" value={format}
          onChange={event => edit(tab, text, 0, event.target.value)}>
          <option value="plain">Normal</option><option value="heading">First line as heading</option><option value="bold">Bold document</option>
        </select>}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <button className="button-quiet" disabled={!tab.tracking && !text.trim()} onClick={() => toggle(tab)}>
          {tab.tracking ? 'Stop updating' : 'Keep recovery copy'}</button>
        <span className="status-note" role="status">{tab.status || 'Optional · Updates a private, unencrypted local copy until stopped.'}</span>
      </div>
      <p role="status" className="status-note">{tab.notice || '⌘S saves a new copy. External Office files remain restricted.'} {tab.dirty && 'Unsaved changes.'} {full && 'Close a tab to open another.'}</p>
      {kind === 'sheets' && <><FormulaBuilder onCopy={value => {
        const fallback = () => setCopy('Select the formula and press ⌘C.');
        if (!navigator.clipboard) fallback();
        else void navigator.clipboard.writeText(value).then(() => setCopy('Copied'), fallback);
      }} />{copy && <p>{copy}</p>}</>}
      <div className={png ? 'grid gap-4 lg:grid-cols-2' : ''}>
        <div className="min-w-0">
          {kind === 'slides' && <div className="mb-3 flex flex-wrap gap-2">
            {slides.map((_, i) => <button key={i} aria-pressed={i === page} className={i === page ? 'button' : 'button-quiet'}
              onClick={() => showPage(tab, i)}>{i + 1}</button>)}
            <button className="button-quiet" disabled={slides.length >= 30} onClick={() => edit(tab, text + '\f', slides.length)}>Add slide</button>
            <button className="button-quiet" disabled={slides.length === 1} onClick={() =>
              edit(tab, slides.filter((_, i) => i !== page).join('\f'), Math.max(0, page - 1))}>Remove slide</button>
          </div>}
          {kind === 'sheets' ? <Grid text={text} change={value => edit(tab, value)} /> :
            <textarea className="field min-h-[46vh] p-6 leading-8" aria-label={kind === 'writer' ? 'Document text' : 'Slide text'}
              placeholder={kind === 'writer' ? 'Start writing…' : 'Title followed by slide text'} maxLength={50000}
              value={slides[page] ?? ''} onChange={event => {
                const next = slides.slice();
                next[page] = event.target.value.replaceAll('\f', '\n');
                edit(tab, next.join('\f'));
              }} />}
        </div>
        {png && <figure><figcaption>{type?.formats} · {kind === 'slides' ? 'Slide ' + (page + 1) : kind === 'writer' ? 'Page 1' : 'Sheet preview'}</figcaption>
          <img className="w-full shadow-sm" alt="LibreOffice preview" src={'data:image/png;base64,' + png} /></figure>}
      </div>
    </fieldset>
  </Page>;
}

export function MacRecent({ limit = 10 }: { limit?: number }) {
  const { recent, full } = useDrafts();
  return <div className="panel p-3 space-y-3">
    <p className="status-note">{recent.length ? 'Export snapshots from this session' : 'No exports this session.'}</p>
    {recent.slice(0, limit).map((item, index) => <div className="flex flex-wrap items-center gap-2" key={index}>
      <span className="mr-auto break-all">{item.name}</span>
      <button className="button-quiet" disabled={full} onClick={() => create(item.kind, item.text, item.page, item.format)}>Resume draft</button>
      <button className="link" onClick={() => forget(index)}>Forget</button>
    </div>)}
  </div>;
}

export function MacRecovery() {
  const { copies, message, tabs, busy, full } = useDrafts();
  const [confirm, setConfirm] = useState('');
  useEffect(() => { void recover('list'); }, []);
  return <Page title="Recovery" icon="recovery" intro="Choose Keep recovery copy in an editor and wait for confirmation before quitting.">
    <Section title="Unsaved tabs">
      {tabs.filter(t => t.dirty).map(t => <button key={t.id} className="button-quiet" onClick={() => select(t)}>Resume {t.name}</button>)}
      {!tabs.some(t => t.dirty) && <p>No unsaved changes</p>}
    </Section>
    <Section title="Local recovery copies">
      <p>Up to 20 copies. Restore opens a new tab. Removing a copy leaves exports untouched.</p>
      <button className="link" disabled={busy} onClick={() => void recover('list')}>Refresh</button>
      {message && <p role="alert">{message}</p>}
      {copies.map(item => <div key={item.document} className="panel flex flex-wrap items-center gap-2 p-3">
        <span className="mr-auto">{item.kind} · {new Date(item.modified).toLocaleString()}</span>
        <button className="button" disabled={busy || full || item.kind === 'damaged'} onClick={() => void recover('restore', item.document)}>Restore draft</button>
        {confirm === item.document ? <>
          <button className="button-quiet" disabled={busy} onClick={() => void recover('remove', item.document)}>Confirm removal</button>
          <button className="link" onClick={() => setConfirm('')}>Cancel</button>
        </> : <button className="link" onClick={() => setConfirm(item.document)}>Remove copy</button>}
      </div>)}
    </Section>
  </Page>;
}
