import { useEffect, useState } from 'react';

import { DOCUMENT_TYPES } from '../lib/catalog';
import { mac, close, create, discard, edit, forget, livePreview, markOpened, recover, run, select, showPage, toggle, travel, useDrafts, type Kind, type Tab } from '../lib/macDrafts';
import { openLive, useLive, liveCopies, type LiveCopy } from '../lib/macLive';
import { LiveOffice } from './LiveOffice';
import { MacGrid } from './MacGrid';
import { Page, Section } from './ui';
import './macOffice.css';

function Deck({ tab }: { tab: Tab }) {
  const slides = tab.text.split('\f');
  const page = tab.page;
  const [title, ...body] = (slides[page] ?? '').split('\n');
  function update(name: string, content: string) {
    const next = slides.slice();
    next[page] = (name + (content ? '\n' + content : '')).replaceAll('\f', ' ');
    edit(tab, next.join('\f'));
  }
  return <div className="mac-deck">
    <nav aria-label="Slides"><strong>Slides</strong>
      {slides.map((slide, i) => <button key={i} aria-label={'Slide ' + (i + 1)} aria-pressed={i === page}
        onClick={() => showPage(tab, i)}>{i + 1}<span><b>{slide.split('\n')[0]}</b>{slide.split('\n').slice(1).join('\n')}</span></button>)}
    </nav>
    <div className="mac-stage">
      <div className="mac-slide">
        <input aria-label="Slide title" placeholder="Click to add Title" value={title} onChange={e => update(e.target.value, body.join('\n'))} />
        <textarea aria-label="Slide text" placeholder="Click to add Text" value={body.join('\n')}
          onChange={e => update(title ?? '', e.target.value)} />
      </div>
    </div>
  </div>;
}

function SlideTools({ tab }: { tab: Tab }) {
  const slides = tab.text.split('\f');
  const i = tab.page;
  function insert(value: string) {
    const next = slides.slice();
    next.splice(i + 1, 0, value);
    edit(tab, next.join('\f'), i + 1);
  }
  function move(to: number) {
    const next = slides.slice();
    next.splice(to, 0, ...next.splice(i, 1));
    edit(tab, next.join('\f'), to);
  }
  return <div className="editor-group">
    <button className="tool" disabled={slides.length >= 30} onClick={() => insert('')}>New slide</button>
    <button className="tool" disabled={slides.length >= 30} onClick={() => insert(slides[i] ?? '')}>Duplicate</button>
    <button className="tool" disabled={slides.length === 1} onClick={() => {
      const next = slides.slice();
      next.splice(i, 1);
      edit(tab, next.join('\f'), Math.min(i, next.length - 1));
    }}>Delete slide</button>
    <button className="tool" disabled={!i} onClick={() => move(i - 1)}>Move up</button>
    <button className="tool" disabled={i === slides.length - 1} onClick={() => move(i + 1)}>Move down</button>
  </div>;
}

function Writer({ tab }: { tab: Tab }) {
  const heading = tab.format === 'heading';
  const [title, ...lines] = tab.text.split('\n');
  return <div className="mac-paper-scroll">
    <div className="mac-ruler" aria-hidden="true">{Array.from({ length: 16 }, (_, i) => <span key={i}>{i + 1}</span>)}</div>
    <div className="mac-paper" data-format={tab.format}>
      {heading && <input aria-label="Heading" placeholder="Heading" value={title} onChange={event =>
        edit(tab, [event.target.value, ...lines].join('\n'))} onKeyDown={event => {
          if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
            event.preventDefault();
            event.currentTarget.parentElement?.querySelector('textarea')?.focus();
          }
        }} />}
      <textarea aria-label="Document text" value={heading ? lines.join('\n') : tab.text}
        onChange={e => {
          const value = e.target.value.replaceAll('\f', '\n');
          edit(tab, heading ? title + (value ? '\n' + value : '') : value);
        }} />
    </div>
  </div>;
}

export function MacOffice({ kind }: { kind: Kind }) {
  const { current } = useDrafts();
  const tab = current(kind);
  const {doc} = useLive(kind);
  const [draft, setDraft] = useState(!mac || (!!tab.text && !doc));
  if (!draft) return <LiveOffice tab={tab} draft={()=>setDraft(true)} />;
  return <DraftOffice kind={kind} launch={resume=>{
    openLive(tab, resume);
    setDraft(false);
  }} active={!!doc} />;
}

function DraftOffice({kind,launch,active}:{kind:Kind; launch:(resume:boolean)=>void; active:boolean}) {
  const { tabs, current, busy, full } = useDrafts();
  const tab = current(kind);
  const { text, format, png } = tab;
  const [confirm, setConfirm] = useState<Tab>();
  const [preview, setPreview] = useState(0);
  const [zoom, setZoom] = useState(100);
  const type = DOCUMENT_TYPES.find(item => item.id === kind);
  const rendered = preview === tab.id && !!png;
  const empty = !text.trim();
  const [live, setLive] = useState(false);
  useEffect(() => markOpened(tab), [tab]);
  useEffect(() => {
    if (busy || !live || !text.trim() || png) return;
    let cancelled = false;
    const timer = window.setTimeout(() => void livePreview(tab, () => cancelled), 1400);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [busy, live, tab, text, tab.page, format, png]);
  function requestClose(item: Tab) {
    if (item.dirty) setConfirm(item);
    else close(item);
  }
  return <div className="editor-page">
    <fieldset className="editor-stage mac-office" disabled={busy} onKeyDown={e => {
      if (!e.metaKey || e.nativeEvent.isComposing) return;
      const key = e.key.toLowerCase();
      if (key === 's') { e.preventDefault(); if (!empty) void run(tab, 'save'); }
      if (key === 'z') { e.preventDefault(); travel(tab, e.shiftKey ? 'redo' : 'undo'); }
      if (key === 'b' && kind === 'writer') { e.preventDefault(); edit(tab, text, 0, format === 'bold' ? 'plain' : 'bold'); }
    }}>
      <nav className="editor-tabs" aria-label="Open drafts">
        {tabs.filter(item => item.opened || item === tab).map(item => <div className="editor-tab" data-active={item === tab} key={item.id}>
          <button className="editor-tab-label" aria-pressed={item === tab} onClick={() => { setPreview(0); select(item); }}>
            <span className="editor-tab-kind" data-kind={item.kind}>{item.kind === 'writer' ? 'W' : item.kind === 'slides' ? 'P' : 'S'}</span>
            <span className="editor-tab-title">{item.name}{item.dirty && ' *'}</span>
          </button>
          <button className="editor-tab-close" aria-label={'Close ' + item.name} onClick={() => requestClose(item)}>×</button>
        </div>)}
        <button className="button-quiet shrink-0" disabled={full} onClick={() => create(kind)}>+ New</button>
      </nav>
      <div className="editor-bar">
        <div className="editor-title"><h1 className="editor-name">{tab.name}</h1>{tab.dirty && <span aria-label="Unsaved" className="editor-dot" />}</div>
        <div className="editor-actions">
          <button className="button" title="Live documents have separate edits. Save them before quitting."
            onClick={()=>launch(false)}>{active?'Return to live document':'Edit a copy in LibreOffice'}</button>
          {!active && <button className="button-quiet" onClick={()=>launch(true)}>Reopen live export</button>}
          <button className="button" disabled={empty} onClick={() => void run(tab, 'save')}>Save as {type?.formats}</button>
          <button className="button-quiet" disabled={empty} onClick={() => void run(tab, 'pdf')}>Save as PDF</button>
          <button className="button-quiet" disabled={full} title="Choose an unchanged export from this session" onClick={() => void run(tab, 'resume')}>Reopen export</button>
          <button className="button-quiet" onClick={() => requestClose(tab)}>Close document</button>
        </div>
      </div>
      <div className="editor-tools">
        <div className="editor-group">
          <button className="tool" disabled={!tab.undo.length} onClick={() => travel(tab, 'undo')}>Undo</button>
          <button className="tool" disabled={!tab.redo.length} onClick={() => travel(tab, 'redo')}>Redo</button>
        </div>
        {kind === 'writer' && <div className="editor-group">
          {(['plain','heading','bold'] as const).map((style, i) => <button key={style} className="tool" aria-pressed={format === style}
            onClick={() => edit(tab, text, 0, style)}>{['Normal','First line as heading','Bold document'][i]}</button>)}
        </div>}
        {kind === 'slides' && <SlideTools tab={tab} />}
        <div className="editor-group">
          <button className="tool" disabled={zoom <= 60} aria-label="Zoom out" onClick={() => setZoom(zoom - 10)}>−</button>
          <button className="tool" title="Reset zoom" onClick={() => setZoom(100)}>{zoom}%</button>
          <button className="tool" disabled={zoom >= 160} aria-label="Zoom in" onClick={() => setZoom(zoom + 10)}>+</button>
        </div>
        <button className="tool" disabled={empty} aria-pressed={rendered} onClick={() => {
          setPreview(rendered ? 0 : tab.id);
          if (!png) void run(tab, 'preview');
        }}>{rendered ? 'Back to editing' : 'LibreOffice preview'}</button>
        <button className="tool" aria-pressed={live} onClick={() => { setPreview(0); setLive(!live); }}>Live preview</button>
        <button className="tool" title="Optional unencrypted local copy" disabled={!tab.tracking && empty}
          aria-pressed={tab.tracking} onClick={() => toggle(tab)}>{tab.tracking ? 'Stop updating' : 'Keep recovery copy'}</button>
      </div>
      {confirm && <div className="editor-confirm" role="alertdialog" aria-label="Unsaved changes">
        <div className="panel p-5 space-y-3"><p>Discard changes to {confirm.name}?</p>
          <button className="button-quiet mr-3" onClick={() => setConfirm(undefined)}>Cancel</button>
          <button className="button" onClick={() => { discard(confirm); setConfirm(undefined); }}>Discard changes</button>
        </div>
      </div>}
      <div className="editor-area mac-area" data-live={live && !rendered}>
        <div className="mac-zoom" data-zoom={zoom} hidden={rendered} key={tab.id}>
          {kind === 'writer' ? <Writer tab={tab} /> : kind === 'sheets' ? <MacGrid tab={tab} /> : <Deck tab={tab} />}
        </div>
        {live && !rendered && <aside className="mac-live" aria-label="Live preview">
          <strong>LibreOffice · {kind === 'writer' ? 'Page 1' : kind === 'sheets' ? 'Sheet1' : 'Slide ' + (tab.page + 1)}</strong>
          {png ? <img alt="Rendered draft" src={'data:image/png;base64,' + png} /> :
            <p>{empty ? 'Start typing to see the export.' : tab.notice || 'Updating after you pause…'}</p>}
        </aside>}
        {rendered && <div className="mac-preview" data-zoom={zoom}><img alt="LibreOffice preview" src={'data:image/png;base64,' + png} /></div>}
      </div>
      <div className="mac-info"><span>{kind === 'slides' ? 'Slide ' + (tab.page + 1) + ' of ' + text.split('\f').length :
        kind === 'writer' ? (text.trim() ? text.trim().split(/\s+/).length : 0) + ' words' : 'Sheet1'}</span>
        <span role="status">{tab.notice || (tab.dirty ? 'Unsaved changes' : type?.name)} {tab.status}</span>
        <span>{rendered ? (kind === 'writer' ? 'Page 1' : 'Preview') : '⌘S saves a new copy'}</span>
      </div>
    </fieldset>
  </div>;
}

export function MacRecent({ limit = 10 }: { limit?: number }) {
  const { recent, full } = useDrafts();
  const [query,setQuery] = useState('');
  const term = query.trim().normalize().toLowerCase();
  const matches = recent.map((item,index)=>({item,index})).filter(({item}) =>
    (item.name+' '+item.kind).normalize().toLowerCase().includes(term));
  return <div className="panel p-3 space-y-3">
    <p className="status-note">{recent.length ? 'Export snapshots from this session' : 'No exports this session.'}</p>
    {recent.length > 0 && <input type="search" className="field" aria-label="Search recent exports"
      placeholder="Search by file name or editor" value={query} onChange={e=>setQuery(e.target.value)}/>}
    {recent.length > 0 && !matches.length && <p role="status">No matching exports.</p>}
    {matches.slice(0, limit).map(({item, index}) => <div className="flex flex-wrap items-center gap-2" key={index}>
      <span className="mr-auto break-all">{item.name}</span>
      <button className="button-quiet" disabled={full} onClick={() => create(item.kind, item.text, item.page, item.format)}>Resume draft</button>
      <button className="link" onClick={() => forget(index)}>Forget</button>
    </div>)}
  </div>;
}

function LiveRecovery() {
  const { current } = useDrafts();
  const { documents } = useLive('writer');
  const [items,setItems] = useState<LiveCopy[]>([]);
  const [notice,setNotice] = useState('Loading…');
  const [confirm,setConfirm] = useState('');
  async function refresh(remove?:LiveCopy) {
    try {
      if (remove) await liveCopies(remove);
      const data = await liveCopies();
      setItems(data?.copies ?? []);
      setNotice(data?.blocked ? 'Some copies could not be verified.' : data?.copies?.length ? '' : 'No live copies yet.');
    } catch { setNotice('Could not access recovery copies.'); }
  }
  useEffect(()=>{ const timer = window.setTimeout(()=>void refresh(),0); return ()=>window.clearTimeout(timer); },[]);
  return <Section title="Live Office autosaves">
    <p>Up to 20 encrypted copies on this Mac. Close the active document of the same type before restoring.</p>
    <button className="link" onClick={()=>void refresh()}>Refresh autosaves</button>
    <p role="status">{notice}</p>
    {items.map(item=><div key={item.document} className="panel flex flex-wrap items-center gap-2 p-3">
      <span className="mr-auto">{item.kind} · {new Date(item.modified).toLocaleString()}</span>
      <button className="button" disabled={documents.some(doc=>doc.kind===item.kind)} onClick={()=>{
        openLive(current(item.kind),false,item.document);
        location.hash='#/'+item.kind;
      }}>Restore live copy</button>
      {confirm===item.document ? <>
        <button className="button-quiet" onClick={()=>void refresh(item)}>Confirm deletion</button>
        <button className="link" onClick={()=>setConfirm('')}>Cancel</button>
      </> : <button className="link" onClick={()=>setConfirm(item.document)}>Delete autosave</button>}
    </div>)}
  </Section>;
}

export function MacRecovery() {
  const { copies, message, tabs, busy, full } = useDrafts();
  const pending = useLive('writer').documents.filter(doc=>doc.dirty || doc.cell || doc.busy);
  const [confirm, setConfirm] = useState('');
  useEffect(() => { void recover('list'); }, []);
  return <Page title="Recovery" icon="recovery" intro="Choose Keep recovery copy in an editor and wait for confirmation before quitting.">
    <LiveRecovery />
    <Section title="Unsaved tabs">
      {tabs.filter(t => t.dirty).map(t => <button key={t.id} className="button-quiet" onClick={() => select(t)}>Resume {t.name}</button>)}
      {pending.map(doc=><a key={doc.kind} className="button-quiet" href={'#/'+doc.kind}>
        Resume {doc.kind} · {doc.name}{doc.cell ? ' · Apply pending cell' : ''}
      </a>)}
      {!pending.length && !tabs.some(t => t.dirty) && <p>No unsaved changes</p>}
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
