import { useEffect, useRef, useState, type PointerEvent } from 'react';
import { DOCUMENT_TYPES } from '../lib/catalog';
import { leaveLive, openLive, useLive, type LiveDocument } from '../lib/macLive';
import type { Tab } from '../lib/macDrafts';
import './liveOffice.css';

const fonts = ['Liberation Serif','Liberation Sans','Arial','Times New Roman','Georgia','Helvetica','Courier New','Verdana','Kohinoor Devanagari'];
const keys = ['Enter','Backspace','Delete','ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Escape','Home','End'];
const shortcuts: Record<string,string> = { a:'all', b:'bold', i:'italic', u:'underline', z:'undo', s:'save' };
const picture = (png: string) => 'data:image/png;base64,' + png;

function Tile({doc, zoom}: {doc: LiveDocument; zoom: number}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const origin = useRef<number[]>([]);
  const composing = useRef(false);
  const [tw=1,th=1,offset=0,,, ,cx=0,cy=0,cw=0,ch=0,sx=0,sy=0,sw=0,sh=0,horizontal=0] = doc.geometry;
  const sheets = doc.kind === 'sheets';
  const cell = doc.cell;
  const setCell = (v:string)=>doc.setCell(v);
  const columns = doc.headers.columns;
  const rows = doc.headers.rows;
  const label = (items: [string,number][], pos:number)=>items.find(([,end])=>end*15>pos+8)?.[0] ?? '';
  const address = label(columns,cx)+label(rows,cy);
  useEffect(() => { input.current?.focus({preventScroll:true}); }, [doc]);
  const point = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    return [Math.max(0,Math.min(tw, Math.round((e.clientX-box.left)*tw/box.width))),
      Math.max(0,Math.min(th, Math.round((e.clientY-box.top)*th/box.height)))];
  };
  const last = useRef(0);
  const click = (e: PointerEvent<HTMLDivElement>) => {
    const [x=0,y=0] = point(e);
    const [a=x,b=y] = origin.current;
    if (!origin.current.length) return;
    origin.current = [];
    if (Math.abs(a-x)+Math.abs(b-y) > 55) doc.send('drag','',a,b,x,y);
    else doc.send('click','',x,y,Date.now()-last.current < 380 ? 2 : 1);
    last.current = Date.now();

    input.current?.focus({preventScroll:true});
  };
  function commit() {
    if (cell) doc.send('text',cell);
    setCell('');
    doc.send('key','Enter');
    input.current?.focus({preventScroll:true});
  }
  function type(text: string) {
    if (!text) return;
    if (sheets) setCell(doc.cell+text);
    else doc.send('text',text);
  }
  return <div className="lok-document">
    {sheets && <div className="mac-fx"><strong>{address || 'Cell'}</strong><i>ƒx</i>
      <input aria-label="Cell entry" placeholder="Type a value, then press Enter" value={cell}
        onChange={e=>setCell(e.target.value)} onKeyDown={e=>{if(e.key==='Enter' && !e.nativeEvent.isComposing) commit();}} />
      <button className="tool" onClick={commit}>Apply</button>
    </div>}
    <div className="lok-scroll" data-zoom={zoom}>
      <div className="lok-frame" data-kind={doc.kind}>
      {sheets && <>
        <svg className="lok-cols" viewBox={'0 0 '+tw+' 310'} preserveAspectRatio="none" aria-hidden="true">
          {columns.map(([name,end],i)=>{
            const start=(columns[i-1]?.[1] ?? 0)*15;
            return <text key={name} x={(start+end*15)/2-horizontal} y={216}
              data-selected={label(columns,cx)===name}>{name}</text>;
          })}
        </svg>
        <svg className="lok-rows" viewBox={'0 0 480 '+th} preserveAspectRatio="none" aria-hidden="true">
          {rows.map(([name,end],i)=>{
            const start=(rows[i-1]?.[1] ?? 0)*15;
            return <text key={name} x={240} y={(start+end*15)/2-offset+56}
              data-selected={label(rows,cy)===name}>{name}</text>;
          })}
        </svg>
      </>}
      <div className="lok-tile" data-kind={doc.kind} data-paper={tw<10000?"a5":tw<12600?"a4":"letter"} onPointerDown={e=>{
        e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); origin.current=point(e);
      }} onPointerUp={click} onPointerCancel={()=>{origin.current=[];}}>
        <img draggable={false} alt={doc.kind+' · LibreOffice'} src={picture(doc.png)} />
        <svg viewBox={'0 0 '+tw+' '+th} preserveAspectRatio="none" aria-hidden="true">
          {sw>0 && sh>0 && <rect x={sx-horizontal} y={sy-offset} width={sw} height={sh} fill="#507bfa" fillOpacity=".18"
            stroke="#3264df" strokeWidth="12"/>}
          {ch>0 && <rect x={cx-horizontal} y={cy-offset} width={Math.max(16,cw)} height={ch}
            fill={sheets?'none':'#162a56'} stroke={sheets?'#147957':'#162a56'} strokeWidth={sheets?30:5}/>}
        </svg>
        {doc.kind==='slides' && doc.emptySlide && !doc.dirty && !ch && <div className="lok-hints">
          <span>Double-click to add Title</span><span>Double-click to add Text</span>
        </div>}
        <textarea ref={input} className="lok-input" aria-label="LibreOffice keyboard input"
          autoCapitalize="off" autoCorrect="off" spellCheck={false}
          onCompositionStart={()=>{composing.current=true;}}
          onCompositionEnd={e=>{composing.current=false; type(e.currentTarget.value); e.currentTarget.value='';}}
          onInput={e=>{
            if (!composing.current && !(e.nativeEvent as InputEvent).isComposing) {
              type(e.currentTarget.value); e.currentTarget.value='';
            }
          }}
          onPaste={e=>{e.preventDefault(); type(e.clipboardData.getData('text/plain'));}}
          onKeyDown={e=>{
            if (e.nativeEvent.isComposing || composing.current) return;
            const key=e.key;
            const shortcut=shortcuts[key.toLowerCase()];
            if ((e.metaKey || e.ctrlKey) && shortcut) {
              e.preventDefault(); doc.send(e.shiftKey && shortcut==='undo'?'redo':shortcut);
            } else if (keys.includes(key)) {
              e.preventDefault();
              if (sheets && cell) {
                if (key==='Escape') setCell('');
                else if (key==='Backspace') setCell(cell.slice(0,-1));
                else commit();
              } else doc.send('key',key);
            }
          }} />
      </div>
      </div>
    </div>
    {sheets && <div className="mac-sheet-foot">
      <strong>Sheet1</strong>
      <button className="tool" disabled={horizontal===0} onClick={()=>doc.send('part','',offset/th,horizontal/tw-1)}>‹ Columns</button>
      <button className="tool" disabled={horizontal/tw>=4} onClick={()=>doc.send('part','',offset/th,horizontal/tw+1)}>Columns ›</button>
      <span>Drag over data to select a chart range.</span>
    </div>}
  </div>;
}

function Properties({doc}: {doc: LiveDocument}) {
  const selected = doc.geometry[4] ?? 0;
  const count = doc.geometry[3] ?? 1;
  return <>
    <nav className="lok-slides" aria-label="Live slides"><b>Slides</b>
      {Array.from({length:Math.min(30,count)},(_,i)=><button key={i} aria-pressed={selected===i}
        onClick={()=>doc.send('part','',i)}><span>{i+1}</span>{doc.thumbnails.has(i) ?
          <img alt={'Slide '+(i+1)} src={picture(doc.thumbnails.get(i) ?? '')} /> : 'Slide '+(i+1)}</button>)}
    </nav>
    <aside className="lok-properties">
      <h2>Properties</h2>
      <strong>Slide {selected+1} of {count}</strong>
      <p>Widescreen · 16∶9</p>
      <h3>Layouts</h3>
      <div>{[[0,'Title'],[1,'Content'],[3,'Two columns'],[19,'Title only'],[20,'Blank']].map(([id,label])=>
        <button key={id} className="tool" onClick={()=>doc.send('layout','',Number(id))}>
          <svg viewBox="0 0 80 45" aria-hidden="true">
            <rect width="80" height="45" fill="white"/>
            {id!==20 && <rect x="6" y="6" width="68" height="6" fill="#788bc0"/>}
            {id===0 && <rect x="16" y="20" width="48" height="5" fill="#c2cdea"/>}
            {id===1 && <rect x="6" y="16" width="68" height="24" fill="#c2cdea"/>}
            {id===3 && <path d="M6 16h32v24H6zM42 16h32v24H42z" fill="#c2cdea"/>}
          </svg>{label}
        </button>)}</div>
      <p>Double-click a text box to edit it.</p>
    </aside>
  </>;
}

function Presentation({doc,exit}: {doc:LiveDocument;exit:()=>void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [, , , total=1, current=0] = doc.geometry;
  useEffect(()=>{
    const panel=dialog.current;
    panel?.showModal();
    return ()=>panel?.close();
  },[]);
  function go(index:number) {
    if (!doc.busy && index>=0 && index<total) doc.send('part','',index);
  }
  return <dialog className="lok-show" ref={dialog} aria-label="Slide show" onCancel={exit} onKeyDown={e=>{
    if (['ArrowRight','PageDown','ArrowLeft','PageUp','Home','End'].includes(e.key)) {
      e.preventDefault();
      if (e.key==='Home' || e.key==='End') go(e.key==='Home'?0:total-1);
      else go(current+(['ArrowRight','PageDown'].includes(e.key)?1:-1));
    }
  }}>
    <img src={picture(doc.png)} alt={'Slide '+(current+1)} />
    <nav>
      <button disabled={!current || doc.busy} onClick={()=>go(current-1)}>Previous</button>
      <span aria-live="polite">{current+1} / {total}</span>
      <button disabled={current+1>=total || doc.busy} onClick={()=>go(current+1)}>Next</button>
      <button onClick={exit}>End show</button>
    </nav>
  </dialog>;
}

function Commands({doc,zoom,setZoom}: {doc:LiveDocument; zoom:number; setZoom:(n:number)=>void}) {
  const [more,setMore]=useState(false);
  const [present,setPresent]=useState(false);
  const [search,setSearch]=useState(false);
  const [query,setQuery]=useState('');
  const [replacement,setReplacement]=useState('');
  const [,,,count=1,current=0]=doc.geometry;
  const writer=doc.kind==='writer';
  const slides=doc.kind==='slides';
  const invalid=doc.kind==='sheets' && !/^[\w ]{1,128}$/.test(replacement);
  useEffect(()=>{
    function key(e:KeyboardEvent) {
      if (e.isComposing || present || document.querySelector('[role=alertdialog]')) return;
      if (slides && e.key==='F5') { e.preventDefault(); setPresent(true); }
      if (!e.metaKey && !e.ctrlKey) return;
      if (e.key==='p') { e.preventDefault(); if (!doc.busy) doc.send('print'); }
      if (!slides && e.key==='f') { e.preventDefault(); setSearch(true); }
    }
    window.addEventListener('keydown',key);
    return ()=>window.removeEventListener('keydown',key);
  },[doc,slides,present]);
  const [cols,setCols]=useState(3);
  const [rows,setRows]=useState(3);
  const [table,setTable]=useState(false);
  const button = (op:string,label:string,hint?:string) => <button className="tool" title={hint}
    onClick={()=>doc.send(op)}>{label}</button>;
  return <div className="editor-tools lok-tools" onChange={event=>{
    if (event.target instanceof HTMLSelectElement) document.querySelector<HTMLTextAreaElement>('.lok-input')?.focus({preventScroll:true});
  }} onMouseDown={e=>{
    if ((e.target as HTMLElement).closest('button') && !(e.target as HTMLElement).closest('dialog')) e.preventDefault();
  }}>
    <div className="editor-group">{button('undo','Undo','⌘Z')}{button('redo','Redo','⇧⌘Z')}{button('all','Select all')}</div>
    {doc.kind==='slides' && <div className="editor-group">
      {button('newslide','New slide')}{button('duplicate','Duplicate')}{button('delete','Delete slide')}
      <button className="tool" disabled={!current || doc.busy} onClick={()=>doc.send('up')}>Move up</button>
      <button className="tool" disabled={current+1>=count || doc.busy} onClick={()=>doc.send('down')}>Move down</button>
      <button className="tool" onClick={()=>setPresent(true)}>Present</button>
      {present && <Presentation doc={doc} exit={()=>setPresent(false)} />}
    </div>}
    <div className="editor-group">
      {button('bold','Bold','⌘B')}{button('italic','Italic','⌘I')}{button('underline','Underline','⌘U')}{button('strike','Strike')}
    </div>
    <div className="editor-group">{button('left','Align left')}{button('center','Centre')}
      {button('right','Align right')}{doc.kind==='writer' && button('justify','Justify')}{doc.kind!=='sheets' && button('bullets','Bullet list')}
      {doc.kind!=='sheets' && button('numbers','Numbered list')}</div>
    {!slides && <button className="tool" aria-expanded={search} onClick={()=>setSearch(!search)}>Find and replace</button>}
    {doc.kind==='sheets' && <div className="editor-group">
      {button('sortup','Sort A–Z')}{button('sortdown','Sort Z–A')}{button('filter','AutoFilter')}
      {button('chart','Chart','Drag over your data, including headings, then insert a chart')}
      {button('merge','Merge cells')}{button('currency','Currency')}{button('percent','Percent')}
    </div>}
    <button className="tool" disabled={doc.busy} onClick={()=>doc.send('print')} title="⌘P">Print</button>
    {search && <div className="lok-format lok-search" onKeyDown={e=>{
      if (e.key==='Escape') setSearch(false);
      if (e.key==='Enter' && !e.nativeEvent.isComposing && query.trim() && e.target instanceof HTMLInputElement)
        doc.send('find',query);
    }}>
      <input aria-label="Find text" autoFocus placeholder="Find" maxLength={180} value={query} onChange={e=>setQuery(e.target.value)} />
      <input aria-label="Replacement" placeholder="Replace with" maxLength={128} value={replacement}
        onChange={e=>setReplacement(e.target.value)} />
      <button className="tool" disabled={doc.busy || !query.trim()} onClick={()=>doc.send('find',query)}>Find next</button>
      <button className="tool" disabled={doc.busy || !query.trim() || invalid}
        onClick={()=>doc.send('replace',query+'\n'+replacement)}>Replace all</button>
      {invalid && <small>Use A–Z, digits, spaces or underscore.</small>}
      <button className="tool" aria-label="Close search" onClick={()=>setSearch(false)}>×</button>
    </div>}
    <div className="lok-format">
      {writer && <>
        <select aria-label="Styles" value="" onChange={e=>doc.send('style',e.target.value)}>
          <option value="" disabled>Styles</option>
          {['Standard','Heading 1','Heading 2','Title','Subtitle','Text Body'].map(name=>
            <option key={name} value={name}>{name==='Standard'?'Default paragraph':name}</option>)}
        </select>
        <select aria-label="Page setup" value="" onChange={e=>{
          const [width,height]=e.target.value.split(',').map(Number);
          if (width && height) doc.send('paper','',width,height);
        }}>
          <option value="" disabled>Page setup</option>
          <option value="21000,29700">A4</option><option value="21590,27940">Letter</option>
          <option value="14800,21000">A5</option>
        </select>
      </>}
      <select aria-label="Font family" defaultValue="" onChange={e=>doc.send('font',e.target.value)}>
        <option value="" disabled>Font family</option>{fonts.map(f=><option key={f}>{f}</option>)}
      </select>
      <select aria-label="Font size" defaultValue="" onChange={e=>doc.send('size','',Number(e.target.value))}>
        <option value="" disabled>Size</option>{[8,9,10,11,12,14,16,18,20,22,24,28,30,32,36,40,44,48,60,72,96].map(n=>
          <option key={n} value={n}>{n} pt</option>)}
      </select>
      {doc.kind==='writer' && <select aria-label="Text colour" defaultValue="" onChange={e=>doc.send('color','',Number(e.target.value))}>
        <option value="" disabled>Text colour</option>{['Black','Blue','Red','Green','Purple','Orange'].map((c,i)=>
          <option key={c} value={i}>{c}</option>)}</select>}
      {button('image','Insert image','Insert a protected PNG or JPEG preview')}
      {doc.kind==='writer' && <button className="tool" aria-expanded={table} onClick={()=>setTable(!table)}>Insert table</button>}
      {table && <>
        <label>Columns <input type="number" min={1} max={12} value={cols} onChange={e=>setCols(+e.target.value)}/></label>
        <label>Rows <input type="number" min={1} max={20} value={rows} onChange={e=>setRows(+e.target.value)}/></label>
        <button className="tool" onClick={()=>{doc.send('table','',cols,rows);setTable(false);}}>Insert {cols} × {rows}</button>
      </>}
      <button className="tool" aria-expanded={more} onClick={()=>setMore(!more)}>More formatting</button>
      <button className="tool ml-auto" disabled={zoom<=60} onClick={()=>setZoom(zoom-10)}>Zoom out</button>
      <button className="tool" onClick={()=>setZoom(100)}>{zoom}%</button>
      <button className="tool" disabled={zoom>=160} onClick={()=>setZoom(zoom+10)}>Zoom in</button>
    </div>
    {more && <div className="lok-format">
      {button('clearformat','Clear formatting')}{button('superscript','Superscript')}{button('subscript','Subscript')}
      {doc.kind==='writer' && <>{button('indent','Increase indent')}{button('outdent','Decrease indent')}
        {button('single','Single spacing')}{button('double','Double spacing')}{button('pagebreak','Page break')}</>}
      {doc.kind==='sheets' && <>{button('wrap','Wrap text')}{button('decimalup','Add decimal')}
        {button('decimaldown','Remove decimal')}{button('dateformat','Date format')}</>}
      {doc.kind==='slides' && <>{button('front','Bring to front')}{button('back','Send to back')}</>}
    </div>}
  </div>;
}

export function LiveOffice({tab,draft}: {tab:Tab; draft:()=>void}) {
  const {doc,documents}=useLive(tab.kind);
  const [confirm,setConfirm]=useState(false);
  const [zoom,setZoom]=useState(100);
  const type=DOCUMENT_TYPES.find(t=>t.id===tab.kind);
  useEffect(()=>{if (!doc) openLive(tab);},[tab,doc]);
  function close() {
    if (!doc || doc.busy) return;
    leaveLive(doc);
    draft();
  }
  if (!doc) return <p role="status">Preparing editor…</p>;
  const [,,offset=0,parts=1,part=0,height=1]=doc.geometry;
  const page=offset/(doc.geometry[1] || 1);
  const panel=(doc.geometry[14] || 0)/(doc.geometry[0] || 1);
  const modified = doc.dirty || !!doc.cell;
  return <div className="editor-page"><div className="editor-stage mac-office lok">
    <nav className="editor-tabs" aria-label="LibreOffice tabs">
      {documents.map(item=><div key={item.kind} className="editor-tab" data-active={item===doc}>
        <a className="editor-tab-label" href={'#/'+item.kind}><span className="editor-tab-kind" data-kind={item.kind}>
          {item.kind==='writer'?'W':item.kind==='sheets'?'S':'P'}</span>
          <span className="editor-tab-title">{item.name}{(item.dirty || item.cell)?' *':''}</span></a>
        {item===doc && <button className="editor-tab-close" aria-label="Close document" disabled={doc.busy}
          onClick={()=>modified?setConfirm(true):close()}>×</button>}
      </div>)}
      {DOCUMENT_TYPES.filter(t=>!documents.some(item=>item.kind===t.id)).map(t=>
        <a className="button-quiet" key={t.id} href={'#/'+t.id}>+ {t.name}</a>)}
    </nav>
    <div className="editor-bar">
      <h1 className="editor-name">{doc.name} {modified?'•':''}</h1>
      <div className="editor-actions">
        <button className="button-quiet" onClick={draft}>Draft editor</button>
        <button className="button-quiet" disabled={!doc.id || doc.busy || !!doc.cell}
          onClick={()=>doc.send('checkpoint')}>Save recovery copy</button>
        <button className="button" disabled={!doc.id || doc.busy} onClick={()=>doc.send('save')}>Save as {type?.formats}</button>
        <button className="button-quiet" disabled={!doc.id || doc.busy} onClick={()=>doc.send('pdf')}>Save as PDF</button>
        <button className="button-quiet" disabled={doc.busy} onClick={()=>modified?setConfirm(true):close()}>Close document</button>
      </div>
    </div>
    {doc.id && <Commands doc={doc} zoom={zoom} setZoom={setZoom} />}
    <div className="editor-area lok-area" data-kind={tab.kind}>
      {doc.id ? <>
        {tab.kind==='slides' && <Properties doc={doc}/>}
        <Tile doc={doc} zoom={zoom} />
      </> : <div className="editor-placeholder" role="status">{doc.status}</div>}
    </div>
    <div className="mac-info">
      {tab.kind==='slides' ? <span>Slide {part+1} of {parts}</span> : <div>
        <button className="tool" disabled={!doc.id||page===0} onClick={()=>doc.send('part','',page-1,panel)}>‹</button>
        {tab.kind==='writer'?'Page':'Rows'} {page+1}
        <button className="tool" disabled={!doc.id||page>=(tab.kind==='sheets'?13:99)||(tab.kind==='writer' && offset+(doc.geometry[1] ?? 0)+10>=height)}
          onClick={()=>doc.send('part','',page+1,panel)}>›</button>
      </div>}
      <span role="status">{doc.status || (doc.busy?'Updating…':doc.cell?'Apply the cell to autosave':doc.recovery || (modified?'Unsaved changes · Save before quitting':'Ready'))}</span>
      <span>LibreOfficeKit · {type?.name}</span>
    </div>
    {confirm && <div className="editor-confirm" role="alertdialog" aria-label="Unsaved changes"><div className="panel p-5">
      <p>Discard live edits to {doc.name}? Existing autosaves stay in Recovery.</p>
      <button className="button-quiet" onClick={()=>setConfirm(false)}>Cancel</button>
      <button className="button" onClick={close}>Discard changes</button>
    </div></div>}
  </div></div>;
}
