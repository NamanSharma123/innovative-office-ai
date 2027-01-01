import { useEffect, useState } from 'react';

import { DOCUMENT_TYPES } from '../lib/catalog';
import { mac, close, create, discard, edit, forget, livePreview, markOpened, recover, run, select, showPage, toggle, travel, useDrafts, type Kind, type Tab } from '../lib/macDrafts';
import { computer, linux, shortcut } from '../lib/device';
import { openLive, useLive, liveCopies, type LiveCopy } from '../lib/macLive';
import { savePreferences, usePreferences } from '../lib/preferences';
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
  return <DraftOffice kind={kind} launch={(resume,ending)=>{
    openLive(tab, resume, undefined, undefined, undefined, ending);
    setDraft(false);
  }} active={!!doc} />;
}

const OTHERS: Record<Kind,string[]> = {writer:['.odt','.rtf','.txt'],sheets:['.ods','.csv'],slides:['.odp']};

function DraftOffice({kind,launch,active}:{kind:Kind; launch:(resume:boolean,ending?:string)=>void; active:boolean}) {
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
      if (!(e.metaKey || (linux && e.ctrlKey)) || e.nativeEvent.isComposing) return;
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
          {!active && <select className="rb-mode" aria-label="Open another format" title={`Files this ${computer}'s editor saved in another format`} value=""
            onChange={e=>launch(true,e.target.value)}>
            <option value="" disabled>Other formats</option>
            {OTHERS[kind].map(ending=><option key={ending} value={ending}>Open {ending.slice(1).toUpperCase()}</option>)}
          </select>}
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
        <span>{rendered ? (kind === 'writer' ? 'Page 1' : 'Preview') : shortcut('⌘S saves a new copy')}</span>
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
  const open = (item:LiveCopy, version?:number) => openLive(current(item.kind),false,item.document,undefined,version);
  const taken = (kind:string) => documents.some(doc=>doc.kind===kind);
  // The list is newest first, so the first of each type is its newest.
  const newest = items.filter((item,index)=>!taken(item.kind) && items.findIndex(other=>other.kind===item.kind)===index);
  return <Section title="Live Office autosaves"><div className="space-y-3">
    <p>Up to 20 encrypted copies on this {computer}, each with up to 5 earlier versions. Close the open document of the same type before restoring.</p>
    <div className="flex flex-wrap items-center gap-3">
      <button className="link" onClick={()=>void refresh()}>Refresh autosaves</button>
      {newest.length>1 && <button className="button" onClick={()=>{
        newest.forEach(item=>open(item));
        location.hash='#/'+(newest[0]?.kind ?? '');
      }}>Restore the newest of each type ({newest.length})</button>}
    </div>
    <RecoverySettings onSaved={()=>void refresh()} />
    <p role="status">{notice}</p>
    {items.map(item=><div key={item.document} className="panel flex flex-wrap items-center gap-2 p-3">
      <span className="mr-auto">{LABELS[item.kind]}, {new Date(item.modified).toLocaleString()}</span>
      {!!item.versions?.length && <select className="field w-auto" value="" disabled={taken(item.kind)}
        aria-label={`Earlier versions of ${item.kind}, ${new Date(item.modified).toLocaleString()}`} onChange={event=>{
          open(item,Number(event.target.value));
          location.hash='#/'+item.kind;
        }}>
        <option value="" disabled>Earlier versions ({item.versions.length})</option>
        {item.versions.map(moment=><option key={moment} value={moment}>{new Date(moment).toLocaleString()}</option>)}
      </select>}
      <button className="button" disabled={taken(item.kind)} onClick={()=>{
        open(item);
        location.hash='#/'+item.kind;
      }}>Restore live copy</button>
      {confirm===item.document ? <>
        <button className="button-quiet" onClick={()=>void refresh(item)}>Confirm deletion</button>
        <button className="link" onClick={()=>setConfirm('')}>Cancel</button>
      </> : <button className="link" onClick={()=>setConfirm(item.document)}>Delete autosave</button>}
    </div>)}
  </div></Section>;
}

const LABELS = {writer:'Writer document',sheets:'Sheets workbook',slides:'Slides presentation'};
const INTERVALS: [number,string][] = [[15,'Soon after each change'],[30,'Every 30 seconds'],[60,'Every minute'],
  [120,'Every 2 minutes'],[300,'Every 5 minutes'],[600,'Every 10 minutes'],[0,'Never']];
const KEEP: [number,string][] = [[0,'Until I delete them'],[7,'7 days'],[30,'30 days'],[90,'90 days'],[365,'1 year']];

function RecoverySettings({onSaved}:{onSaved:()=>void}) {
  const preferences = usePreferences();
  const [message,setMessage] = useState('');
  const [days,setDays] = useState<number|null>(null);
  if (!preferences) return null;
  const save = (change:Parameters<typeof savePreferences>[0]) => void savePreferences(change).then(saved=>{
    setMessage(saved ? 'Saved.' : 'Not saved. Try again.');
    setDays(null);
    if (saved) onSaved();
  });
  const seconds = preferences.live_autosave_seconds ?? 15;
  return <div className="flex flex-wrap items-end gap-4">
    <label className="block"><span className="font-semibold">Autosave</span>
      <select className="field mt-1" value={seconds} onChange={event=>save({live_autosave_seconds:Number(event.target.value)})}>
        {INTERVALS.map(([value,name])=><option key={value} value={value}>{name}</option>)}
      </select>
      {seconds===0 && <span className="status-note">New documents open with AutoSave off.</span>}
    </label>
    <label className="block"><span className="font-semibold">Keep recovery copies</span>
      <select className="field mt-1" value={days ?? preferences.recovery_days ?? 0} onChange={event=>{
        const value = Number(event.target.value);
        // A shorter time deletes copies at once, so it is asked about; keeping them for longer is not.
        if (value===0) save({recovery_days:0}); else setDays(value);
      }}>
        {KEEP.map(([value,name])=><option key={value} value={value}>{name}</option>)}
      </select>
    </label>
    {days!==null && <span role="group" aria-label="Confirm the change" className="flex flex-wrap items-center gap-2">
      <span>Copies older than {days} days will be deleted, including work you never saved.</span>
      <button className="button" onClick={()=>save({recovery_days:days})}>Delete older copies</button>
      <button className="link" onClick={()=>setDays(null)}>Keep them</button>
    </span>}
    <span role="status" className="status-note">{message}</span>
  </div>;
}

export function MacRecovery() {
  const { copies, message, tabs, busy, full } = useDrafts();
  const pending = useLive('writer').documents.filter(doc=>doc.dirty || doc.cell || doc.busy);
  const [confirm, setConfirm] = useState('');
  useEffect(() => { void recover('list'); }, []);
  return <Page title="Recovery" icon="recovery" intro="Bring back work that was not saved, or go back to an earlier version.">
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
