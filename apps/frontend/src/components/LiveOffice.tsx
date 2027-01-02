import { Fragment, useEffect, useMemo, useRef, useState, useSyncExternalStore, type PointerEvent, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { FormulaBuilder } from './formulas';
import { RibbonIcon } from './RibbonIcons';
import { Ask, Colours, MenuItems, RibbonMenu, TableGrid } from './RibbonMenu';
import { DOCUMENT_TYPES } from '../lib/catalog';
import { currentPreferences, savePreferences, usePreferences } from '../lib/preferences';
import { ariaKeys, readPeople, tip } from '../lib/ribbon';
import { shortcut } from '../lib/device';
import { CustomiseDialog, DocumentName, ModeSelect, PEN_WIDTHS, PenLayer, PeopleDialog, QuickAccess, RibbonRow, ShareMenu, inkText, unavailable, useDialog, usePen, type Pen } from './ribbonParts';
import { leaveLive, openLive, useLive, type LiveDocument } from '../lib/macLive';
import type { Tab } from '../lib/macDrafts';
import { ChartDialog, EquationDialog, FilterDialog, LinkDialog, MasterDialog, NameBox, NavigationPanel, NotesPane, ObjectFields, PickFromList,
  PivotDialog, PresenterView, PreviewDialog, Recordings, RuleDialog, Ruler, SourcesPanel, SpellingPanel, SplitPane, ValidationDialog } from './editorPanels';
import './liveOffice.css';
import './officeRibbon.css';
import './editorPanels.css';

/** What is open around the document. One dialog at a time. */
export type View = {side:''|'navigation'|'spelling'|'citations'; dialog:''|'preview'|'equation'|'link'|'rule'|'validation'|'pivot'|'filter'|'chart'|'master'; split:boolean; ruler:boolean;
  set:(change:Partial<Omit<View,'set'>>)=>void};
const fonts = ['Liberation Serif','Liberation Sans','Arial','Times New Roman','Georgia','Helvetica','Courier New','Verdana','Kohinoor Devanagari'];
const keys = ['Enter','Tab','Backspace','Delete','ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Escape','Home','End'];
const shortcuts: Record<string,string> = { a:'all', b:'bold', i:'italic', u:'underline', z:'undo', s:'save', x:'cut', c:'copy' };
const picture = (png: string) => 'data:image/png;base64,' + png;

const SHEET_NAME = /^(?:[-a-zA-Z0-9_ ]|[\u0900-\u097f]){1,31}$/u;
const WATERMARK = /^(?:[-a-zA-Z0-9 ]|[\u0900-\u097f]){1,30}$/u;
const SYMBOLS = '₹€£¥©®™°±×÷≠≤≥≈∞√∑πΩµ§¶•…–—←→↑↓✓✗★½¼¾²³';
const SHAPES = [['rectangle','Rectangle'],['ellipse','Ellipse'],['arrow','Arrow'],['star','Star'],['line','Line']] as const;
const ICONS = [['heart','Heart'],['smiley','Smiley'],['sun','Sun'],['moon','Moon'],['lightning','Lightning'],['cloud','Cloud'],['flower','Flower']] as const;
/** In the order the service knows them. */
const THEMES = [['Office',1,1],['Night',2,1],['Forest',3,2],['Sunset',4,2],['Slate',5,4],['Plum',6,5]] as const;
const PALETTES = ['White','Night','Forest','Sunset','Slate','Plum'];
const FONT_PAIRS = ['Arial','Georgia and Arial','Times New Roman','Verdana','Helvetica and Georgia'];
const EXPORTS = {writer:['OpenDocument (.odt)','Rich text (.rtf)','Plain text (.txt)'],sheets:['OpenDocument (.ods)','CSV, this worksheet (.csv)'],slides:['OpenDocument (.odp)']};
const TRANSITIONS = ['None','Fade','Push','Wipe','Split','Cover'];
const ANIMATIONS = ['None','Appear','Fade','Fly in','Wipe'];
/** The engine's own fonts are not installed on the Mac; these have the same letter widths. */
const LOOKS: Record<string,string> = {'Liberation Serif':'"Times New Roman"','Liberation Sans':'Arial'};
const aligned: Record<string,string> = {l:'left',e:'center',r:'right',j:'justify'};
const PAPERS = [['A4',21000,29700],['Letter',21590,27940],['A5',14800,21000]] as const;

function Worksheets({doc}:{doc:LiveDocument}) {
  const [adding,setAdding]=useState(false);
  const [name,setName]=useState('');
  const active=doc.geometry[4] ?? 0;
  const duplicate=doc.sheets.some(item=>item.toLowerCase()===name.trim().toLowerCase());
  const valid=SHEET_NAME.test(name.trim()) && !duplicate;
  const nav=useRef<HTMLElement>(null);
  useEffect(()=>{
    nav.current?.querySelector('[aria-current]')?.scrollIntoView?.({block:'nearest',inline:'nearest'});
  },[active]);
  if (adding) return <form className="sheet-create" onSubmit={e=>{
    e.preventDefault();
    if (!valid || doc.busy) return;
    doc.send('addsheet',name.trim());setAdding(false);setName('');
  }} onKeyDown={e=>{if (e.key==='Escape') setAdding(false);}}>
    <input autoFocus aria-label="Worksheet name" value={name} maxLength={31} onChange={e=>setName(e.target.value)} />
    <button className="tool" disabled={!valid || doc.busy}>Add sheet</button>
    <button className="tool" type="button" onClick={()=>setAdding(false)}>Cancel</button>
    {!valid && <span role="status">{duplicate?'Name already in use':'Use English or Hindi letters, digits, spaces, _ or -'}</span>}
  </form>;
  return <>
    <nav ref={nav} className="sheet-list" aria-label="Worksheets" onKeyDown={e=>{
        const tabs=Array.from(e.currentTarget.querySelectorAll('button'));
        const i=tabs.indexOf(e.target as HTMLButtonElement);
        if (i<0 || e.metaKey || e.ctrlKey || e.altKey) return;
        const next=e.key==='ArrowRight'?i+1:e.key==='ArrowLeft'?i-1:e.key==='Home'?0:e.key==='End'?tabs.length-1:null;
        if (next!==null) {e.preventDefault();tabs[(next+tabs.length)%tabs.length]?.focus();}
      }}>
      {doc.sheets.map((item,i)=><button key={item} className="tool" aria-current={i===active?'page':undefined}
        onClick={()=>{if (i!==active) doc.send('sheet','',i);}}>{item}</button>)}
    </nav>
    <button className="tool sheet-add" aria-label="New worksheet" title="New worksheet" disabled={doc.busy || doc.sheets.length>=30}
      onClick={()=>{
        let n=doc.sheets.length+1;
        while (doc.sheets.some(item=>item.toLowerCase()==='sheet'+n)) n++;
        setName('Sheet'+n);setAdding(true);
      }}>+</button>
  </>;
}

/** Mouse wheel and trackpad. A worksheet moves by rows and columns; a page or slide turns at its edge. */
function useWheel(scroller: RefObject<HTMLDivElement | null>, doc: LiveDocument, free: boolean) {
  const left = useRef({x:0,y:0,turned:0});
  const now = useRef({doc,free});
  const move = useRef(()=>{});
  useEffect(()=>{
    now.current={doc,free};
    move.current=()=>{
      const {x,y}=left.current;
      if (doc.kind!=='sheets' || !(x||y) || doc.busy || !doc.id) return;
      const [tw=1,th=1,offset=0]=doc.geometry;
      const across=doc.geometry[14] ?? 0;
      // Stop at the start of a row or column that is in view, so that none is cut at the edge.
      const edge=(ends:[string,number][],from:number,by:number,most:number)=>{
        const to=Math.max(0,Math.min(most,Math.round(from+by)));
        if (by<0) return to;
        const near=Math.max(from,...ends.map(([,end])=>end*15).filter(end=>end<=to));
        return near>=to-1500?near:to;
      };
      const down=y?edge(doc.headers.rows,offset,y,399*th):offset, side=x?edge(doc.headers.columns,across,x,59*tw):across;
      if (down===offset && side===across) return;
      left.current.x=left.current.y=0;
      doc.send('part','',Math.floor(down/th),Math.floor(side/tw),down%th,side%tw);
    };
    // What was turned while the engine was drawing.
    move.current();
  });
  useEffect(()=>{
    const box=scroller.current;
    if (!box) return;
    const turn=(e:WheelEvent)=>{
      const {doc:at,free:can}=now.current;
      if (!can || e.ctrlKey || !at.id) return;
      const unit=e.deltaMode===1?18:e.deltaMode===2?400:1, dx=e.deltaX*unit, dy=e.deltaY*unit;
      const [tw=1,th=1,offset=0,parts=1,part=0,height=1]=at.geometry;
      if (at.kind==='sheets') {
        e.preventDefault();
        if (at.cell) return;
        const scale=tw/(box.querySelector('.lok-tile')?.getBoundingClientRect().width || 960);
        left.current.x+=dx*scale;
        left.current.y+=dy*scale;
        move.current();
        return;
      }
      const down=dy>0;
      if (Math.abs(dy)<=Math.abs(dx) || (down ? box.scrollTop+box.clientHeight<box.scrollHeight-2 : box.scrollTop>1)) {
        left.current.y=0;
        return;
      }
      // One page for each push past the edge; the tail of a trackpad swipe does not turn another.
      left.current.y+=dy;
      if (Math.abs(left.current.y)<60 || at.busy || Date.now()-left.current.turned<450) return;
      left.current.y=0;
      const page=at.kind==='slides'?part:Math.round(offset/th), next=page+(down?1:-1);
      if (next<0 || (at.kind==='slides' ? next>=parts : down && (next>99 || offset+th+10>=height))) return;
      left.current.turned=Date.now();
      at.send('part','',next);
      box.scrollTop=down?0:box.scrollHeight;
    };
    box.addEventListener('wheel',turn,{passive:false});
    return ()=>box.removeEventListener('wheel',turn);
  },[scroller]);
}

function Tile({doc, zoom, builder, pen, view}: {view: View; pen: Pen; doc: LiveDocument; zoom: number; builder: RefObject<HTMLDialogElement | null>}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const menu=useRef<HTMLDialogElement>(null);
  function showMenu(x:number,y:number) {
    const panel=menu.current;
    if (!panel || panel.open || doc.busy || !doc.id) return;
    panel.showModal();
    panel.style.left=Math.max(6,Math.min(x,window.innerWidth-panel.offsetWidth-6))+'px';
    panel.style.top=Math.max(6,Math.min(y,window.innerHeight-panel.offsetHeight-6))+'px';
    panel.querySelector('button')?.focus({preventScroll:true});
  }
  const origin = useRef<number[]>([]);
  const scroller = useRef<HTMLDivElement>(null);
  useWheel(scroller,doc,!pen.on && !pen.strokes.length);
  const composing = useRef(false);
  const [tw=1,th=1,offset=0,,, ,cx=0,cy=0,cw=0,ch=0,sx=0,sy=0,sw=0,sh=0,horizontal=0] = doc.geometry;
  const sheets = doc.kind === 'sheets';
  const imageSource = useMemo(()=>picture(doc.png),[doc.png]);
  const [feedback, setFeedback] = useState('');
  const cell = doc.cell;
  const [blankEntry,setBlankEntry]=useState(false);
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
    doc.send('key','Enter');
    input.current?.focus({preventScroll:true});
  }
  function type(text: string) {
    if (!text) return;
    if (sheets) setCell(doc.cell+text);
    else doc.send('text',text);
  }
  const extra = sheets ? [['addrow','Insert row below'],['addcolumn','Insert column right']] :
    doc.kind==='writer' ? [['pagebreak','Page break']] : [['duplicate','Duplicate slide']];
  const commands = [['cut','Cut'],['copy','Copy'],['paste','Paste from document'],['all','Select all'],
    ['bold','Bold'],['italic','Italic'],['underline','Underline'],['clearformat','Clear formatting'],...extra] as const;
  return <div className="lok-document">
    <dialog ref={menu} aria-label="Selection actions" className="lok-context"
      onClose={()=>input.current?.focus({preventScroll:true})}
      onClick={e=>{if (e.target===e.currentTarget) menu.current?.close();}}
      onKeyDown={e=>{
        const buttons=Array.from(e.currentTarget.querySelectorAll('button'));
        const i=buttons.indexOf(e.target as HTMLButtonElement);
        const next=e.key==='ArrowDown'?i+1:e.key==='ArrowUp'?i-1:e.key==='Home'?0:e.key==='End'?buttons.length-1:null;
        if (next!==null) { e.preventDefault(); buttons[(next+buttons.length)%buttons.length]?.focus(); }
      }}>
      {commands.map(([op,label])=>op && <button key={op} type="button" onClick={()=>{
        menu.current?.close(); doc.send(op);
      }}><RibbonIcon name={op}/>{label}</button>)}
    </dialog>
    {sheets && <div className="mac-fx"><NameBox doc={doc} address={address}/><i>ƒx</i>
      <input aria-label="Cell entry" placeholder="Type a value, or a formula such as =SUM(A1:A9)" value={blankEntry ? '' : cell || doc.selection.cell || ''}
        onFocus={e=>e.currentTarget.select()}
        onBlur={()=>setBlankEntry(false)}
        onChange={e=>{setBlankEntry(!e.target.value);setCell(e.target.value);}}
        onKeyDown={e=>{
          if (e.nativeEvent.isComposing) return;
          if (e.key==='Enter') commit();
          if (e.key==='Escape') {setCell('');input.current?.focus({preventScroll:true});}
        }} />
      <button className="tool" onClick={commit}>Apply</button>
      <button className="tool" disabled={!!cell || doc.busy} onClick={()=>{setFeedback(''); builder.current?.showModal();}}>Formula Builder</button>
      <dialog ref={builder} className="sheet-builder" aria-label="Formula Builder" onClose={()=>input.current?.focus()}>
        <button className="button-quiet float-right" onClick={()=>builder.current?.close()}>Close</button>
        <h2>Formula Builder · {address}</h2>
        <FormulaBuilder expanded onCopy={value=>{
          if (!navigator.clipboard) return setFeedback(shortcut('Select the formula and press ⌘C.'));
          void navigator.clipboard.writeText(value).then(()=>setFeedback('Copied'),()=>setFeedback(shortcut('Select the formula and press ⌘C.')));
        }} onInsert={value=>{
          const parts = /^=(?:SUM|COUNT|COUNTA|MIN|MAX|AVERAGE)\(([A-Z]+)(\d+):\1(\d+)\)$/.exec(value);
          if (!parts) return setFeedback('Insert supports six single-range functions. Copy a conditional formula separately.');
          const row = Number(address.slice(parts[1]?.length));
          if (address.startsWith(parts[1] ?? '') && row>=Number(parts[2]) && row<=Number(parts[3]))
            return setFeedback('Choose a range that excludes the active cell.');
          doc.send('aggregate',value);
          builder.current?.close();
        }}/>
        <p role="status">{feedback}</p>
      </dialog>
    </div>}
    <div ref={scroller} className="lok-scroll" data-zoom={zoom}>
      <div className="lok-frame" data-kind={doc.kind}>
      {view.ruler && doc.kind==='writer' && <Ruler doc={doc}/>}
      {sheets && <>
        <svg className="lok-cols" viewBox={'0 0 '+tw+' 310'} preserveAspectRatio="none" aria-hidden="true">
          {columns.map(([name,end],i)=>{
            if (!i || end*15<=horizontal) return null;
            const start=(columns[i-1]?.[1] ?? 0)*15;
            return <text key={name} x={(start+end*15)/2-horizontal} y={216}
              data-selected={label(columns,cx)===name}>{name}</text>;
          })}
        </svg>
        <svg className="lok-rows" viewBox={'0 0 480 '+th} preserveAspectRatio="none" aria-hidden="true">
          {rows.map(([name,end],i)=>{
            if (!i || end*15<=offset) return null;
            const start=(rows[i-1]?.[1] ?? 0)*15;
            return <text key={name} x={240} y={(start+end*15)/2-offset+56}
              data-selected={label(rows,cy)===name}>{name}</text>;
          })}
        </svg>
      </>}
      <div className="lok-tile" data-kind={doc.kind} style={doc.kind==='slides'?{aspectRatio:tw+'/'+th}:undefined} onContextMenu={e=>{
        e.preventDefault(); origin.current=[]; showMenu(e.clientX,e.clientY);
      }} onPointerDown={e=>{
        if (e.button!==0 || (e.ctrlKey && !e.metaKey)) {origin.current=[];return;}
        e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); origin.current=point(e);
      }} onPointerUp={click} onPointerCancel={()=>{origin.current=[];}}>
        <img draggable={false} alt={doc.kind+' · LibreOffice'} src={imageSource}
          style={{aspectRatio:tw+'/'+th}} />
        <svg viewBox={'0 0 '+tw+' '+th} preserveAspectRatio="none" aria-hidden="true">
          {sw>0 && sh>0 && <rect x={sx-horizontal} y={sy-offset} width={sw} height={sh} fill="#507bfa" fillOpacity=".18"
            stroke="#3264df" strokeWidth="12"/>}
          {ch>0 && <rect x={cx-horizontal} y={cy-offset} width={Math.max(16,cw)} height={ch}
            fill={sheets?'none':'#162a56'} stroke={sheets?'#147957':'#162a56'} strokeWidth={sheets?30:5}/>}
        </svg>
        {doc.kind==='slides' && doc.emptySlide && !doc.dirty && !ch && <div className="lok-hints">
          <span>Double-click to add Title</span><span>Double-click to add Text</span>
        </div>}
        {pen.on && <PenLayer pen={pen} width={tw} height={th}/>}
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
            // Moving the page under an unfinished drawing would put it in the wrong place.
            if (pen.strokes.length && (keys.includes(key) || !(e.metaKey || e.ctrlKey))) {
              if (keys.includes(key)) e.preventDefault();
              if (key==='Escape') pen.set({on:false,strokes:[]});
              return;
            }
            if (key==='ContextMenu' || (e.shiftKey && key==='F10')) {
              e.preventDefault();
              showMenu(window.innerWidth/2,window.innerHeight/2);
              return;
            }
            const shortcut=shortcuts[key.toLowerCase()] ?? (sheets || (key.toLowerCase()==='j' && doc.kind!=='writer') ? undefined : aligned[key.toLowerCase()]);
            if ((e.metaKey || e.ctrlKey) && shortcut) {
              e.preventDefault();
              if (shortcut==='save' && !e.shiftKey) doc.save();
              else doc.send(e.shiftKey && shortcut==='undo'?'redo':shortcut);
            } else if (keys.includes(key)) {
              e.preventDefault();
              if (key==='Tab' && e.shiftKey) return; // the engine has no back-tab: keep focus on the page instead of leaving it
              if (sheets && cell) {
                if (key==='Tab') doc.send('key','Tab'); // saves the typed value, then moves one cell right
                else if (key==='Escape') setCell('');
                else if (key==='Backspace') setCell(cell.slice(0,-1));
                else commit();
              } else doc.send('key',key);
            }
          }} />
      </div>
      </div>
    </div>
    {sheets && view.split && <SplitPane doc={doc} close={()=>view.set({split:false})}/>}
    {sheets && <div className="mac-sheet-foot" inert={pen.strokes.length>0}>
      <Worksheets doc={doc}/>
      <button className="tool" disabled={horizontal===0} onClick={()=>doc.send('part','',offset/th,horizontal/tw-1)}>‹ Columns</button>
      <button className="tool" disabled={horizontal/tw>=59} onClick={()=>doc.send('part','',offset/th,horizontal/tw+1)}>Columns ›</button>
      <span>Drag over data to select a chart range.</span>
    </div>}
  </div>;
}

function Properties({doc,drawing}: {doc: LiveDocument; drawing:boolean}) {
  const selected = doc.geometry[4] ?? 0;
  const count = doc.geometry[3] ?? 1;
  const shape = (doc.geometry[0] ?? 16)/(doc.geometry[1] ?? 9);
  return <>
    <nav className="lok-slides" inert={drawing} aria-label="Live slides"><b>Slides</b>
      {Array.from({length:Math.min(30,count)},(_,i)=><Fragment key={i}>{doc.effects?.[i]?.section && <span className="ed-section">{doc.effects[i].section}</span>}<button aria-pressed={selected===i}
        onClick={()=>doc.send('part','',i)}><span>{i+1}</span>{doc.thumbnails.has(i) ?
          <img style={{aspectRatio:shape}} alt={'Slide '+(i+1)} src={picture(doc.thumbnails.get(i) ?? '')} /> : 'Slide '+(i+1)}</button></Fragment>)}
    </nav>
    <aside className="lok-properties" inert={drawing || doc.mode==='view'}>
      <h2>Properties</h2>
      <strong>Slide {selected+1} of {count}</strong>
      <p>{shape>1.5?'Widescreen · 16∶9':'Standard · 4∶3'}</p>
      <h3>Selected object</h3>
      <ObjectFields key={[selected,...doc.geometry.slice(10,14)].join()} doc={doc}/>
      <Recordings key={'r'+selected} doc={doc} slide={selected}/>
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

function Presentation({doc,presenter,exit}: {doc:LiveDocument;presenter:boolean;exit:()=>void}) {
  const dialog = useDialog(true);
  const [, , , total=1, current=0] = doc.geometry;
  const [speaker,setSpeaker]=useState(presenter);
  const [full,setFull]=useState(false);
  const [automatic,setAutomatic]=useState(true);
  // Leaving the show also leaves the full screen it asked for.
  const inFull=useRef(false);
  const fill=()=>{inFull.current=!inFull.current;setFull(inFull.current);doc.send('fullscreen');};
  useEffect(()=>()=>{if (inFull.current) doc.send('fullscreen');},[doc]);
  const look=(TRANSITIONS[doc.effects?.[current]?.transition ?? 0] ?? 'None').toLowerCase();
  function go(index:number) {
    if (!doc.busy && index>=0 && index<total) doc.send('part','',index);
  }
  const seconds=doc.effects?.[current]?.seconds ?? 0;
  useEffect(()=>{
    if (!automatic || !seconds || current+1>=total) return;
    const timer=window.setTimeout(()=>doc.send('part','',current+1),seconds*1000);
    return ()=>window.clearTimeout(timer);
  },[doc,automatic,seconds,current,total]);
  const shape=(doc.geometry[0] ?? 16)/(doc.geometry[1] ?? 9);
  const slide=shape>1.5?<img key={current} data-transition={look} src={picture(doc.png)} alt={'Slide '+(current+1)} />
      :<svg key={current} data-transition={look} className="lok-standard" viewBox="0 0 400 300" role="img" aria-label={'Slide '+(current+1)}>
        <image href={picture(doc.png)} width="400" height="300" preserveAspectRatio="none"/></svg>;
  return <dialog className="lok-show" ref={dialog} aria-label={speaker?'Presenter view':'Slide show'} onCancel={exit} onKeyDown={e=>{
    if (e.target instanceof HTMLMediaElement) return;
    if (e.key==='f' || e.key==='F') fill();
    if (e.key===' ' && !(e.target instanceof HTMLButtonElement)) { e.preventDefault(); go(current+1); }
    if (['ArrowRight','ArrowDown','PageDown','ArrowLeft','ArrowUp','PageUp','Home','End'].includes(e.key)) {
      e.preventDefault();
      if (e.key==='Home' || e.key==='End') go(e.key==='Home'?0:total-1);
      else go(current+(['ArrowRight','ArrowDown','PageDown'].includes(e.key)?1:-1));
    }
  }}>
    {speaker?<PresenterView doc={doc} look={slide} go={go}/>:slide}
    <nav>
      <button disabled={!current || doc.busy} onClick={()=>go(current-1)}>Previous</button>
      <span aria-live="polite">{current+1} / {total}</span>
      <button disabled={current+1>=total || doc.busy} onClick={()=>go(current+1)}>Next</button>
      <Recordings key={current} doc={doc} slide={current}/>
      {seconds>0 && <button aria-pressed={automatic} onClick={()=>setAutomatic(!automatic)}>{automatic?'Pause timings':'Use timings'}</button>}
      <button onClick={()=>setSpeaker(!speaker)}>{speaker?'Show slide only':'Presenter view'}</button>
      <button aria-pressed={full} onClick={fill}>{full?'Leave full screen':'Full screen'}</button>
      <button onClick={exit}>End show</button>
    </nav>
  </dialog>;
}

function Commands({doc,zoom,setZoom,actions,builder,pen,customise,view}: {view:View; pen:Pen; customise:()=>void; doc:LiveDocument; zoom:number; setZoom:(n:number)=>void;actions:React.ReactNode;
  builder: RefObject<HTMLDialogElement | null>}) {
  const [tab,setTab]=useState('Home');
  const [folded,setFolded]=useState(false);
  const preferences=usePreferences();
  const compact=!!preferences?.ribbon_compact;
  const [listing,setListing]=useState(false);
  const viewing=doc.mode==='view';
  const [chosenFamily,setFamily]=useState('');
  const [chosenSize,setPointSize]=useState(0);
  const [chosenStyle,setStyle]=useState('');
  const {selection}=doc;
  const family=selection.family ?? chosenFamily;
  const pointSize=selection.size===undefined ? chosenSize : Number(selection.size) || 0;
  const style=selection.style==='Default Paragraph Style'?'Standard':selection.style ?? chosenStyle;
  function pressed(op:string) {
    const field=doc.kind==='sheets' && ['left','right','center'].includes(op)
      ? 'cell'+op.charAt(0).toUpperCase()+op.slice(1) : op;
    return selection[field]==='true'?true:selection[field]==='false'?false:undefined;
  }
  const openTab=(name:string)=>{setTab(name);setFolded(false);setSearch(false);};
  const [present,setShow]=useState<''|'show'|'presenter'>('');
  const setPresent=(on:boolean|'presenter')=>setShow(on==='presenter'?'presenter':on?'show':'');
  const [search,setSearch]=useState(false);
  const [query,setQuery]=useState('');
  const [replacement,setReplacement]=useState('');
  const [,,,count=1,current=0]=doc.geometry;
  const writer=doc.kind==='writer';
  const slides=doc.kind==='slides';
  const context=selection.context ?? '';
  const invalid=doc.kind==='sheets' && !/^[\w ]{1,128}$/.test(replacement);
  useEffect(()=>{
    function key(e:KeyboardEvent) {
      if (e.isComposing || present || document.querySelector('[role=alertdialog],dialog[open]')) return;
      if (slides && e.key==='F5') { e.preventDefault(); setPresent(true); }
      if (!e.metaKey && !e.ctrlKey) return;
      if (e.key==='p') { e.preventDefault(); if (!doc.busy) doc.send('print'); }
      if (e.key==='f') { e.preventDefault(); setFolded(false); setTab('Home'); setSearch(true); }
    }
    window.addEventListener('keydown',key);
    return ()=>window.removeEventListener('keydown',key);
  },[doc,slides,present]);
  const sheets=doc.kind==='sheets';
  // The last two appear only while a table or a shape is selected in the document.
  const tabs=['File','Home','Insert','Draw',
    ...(writer?['Design','Layout','References','Mailings','Review']:sheets?['Layout','Formulas','Data','Review']
      :['Design','Transitions','Animations','Slide Show']),
    'View','Help'].filter(name=>!preferences?.ribbon_hidden?.includes(name));
  if (context==='Table') tabs.push('Table Tools');
  if (['Draw','DrawLine','TextObject','Graphic'].includes(context)) tabs.push('Shape Format');
  const active=tabs.includes(tab)?tab:'Home';
  const bar=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    bar.current?.querySelector('[aria-selected=true]')?.scrollIntoView?.({block:'nearest',inline:'nearest'});
  },[active,tabs.length]);
  const unknown=!doc.effects;
  // Notes, sections and timings show in several places, so they are read once the slides have changed.
  const idle=!doc.busy;
  useEffect(()=>{if (slides && unknown && idle && doc.id) doc.send('effects');},[doc,slides,unknown,idle]);
  const effect=doc.effects?.[current];
  const people=readPeople(doc.people ?? '');
  const group=(title:string,children:React.ReactNode)=><div className="rb-group" role="group" aria-label={title}>
    <div className="rb-body">{children}</div><span className="rb-caption">{title}</span>
  </div>;
  function button(op:string,label:string,mode='icon',action=()=>doc.send(op),disabled=false) {
    return <button type="button" className={'rb-button rb-'+mode} data-op={op} aria-label={label}
      title={tip(op,['cut','copy','paste'].includes(op)?label+' within this document':label)} aria-keyshortcuts={ariaKeys(op)}
      aria-pressed={pressed(op)} disabled={disabled || unavailable(doc,op)} onClick={action}>
      {mode!=='text' && <RibbonIcon name={op}/>}{mode!=='icon' && label}
    </button>;
  }
  const sizes=Array.from({length:91},(_,i)=>i+6);
  function resize(n:number) {
    const size=Math.max(6,Math.min(96,Math.round(n)));
    setPointSize(size);doc.send('size','',size);
  }
  const mark=(op:string,label:string,letter:string)=><button className="rb-button rb-letter" data-op={op}
    aria-pressed={pressed(op)} aria-label={label} title={tip(op,label)} aria-keyshortcuts={ariaKeys(op)} onClick={()=>doc.send(op)}>{letter}</button>;
  const open=(dialog:View['dialog'])=>()=>view.set({dialog});
  const toggleSide=(side:View['side'])=>()=>view.set({side:view.side===side?'':side});
  const menu=(op:string,label:string,items:readonly (readonly [string,()=>void])[],mode:'big'|'line'|'icon'='big')=>
    <RibbonMenu op={op} label={label} mode={mode}>{close=><MenuItems close={close} items={items}/>}</RibbonMenu>;
  const amount=(op:string,label:string,question:string,action:string,run:(n:number)=>void,mode:'big'|'line'='line')=>
    <RibbonMenu op={op} label={label} mode={mode}>{close=><Ask label={question} action={action} limit={6} pattern={/^\d{1,4}(\.\d)?$/}
      submit={value=>{close();run(Number(value));}}/>}</RibbonMenu>;
  const palette=(op:string,label:string,none?:string,hidden=false)=>!hidden && <RibbonMenu op={op} label={label} mode={op==='shapefill'?'big':'icon'}>
    {close=><Colours none={none} choose={i=>{close();doc.send(op,'',i);}}/>}</RibbonMenu>;
  const font=group('Font',<div>
    <div className="rb-row">
      <div className="rb-font"><RibbonMenu op="font" label="Font family" text={family || 'Font family'}>{close=>fonts.map(f=>
        <button type="button" className="rb-item" key={f} aria-pressed={f===family} style={{fontFamily:`"${f}", ${LOOKS[f] ?? 'sans-serif'}`}}
          onClick={()=>{close();setFamily(f);doc.send('font',f);}}>{f}{f==='Kohinoor Devanagari' && ' · हिन्दी'}</button>)}</RibbonMenu></div>
      <select aria-label="Font size" value={pointSize || ''} onChange={e=>resize(+e.target.value)}>
        <option value="" disabled>Size</option>{sizes.map(n=><option key={n}>{n}</option>)}
      </select>
      {button('up','Increase font size','icon',()=>resize((pointSize||12)+1),pointSize>=96)}
      {button('down','Decrease font size','icon',()=>resize((pointSize||12)-1),pointSize>0 && pointSize<=6)}
    </div>
    <div className="rb-row">
      {mark('bold','Bold','B')}{mark('italic','Italic','I')}{mark('underline','Underline','U')}
      {mark('strike','Strike','ab')}{mark('subscript','Subscript','x₂')}{mark('superscript','Superscript','x²')}
      {button('clearformat','Clear formatting')}
      {writer && button('painter','Copy the look: choose text, press this, then drag over other text')}
      {writer && menu('charspace','Character spacing',[['Normal',()=>doc.send('spacing','',0)],['Tight',()=>doc.send('spacing','',1)],
        ['Loose',()=>doc.send('spacing','',2)],['Wide',()=>doc.send('spacing','',3)],['Very wide',()=>doc.send('spacing','',4)]],'icon')}
      {palette(doc.kind==='sheets'?'fill':'highlight',doc.kind==='sheets'?'Fill colour':'Text highlight',doc.kind==='sheets'?'No fill':'No highlight',slides)}
      {palette('color','Font colour')}
      {writer && <RibbonMenu op="upper" label="Change case" mode="icon">{close=><MenuItems close={close} items={[
        ['UPPERCASE',()=>doc.send('upper')],['lowercase',()=>doc.send('lower')],['Capitalise Each Word',()=>doc.send('titlecase')]]}/>}</RibbonMenu>}
      {sheets && <RibbonMenu op="borders" label="Borders" mode="icon">{close=><MenuItems close={close} items={[
        ['All borders',()=>doc.send('borders','',1)],['Outside borders',()=>doc.send('borders','',2)],['No border',()=>doc.send('borders','',0)]]}/>}</RibbonMenu>}
    </div>
  </div>);
  const lineSpacing=<RibbonMenu op="spacing" label="Line and paragraph spacing" mode="icon">{close=><MenuItems close={close} items={[
    ['Single',()=>doc.send('single')],['1.5 lines',()=>doc.send('onehalf')],['Double',()=>doc.send('double')],
    ['More space between paragraphs',()=>doc.send('paragraphmore')],['Less space between paragraphs',()=>doc.send('paragraphless')]]}/>}</RibbonMenu>;
  const alignment=group(sheets?'Alignment':'Paragraph',<div>
    <div className="rb-row">
      {sheets ? <>{button('top','Align top')}{button('middle','Align middle')}{button('bottom','Align bottom')}{button('wrap','Wrap text','line')}</> :
        <>{button('bullets','Bullet list')}{button('numbers','Numbered list')}
        {writer && <>{menu('levels','List level',[['Lower level',()=>doc.send('demote')],['Higher level',()=>doc.send('promote')]],'icon')}
          {button('outdent','Decrease indent')}{button('indent','Increase indent')}</>}</>}
    </div>
    <div className="rb-row">
      {button('left','Align left')}{button('center','Centre')}{button('right','Align right')}
      {writer && button('justify','Justify')}
      {writer && lineSpacing}
      {writer && button('marks','Show paragraph marks')}
      {writer && <RibbonMenu op="fill" label="Paragraph shading" mode="icon">{close=><Colours none="No shading" choose={i=>{close();doc.send('shade','',i);}}/>}</RibbonMenu>}
      {writer && menu('borders','Paragraph borders',[['Box',()=>doc.send('paraborder','',1)],['Line below',()=>doc.send('paraborder','',2)],
        ['Lines above and below',()=>doc.send('paraborder','',3)],['No border',()=>doc.send('paraborder','',0)]],'icon')}
      {sheets && button('merge','Merge cells','line')}
    </div>
  </div>);
  const editing=group('Editing',<div>
    {button('find',slides?'Find':'Find and replace','line',()=>setSearch(!search))}
    {button('all','Select all','line')}
  </div>);
  const layout=group('Slide layout',<div className="rb-row">
    {(['Title','Content','Two columns','Title only','Blank']).map((label,i)=>
      <button className="rb-layout" key={label} onClick={()=>doc.send('layout','',[0,1,3,19,20][i] ?? 1)}>
        <svg viewBox="0 0 64 36" aria-hidden="true"><rect width="64" height="36" fill="white"/>
          {i!==4 && <path d="M5 5H59V10H5Z" fill="#9d6649"/>}
          {i<3 && <path fill="#eac2ac" d={['M12 15H52V20H12Z','M5 14H59V31H5Z','M5 14H30V31H5ZM34 14H59V31H34Z'][i]}/>}
        </svg>{label}
      </button>)}
  </div>);
  const ordering=group('Slides',<>
    {button('newslide','New slide','big')}
    <div>{button('duplicate','Duplicate','line')}{button('delete','Delete slide','line',()=>doc.send('delete'),count<=1)}</div>
    <div>{button('up','Move up','line',()=>doc.send('up'),!current || doc.busy)}
      {button('down','Move down','line',()=>doc.send('down'),current+1>=count || doc.busy)}</div>
    <RibbonMenu op="section" label="Section" mode="big">{close=><><Ask label="Name of the section that starts here" action="Set" limit={40}
      initial={effect?.section ?? ''} submit={name=>{close();doc.send('sections',name,current);}}/>
      {effect?.section && <MenuItems close={close} items={[['Remove this section',()=>doc.send('sections','',current)]]}/>}</>}</RibbonMenu>
  </>);
  const show=group('Slide show',<>{button('present','Present','big',()=>setPresent(true))}
    {button('presenter','Presenter view','big',()=>setPresent('presenter'))}{button('fullscreen','Full screen','big')}</>);
  const timing=group('Advance',<>{amount('timing','After seconds','Seconds before the next slide, 0 to wait for a click','This slide',n=>doc.send('timing','',Math.min(600,Math.round(n)),0),'big')}
    <p className="rb-note">{effect?.seconds?`This slide: ${effect.seconds} s`:'On click'}</p>
    <button type="button" className="rb-button rb-text" disabled={doc.busy || !effect} onClick={()=>doc.send('timing','',effect?.seconds ?? 0,1)}>Same for all slides</button></>);
  const sort=group('Sort and filter',<>
    <div>{button('sortup','Sort A–Z','text')}{button('sortdown','Sort Z–A','text')}</div>
    {button('filter','AutoFilter','big')}{button('advanced','Advanced filter','big',open('filter'))}
  </>);
  const number=group('Number',<div>
    <div className="rb-row">{mark('currency','Currency','¤')}{mark('percent','Percent','%')}{mark('thousands','Thousands separator',',')}{button('dateformat','Date format','text')}{button('timeformat','Time format','text')}</div>
    <div className="rb-row">{mark('decimalup','Add decimal','+.0')}{mark('decimaldown','Remove decimal','−.0')}{button('general','General','text')}</div>
  </div>);
  const styles=group('Styles',<div className="rb-row">
    {['Standard','Title','Heading 1','Heading 2','Subtitle','Text Body'].map(name=>
      <button key={name} className="rb-style" aria-pressed={style===name} onClick={()=>{
        setStyle(name);doc.send('style',name);
      }}>{name==='Standard'?'Normal':name}</button>)}
  </div>);
  const clipboard=group('Clipboard',<>
    {button('paste','Paste','big')}
    <div>{button('cut','Cut','line')}{button('copy','Copy','line')}</div>
  </>);
  const shapes=<RibbonMenu op="shapes" label="Shapes" mode="big">{close=>
    <MenuItems close={close} items={[...SHAPES,...(slides?[['connector','Connector'] as const]:[])].map(([op,label])=>[label,()=>doc.send(op)] as const)}/>}</RibbonMenu>;
  const icons=menu('heart','Icons',ICONS.map(([op,label])=>[label,()=>doc.send(op)] as const));
  const table=group('Tables',<RibbonMenu op="table" label="Table" mode="big" disabled={writer && context.startsWith('Draw')}>{close=>
    <TableGrid choose={(columns,rows)=>{close();doc.send('table','',columns,rows);}}/>}</RibbonMenu>);
  const symbols=group('Symbols',<RibbonMenu op="symbol" label="Symbol" mode="big">{close=><div className="rb-symbols">
    {Array.from(SYMBOLS).map(item=><button type="button" key={item} aria-label={'Insert '+item} onClick={()=>{close();doc.send('text',item);}}>{item}</button>)}
  </div>}</RibbonMenu>);
  const pageNumber=(where:'header'|'footer')=>{doc.send(where);doc.send('to'+where);doc.send('pagenumber');};
  const headerFooter=group('Header & footer',<>
    {button('header','Header','big',()=>{doc.send('header');doc.send('toheader');})}
    {button('footer','Footer','big',()=>{doc.send('footer');doc.send('tofooter');})}
    <RibbonMenu op="pagenumber" label="Page number" mode="big">{close=><MenuItems close={close} items={[
      ['Top of page',()=>pageNumber('header')],['Bottom of page',()=>pageNumber('footer')],
      ['At the cursor',()=>doc.send('pagenumber')],['Number of pages at the cursor',()=>doc.send('pagecount')]]}/>}</RibbonMenu>
  </>);
  const comments=group('Comments',<RibbonMenu op="comment" label="New comment" mode="big">{close=>
    <Ask label="Comment" action="Add" limit={500} submit={text=>{close();doc.send('comment',text);doc.send('key','Escape');}}/>}</RibbonMenu>);
  const margins=<RibbonMenu op="margins" label="Margins" mode="big">{close=><MenuItems close={close} items={[
    ['Normal (2.54 cm)',()=>doc.send('margins','',0)],['Narrow (1.27 cm)',()=>doc.send('margins','',1)],
    ['Moderate (1.91 cm sides)',()=>doc.send('margins','',2)],['Wide (5.08 cm sides)',()=>doc.send('margins','',3)]]}/>}</RibbonMenu>;
  const gallery=(names:string[],op:string,icon:string,chosen:number|undefined,run:(i:number)=>void)=>names.map((name,i)=>
    <button type="button" key={name} data-op={op} className="rb-button rb-big" aria-pressed={chosen===i} disabled={doc.busy}
      onClick={()=>run(i)}><RibbonIcon name={i?icon:'none'}/>{name}</button>);
  const objects=effect?.animations ?? 0;
  const finishPen=()=>{doc.send('ink',inkText(pen.strokes),pen.colour,pen.width);pen.set({on:false,strokes:[]});};
  const drawing=<>
    {group('Pen',<>
      <button type="button" className="rb-button rb-big" data-op="pen" aria-pressed={pen.on} disabled={pen.strokes.length>0}
        onClick={()=>pen.set({on:!pen.on})}><RibbonIcon name="pen"/>Pen</button>
      <RibbonMenu op="color" label="Pen colour" mode="big">{close=><Colours choose={i=>{close();pen.set({colour:i});}}/>}</RibbonMenu>
      <div className="rb-row">{PEN_WIDTHS.map(([name],i)=><button type="button" key={name} className="rb-button rb-text"
        aria-pressed={pen.width===i} onClick={()=>pen.set({width:i})}>{name}</button>)}</div>
    </>)}
    {group('Your drawing',<>
      <button type="button" className="rb-button rb-big" disabled={!pen.strokes.length || doc.busy} onClick={finishPen}>
        <RibbonIcon name="accept"/>Add drawing</button>
      <div><button type="button" className="rb-button rb-line" disabled={!pen.strokes.length}
          onClick={()=>pen.set({strokes:pen.strokes.slice(0,-1)})}><RibbonIcon name="undo"/>Remove last line</button>
        <button type="button" className="rb-button rb-line" disabled={!pen.strokes.length}
          onClick={()=>pen.set({on:false,strokes:[]})}><RibbonIcon name="reject"/>Discard</button></div>
    </>)}
    {group('Shapes',shapes)}
    <p>{pen.on?'Draw on the page, then choose Add drawing.':'Choose Pen to draw with the mouse or trackpad.'}</p>
  </>;
  const rowsColumns=<>
    {!sheets && button('rowabove','Row above','line')}{!sheets && button('addrow','Row below','line')}
    {!sheets && button('columnleft','Column left','line')}{!sheets && button('addcolumn','Column right','line')}
  </>;
  const cells=group('Cells',<>
    <RibbonMenu op="addrow" label="Insert" mode="big">{close=><MenuItems close={close} items={[
      ['Row above',()=>doc.send('rowabove')],['Row below',()=>doc.send('addrow')],
      ['Column left',()=>doc.send('columnleft')],['Column right',()=>doc.send('addcolumn')]]}/>}</RibbonMenu>
    <RibbonMenu op="deleterow" label="Delete" mode="big">{close=><MenuItems close={close} items={[
      ['Delete rows',()=>doc.send('deleterow')],['Delete columns',()=>doc.send('deletecolumn')],
      ['Clear contents',()=>doc.send('clearcells')]]}/>}</RibbonMenu>
    <div>{amount('rowheight','Row height','Height in centimetres','Set',n=>doc.send('rowheight','',Math.round(n*1000)))}
      {amount('colwidth','Column width','Width in centimetres','Set',n=>doc.send('colwidth','',Math.round(n*1000)))}</div>
    <RibbonMenu op="worksheet" label="Format" mode="big">{close=><>
      <MenuItems close={close} items={[['Fit column width',()=>doc.send('fitcolumns')],['Fit row height',()=>doc.send('fitrows')],
        ...(current>0?[['Move worksheet left',()=>doc.send('movesheet','',current)] as const]:[]),
        ...(current+1<doc.sheets.length?[['Move worksheet right',()=>doc.send('movesheet','',current+3)] as const]:[]),
        ...(doc.sheets.length<30?[['Copy worksheet',()=>doc.send('copysheet')] as const]:[]),
        ...(doc.sheets.length>1?[['Delete worksheet',()=>doc.send('removesheet','',current+1)] as const]:[])]}/>
      <Ask label="Worksheet name" action="Rename" limit={31} pattern={SHEET_NAME} initial={doc.sheets[current] ?? ''}
        submit={name=>{close();doc.send('renamesheet',name,current+1);}}/>
    </>}</RibbonMenu>
  </>);
  const sum=group('Function library',<>
    {button('formula','Insert function','big',()=>builder.current?.showModal(),!!doc.cell || doc.busy)}
    <p className="rb-note">For any other function, type the formula<br/>in the cell, such as =IF(A1&gt;5,"Yes","No").</p>
  </>);
  const names=group('Named ranges',<RibbonMenu op="nameit" label="Name this range" mode="big">{close=>
    <Ask label={'Name for '+(selection.address ?? 'the chosen cells')} action="Add name" limit={40} pattern={/^(?:[A-Za-z_]|[\u0900-\u097f])(?:[A-Za-z0-9_]|[\u0900-\u097f])*$/u}
      submit={name=>{close();doc.send('nameit',name);}}/>}</RibbonMenu>);
  const filling=group('Fill',<>{menu('filldown','Fill',[['Down',()=>doc.send('filldown')],['Right',()=>doc.send('fillright')],['Series, adding 1',()=>doc.send('fillseries','',1,0)],
      ['Like the examples',()=>doc.send('filllike')]])}
    <div>{amount('fillseries','Series','Add to each next cell','Fill down',n=>doc.send('fillseries','',Math.max(1,Math.round(n)),0))}
    <RibbonMenu op="autofill" label="Continue to…" mode="line">{close=><Ask label="Last cell, such as A12" action="Fill" limit={10} pattern={/^[A-Za-z]{1,3}[1-9]\d{0,6}$/}
      submit={cell=>{close();doc.send('autofill',cell.toUpperCase());}}/>}</RibbonMenu></div></>);
  const dataTools=group('Data tools',<>{button('validation','Data validation','big',open('validation'))}<PickFromList doc={doc}/>
    <div>{button('dedupe','Remove duplicates','line')}{menu('splittext','Text to columns',['Comma','Space','Semicolon','Dash','Slash'].map((name,i)=>
      ['At each '+name.toLowerCase(),()=>doc.send('splittext','',i)] as const),'line')}</div></>);
  const charts=group('Charts',<>{button('chart','Chart','big',open('chart'))}{sheets && button('pivot','Pivot table','big',open('pivot'))}</>);
  const pageSetup=(papers:boolean)=>group('Page setup',<>
    <RibbonMenu op="orientation" label="Orientation" mode="big">{close=>{
      const [w=1,h=1]=doc.geometry;
      const short=Math.min(w,h);
      const [,narrow,tall]=short<10000?PAPERS[2]:short<12600?PAPERS[0]:PAPERS[1];
      return <MenuItems close={close} items={[['Portrait',()=>doc.send('paper','',narrow,tall)],['Landscape',()=>doc.send('paper','',tall,narrow)]]}/>;
    }}</RibbonMenu>
    {margins}
    {papers && <RibbonMenu op="paper" label="Size" mode="big">{close=>
      <MenuItems close={close} items={PAPERS.map(([name,w,h])=>[name,()=>doc.send('paper','',w,h)] as const)}/>}</RibbonMenu>}
    <RibbonMenu op="columns" label="Columns" mode="big">{close=><MenuItems close={close} items={[
      ['One',()=>doc.send('columns','',1)],['Two',()=>doc.send('columns','',2)],['Three',()=>doc.send('columns','',3)]]}/>}</RibbonMenu>
    {menu('breaks','Breaks',[['Page break',()=>doc.send('pagebreak')],['New section, pages count from 1',()=>doc.send('section')],
      ['Two columns from here',()=>doc.send('columnsection','',2)],['Three columns from here',()=>doc.send('columnsection','',3)]])}
  </>);
  const slideSize=group('Customise',<RibbonMenu op="slidesize" label="Slide size" mode="big">{close=><MenuItems close={close} items={[
    ['Widescreen (16:9)',()=>doc.send('slidesize','',28000,15750)],['Standard (4:3)',()=>doc.send('slidesize','',25400,19050)]]}/>}</RibbonMenu>);
  const print=<>{button('print','Print','big',()=>doc.send('print'),doc.busy)}{button('preview','Print preview','big',open('preview'),doc.busy)}</>;
  const looks=group('Themes',<>{menu('theme','Themes',THEMES.map(([name,colour,pair])=>[name,()=>doc.send('dress','',colour,pair)] as const))}
    {menu('palette','Colours',PALETTES.map((name,i)=>[name,()=>doc.send('dress','',i+1,0)] as const))}
    {menu('font','Fonts',FONT_PAIRS.map((name,i)=>[name,()=>doc.send('dress','',0,i+1)] as const))}</>);
  const backdrop=group('Background',<><RibbonMenu op="fill" label="Slide colour" mode="big">{close=><Colours none="No colour" choose={i=>{close();doc.send('background','',i,0);}}/>}</RibbonMenu>
    <RibbonMenu op="fill" label="All slides" mode="big">{close=><Colours none="No colour" choose={i=>{close();doc.send('background','',i,1);}}/>}</RibbonMenu></>);
  const masters=group('Every slide',<>{button('master','Slide master','big',open('master'))}
    {menu('pagenumber','Slide numbers',[['Show on every slide',()=>doc.send('slidenumbers','',1)],['Remove',()=>doc.send('slidenumbers','',0)]])}</>);
  return <div className="office-ribbon" onChange={event=>{
    if (event.target instanceof HTMLSelectElement) document.querySelector<HTMLTextAreaElement>('.lok-input')?.focus({preventScroll:true});
  }} data-compact={compact} onMouseDown={e=>{
    if ((e.target as HTMLElement).closest('button') && !(e.target as HTMLElement).closest('dialog')) e.preventDefault();
  }}>
    <div ref={bar} className="rb-tabs" role="tablist" aria-label="Ribbon">
      {tabs.map((name,i)=><button role="tab" key={name} aria-selected={active===name} tabIndex={active===name?0:-1}
        data-context={['Table Tools','Shape Format'].includes(name) || undefined}
        aria-controls="rb-panel" onKeyDown={e=>{
          if (!['ArrowLeft','ArrowRight','Home','End'].includes(e.key)) return;
          const index=e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowLeft'?-1:1)+tabs.length)%tabs.length;
          e.preventDefault();
          openTab(tabs[index] ?? 'Home');
          e.currentTarget.parentElement?.querySelectorAll('button')[index]?.focus();
        }} onClick={()=>openTab(name)}>{name}</button>)}
      <div className="rb-end">
        {button(folded?'expand':'collapse',folded?'Expand ribbon':'Collapse ribbon','icon',()=>setFolded(!folded))}
      </div>
    </div>
    <div id="rb-panel" role="tabpanel" aria-label={active} hidden={folded} className="lok-tools">
      <RibbonRow key={active}><fieldset className="rb-set" disabled={viewing && !['File','View','Help'].includes(active)}>
      {active==='Home' && <>{clipboard}{slides && ordering}{font}{alignment}
        {writer && styles}{sheets && <>{number}{cells}</>}{slides && group('Drawing',<>{shapes}{palette('shapefill','Shape fill')}</>)}{editing}</>}
      {active==='File' && <>{group('Document',actions)}{group('Output',print)}
        {group('Local files',<><a href="#/recent">Recent</a><a href="#/recovery">Recovery</a></>)}
        {group('Templates',<><RibbonMenu op="template" label="Save as template" mode="big" disabled={doc.busy}>{close=>
          <Ask label="Template name" action="Save template" limit={60} submit={name=>{close();doc.send('savetemplate',name);}}/>}</RibbonMenu>
          <a href="#/templates">All templates</a></>)}</>}
      {active==='Draw' && drawing}
      {active==='Insert' && <>{slides && ordering}{!sheets && table}
        {group('Illustrations',<>{button('image','Insert image','big')}{shapes}{icons}</>)}
        {!writer && charts}
        {slides && group('Text and media',<>{button('textbox','Text box','big')}{button('media','Sound or video','big')}</>)}
        {writer && <>{group('Links',button('link','Link','big',open('link')))}{headerFooter}{group('Text',<RibbonMenu op="textbox" label="Text box" mode="big">{close=>
          <Ask label="Text in the box" action="Insert" limit={500} submit={text=>{close();doc.send('boxed',text);}}/>}</RibbonMenu>)}{comments}
          {group('Equations',button('equation','Equation','big',open('equation')))}</>}{symbols}{writer && group('Pages',button('pagebreak','Page break','big'))}</>}
      {active==='Design' && writer && <>{styles}{group('Page background',<RibbonMenu op="watermark" label="Watermark" mode="big">{close=><>
        <MenuItems close={close} items={[['DRAFT',()=>doc.send('watermark','DRAFT')],['CONFIDENTIAL',()=>doc.send('watermark','CONFIDENTIAL')]]}/>
        <Ask label="Your own text" action="Add" limit={30} pattern={WATERMARK} submit={text=>{close();doc.send('watermark',text);}}/>
      </>}</RibbonMenu>)}{group('Page look',<><RibbonMenu op="fill" label="Page colour" mode="big">{close=><Colours none="No colour" choose={i=>{close();doc.send('pagecolour','',i);}}/>}</RibbonMenu>
        {menu('borders','Page borders',[['Single line',()=>doc.send('pageborder','',1)],['Double line',()=>doc.send('pageborder','',2)],['No border',()=>doc.send('pageborder','',0)]])}</>)}</>}
      {active==='Design' && slides && <>{looks}{backdrop}{masters}{layout}{slideSize}</>}
      {active==='Layout' && writer && <>{pageSetup(true)}{alignment}</>}
      {active==='Layout' && sheets && group('Page setup',<RibbonMenu op="orientation" label="Page setup" mode="big">{close=>
        <MenuItems close={close} items={['Portrait','Landscape'].flatMap((way,x)=>['normal','narrow','wide'].map((size,y)=>
          [`${way}, ${size} margins`,()=>doc.send('sheetpage','',x,y)] as const))}/>}</RibbonMenu>)}
      {active==='Mailings' && <>
        {group('Recipients',<button type="button" className="rb-button rb-big" onClick={()=>setListing(true)}>
          <RibbonIcon name="recipients"/>{people.count?`${people.count} on the list`:'Choose recipients'}</button>)}
        {group('Fields',<RibbonMenu op="field" label="Insert field" mode="big" disabled={!people.count || !!people.problem}>{close=>
          <MenuItems close={close} items={people.fields.map(name=>[name,()=>doc.send('text','«'+name+'»')] as const)}/>}</RibbonMenu>)}
        {group('Finish',<button type="button" className="rb-button rb-big" disabled={doc.busy || !people.count || !!people.problem}
          onClick={()=>doc.send('merge',doc.people)}><RibbonIcon name="merge_letters"/>Letters to PDF</button>)}
        <p>Write one letter with fields such as «Name». You get one PDF with a letter for each person.</p></>}
      {active==='Transitions' && <>{group('Transition to this slide',gallery(TRANSITIONS,'transition','transition',effect?.transition,i=>doc.send('transition','',i,0)))}
        {group('Timing',<button type="button" className="rb-button rb-big" disabled={doc.busy || !effect}
          onClick={()=>doc.send('transition','',effect?.transition ?? 0,1)}><RibbonIcon name="copy"/>Apply to all slides</button>)}
        {timing}{group('Preview',button('present','Present','big',()=>setPresent(true)))}</>}
      {active==='Animations' && <>{group('Animate everything on this slide',gallery(ANIMATIONS,'animate','animate',undefined,i=>doc.send('animate','',i)))}
        <p>{effect?objects?`${objects} ${objects===1?'object is':'objects are'} animated on this slide.`:'Nothing on this slide is animated.':'Reading the slides…'}<br/>
          Animations play in PowerPoint and LibreOffice. The slide show here displays the complete slide.</p></>}
      {active==='References' && <>{group('Table of contents',<>{button('toc','Contents','big')}{button('navigation','Navigation','big',toggleSide('navigation'))}</>)}
        {group('Citations',button('citations','Citations','big',toggleSide('citations')))}{group('Footnotes',<>{button('footnote','Footnote','big')}{button('endnote','Endnote','big')}</>)}
        <p>A note opens at the bottom of the page. Type it, then click in the text to carry on.</p></>}
      {active==='Review' && sheets && group('Protect',<>{button('protect','Protect sheet','big',()=>doc.send('protect','',1))}
        {button('unprotect','Unprotect sheet','big',()=>doc.send('protect','',0))}<p className="rb-note">Stops changes by mistake.<br/>It has no password.</p></>)}
      {active==='Review' && writer && <>{group('Proofing',button('spelling','Spelling','big',toggleSide('spelling')))}{comments}{group('Tracking',<button type="button" className="rb-button rb-big" data-op="track"
        aria-label="Track changes" title="Track changes" aria-pressed={selection.track==='true'}
        onClick={()=>doc.send('track','',selection.track==='true'?0:1)}><RibbonIcon name="track"/>Track changes</button>)}
        {group('Changes',<>{button('accept','Accept all','big')}{button('reject','Reject all','big')}</>)}</>}
      {active==='Table Tools' && <>{table}{group('Rows and columns',<div className="rb-pairs">{rowsColumns}</div>)}
        {group('Delete',<div className="rb-pairs">{button('deleterow','Delete row','line')}{button('deletecolumn','Delete column','line')}
          {button('deletetable','Delete table','line')}</div>)}</>}
      {active==='Formulas' && <>{sum}{names}{number}</>}
      {active==='Shape Format' && <>{group('Insert shapes',<>{shapes}{slides && button('textbox','Text box','big')}</>)}
        {group('Shape styles',palette('shapefill','Shape fill'))}
        {group('Arrange',<>{button('front','Bring to front','big')}{button('back','Send to back','big')}
          {slides && <div>{button('forward','Forward','line')}{button('backward','Backward','line')}</div>}
          {slides && <RibbonMenu op="arrange" label="Align" mode="big">{close=><MenuItems close={close} items={[
            ['Left',()=>doc.send('objectleft')],['Centre',()=>doc.send('objectcenter')],['Right',()=>doc.send('objectright')]]}/>}</RibbonMenu>}
          {slides && <div>{button('group','Group','line')}{button('ungroup','Ungroup','line')}</div>}</>)}</>}
      {active==='Data' && sheets && <>{sort}{filling}{dataTools}{group('Look',button('rule','Conditional formatting','big',open('rule')))}{editing}</>}
      {active==='Slide Show' && <>{show}{timing}{ordering}<p>Arrow keys or Space change the slide, F fills the screen, Escape ends the show.</p></>}
      {active==='View' && <>{group('Zoom',<>
        {button('minus','Zoom out','text',()=>setZoom(zoom-10),zoom<=60)}
        {button('reset',zoom+'%','text',()=>setZoom(100))}
        {button('plus','Zoom in','text',()=>setZoom(zoom+10),zoom>=160)}</>)}
        {!slides && group('Show',writer?<>{button('marks','Paragraph marks','big')}
          <button type="button" className="rb-button rb-big" aria-pressed={view.ruler} onClick={()=>view.set({ruler:!view.ruler})}><RibbonIcon name="ruler"/>Ruler</button>
          <button type="button" className="rb-button rb-big" aria-pressed={view.side==='navigation'} onClick={toggleSide('navigation')}><RibbonIcon name="navigation"/>Navigation</button></>
          :<>{button('freeze','Freeze panes','big')}
          <button type="button" className="rb-button rb-big" aria-pressed={view.split} onClick={()=>view.set({split:!view.split})}><RibbonIcon name="split"/>Split view</button></>)}
        {group('Window',button('fullscreen','Full screen','big'))}
        {group('Output',print)}{group('Ribbon',<>
          <button type="button" className="rb-button rb-big" aria-pressed={compact} disabled={!preferences}
            onClick={()=>void savePreferences({ribbon_compact:!currentPreferences()?.ribbon_compact})}><RibbonIcon name="collapse"/>Compact</button>
          <button type="button" className="rb-button rb-big" onClick={customise}><RibbonIcon name="customize"/>Customise</button></>)}
        {group('Appearance',<a href="#/settings">Settings</a>)}</>}
      {active==='Help' && <>{group('Shortcuts',<p>{shortcut('⌘S Save · ⌘P Print · ⌘Z Undo · ⌘F Find · ⌘B ⌘I ⌘U Bold, italic, underline')}<br/>
        {!sheets && shortcut('⌘L ⌘E ⌘R Align left, centre, right · ')}{shortcut('⌘K Commands · ⇧⌘B Dashboard')}<br/>
        {shortcut('⌘V Paste plain text from other programs.')} Ribbon Cut, Copy and Paste work within this document.</p>)}
        {group('Recovery',<a href="#/recovery">Restore autosaves</a>)}</>}
      </fieldset></RibbonRow>
    </div>
    {listing && <PeopleDialog value={doc.people ?? ''} save={text=>{doc.people=text;}} close={()=>setListing(false)}/>}
    {search && <div className="lok-format lok-search" onKeyDown={e=>{
      if (e.key==='Escape') setSearch(false);
      if (e.key==='Enter' && !e.nativeEvent.isComposing && query.trim() && e.target instanceof HTMLInputElement)
        doc.send('find',query);
    }}>
      <input aria-label="Find text" autoFocus placeholder="Find" maxLength={180} value={query} onChange={e=>setQuery(e.target.value)} />
      {selection.search==='none' && <span role="status">Not found</span>}
      {!slides && !viewing && <><input aria-label="Replacement" placeholder="Replace with" maxLength={128} value={replacement}
        onChange={e=>setReplacement(e.target.value)} /></>}
      <button className="tool" disabled={doc.busy || !query.trim()} onClick={()=>doc.send('find',query)}>Find next</button>
      {!slides && !viewing && <button className="tool" disabled={doc.busy || !query.trim() || invalid}
        onClick={()=>doc.send('replace',query+'\n'+replacement)}>Replace all</button>}
      {invalid && !viewing && <small>Use A–Z, digits, spaces or underscore.</small>}
      <button className="tool" aria-label="Close search" onClick={()=>setSearch(false)}>×</button>
    </div>}
    {present && <Presentation doc={doc} presenter={present==='presenter'} exit={()=>setPresent(false)} />}
  </div>;
}

// The top bar appears in the same update as the editor. React asks again after that update, so the places in it are found.
const still=()=>()=>{};

export function LiveOffice({tab,draft}: {tab:Tab; draft:()=>void}) {
  const {doc,documents}=useLive(tab.kind);
  const [confirm,setConfirm]=useState(false);
  const [zoom,setZoom]=useState(100);
  const builder=useRef<HTMLDialogElement>(null);
  const pen=usePen();
  const [panels,setPanels]=useState({side:'',dialog:'',split:false,ruler:true} as Omit<View,'set'>);
  const view:View={...panels,set:change=>setPanels(now=>({...now,...change}))};
  const shut=()=>view.set({dialog:''});
  const host=useSyncExternalStore(still,()=>document.getElementById('office-quick'));
  const side=useSyncExternalStore(still,()=>document.getElementById('office-share'));
  const [choosing,setChoosing]=useState(false);
  const type=DOCUMENT_TYPES.find(t=>t.id===tab.kind);
  useEffect(()=>{if (!doc) openLive(tab);},[tab,doc]);
  function close() {
    if (!doc || doc.busy) return;
    leaveLive(doc);
    draft();
  }
  if (!doc) return <p role="status">Preparing editor…</p>;
  const [,,offset=0,parts=1,part=0,height=1]=doc.geometry;
  const page=Math.floor(offset/(doc.geometry[1] || 1));
  const panel=Math.floor((doc.geometry[14] || 0)/(doc.geometry[0] || 1));
  const modified = doc.dirty || !!doc.cell;
  const quick=<div className="rb-quick" data-module={tab.kind}>
    <span className="rb-mark" role="img" aria-label={type?.name}>{tab.kind==='writer'?'W':tab.kind==='sheets'?'S':'P'}</span>
    <button role="switch" aria-checked={doc.autosave} aria-label="AutoSave" className="rb-auto"
      title="Automatically keep encrypted recovery copies" onClick={()=>doc.toggleAutosave()}>
      AutoSave <span>{doc.autosave?'On':'Off'}</span>
    </button>
    <QuickAccess doc={doc} customise={()=>setChoosing(true)}/>
    <DocumentName doc={doc} modified={modified}/>
  </div>;
  const sharing=<div className="rb-side" data-module={tab.kind}><ModeSelect doc={doc}/><ShareMenu doc={doc}/></div>;
  const actions=(
      <div className="editor-actions">
        <button className="button-quiet" onClick={draft}>Draft editor</button>
        <button className="button-quiet" disabled={!doc.id || doc.busy || !!doc.cell}
          onClick={()=>doc.send('checkpoint')}>Save recovery copy</button>
        <button className="button" disabled={!doc.id || doc.busy} onClick={()=>doc.save()}>Save</button>
        <button className="button-quiet" disabled={!doc.id || doc.busy} onClick={()=>doc.send('save')}>Save as {type?.formats}</button>
        <button className="button-quiet" disabled={!doc.id || doc.busy} onClick={()=>doc.send('savecopy',doc.name.replace(/\.\w{4}$/,'')+' copy')}>Save a copy</button>
        {doc.id && <RibbonMenu op="save" label="Other formats" disabled={doc.busy}>{close=><MenuItems close={close}
          items={EXPORTS[doc.kind].map((name,i)=>[name,()=>doc.send('export',doc.name.replace(/\.\w{4}$/,''),i)] as const)}/>}</RibbonMenu>}
        <button className="button-quiet" disabled={!doc.id || doc.busy} onClick={()=>doc.send('pdf')}>Save as PDF</button>
        <button className="button-quiet" disabled={doc.busy} onClick={()=>modified?setConfirm(true):close()}>Close document</button>
      </div>
  );
  return <div className="editor-page rb-page"><div className="editor-stage mac-office lok" data-module={tab.kind}>
    {host ? createPortal(quick,host) : quick}
    {side ? createPortal(sharing,side) : sharing}
    {choosing && <CustomiseDialog close={()=>setChoosing(false)}/>}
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
    {doc.id ? <Commands doc={doc} zoom={zoom} setZoom={setZoom} actions={actions} builder={builder} pen={pen} view={view} customise={()=>setChoosing(true)} /> : actions}
    <div className="editor-area lok-area" data-kind={tab.kind}>
      {doc.id ? <>
        {tab.kind==='slides' && <Properties doc={doc} drawing={pen.strokes.length>0}/>}
        <div className="ed-stage"><Tile doc={doc} zoom={zoom} builder={builder} pen={pen} view={view} />
          {tab.kind==='slides' && <NotesPane key={part} doc={doc}/>}</div>
        {tab.kind==='writer' && view.side==='navigation' && <NavigationPanel doc={doc} close={()=>view.set({side:''})}/>}
        {tab.kind==='writer' && view.side==='spelling' && <SpellingPanel doc={doc} close={()=>view.set({side:''})}/>}
        {tab.kind==='writer' && view.side==='citations' && <SourcesPanel doc={doc} close={()=>view.set({side:''})}/>}
        {view.dialog==='preview' && <PreviewDialog doc={doc} close={shut}/>}
        {view.dialog==='equation' && <EquationDialog doc={doc} close={shut}/>}
        {view.dialog==='link' && <LinkDialog doc={doc} close={shut}/>}
        {view.dialog==='rule' && <RuleDialog doc={doc} close={shut}/>}
        {view.dialog==='validation' && <ValidationDialog doc={doc} close={shut}/>}
        {view.dialog==='pivot' && <PivotDialog doc={doc} close={shut}/>}
        {view.dialog==='filter' && <FilterDialog doc={doc} close={shut}/>}
        {view.dialog==='chart' && <ChartDialog doc={doc} close={shut}/>}
        {view.dialog==='master' && <MasterDialog doc={doc} close={shut}/>}
      </> : <div className="editor-placeholder" role="status">{doc.status}</div>}
    </div>
    <div className="mac-info">
      {tab.kind==='slides' ? <span>Slide {part+1} of {parts}</span> : <div>
        <button className="tool" disabled={!doc.id||page===0||pen.strokes.length>0} onClick={()=>doc.send('part','',page-1,panel)}>‹</button>
        {tab.kind==='writer'?'Page '+(page+1):'Row '+(doc.headers.rows.find(([,end])=>end*15>offset)?.[0] ?? page+1)}
        <button className="tool" disabled={!doc.id||pen.strokes.length>0||page>=(tab.kind==='sheets'?399:99)||(tab.kind==='writer' && offset+(doc.geometry[1] ?? 0)+10>=height)}
          onClick={()=>doc.send('part','',page+1,panel)}>›</button>
      </div>}
      <span role="status">{doc.status || (doc.busy?'Updating…':doc.cell?'Apply the cell to autosave':doc.recovery || (modified?'Unsaved changes · Save before quitting':'Ready'))}</span>
      <span>{doc.selection[tab.kind==='writer'?'words':'summary'] ?? ''}</span>
      <div className="rb-zoom">
        <button className="tool" aria-label="Zoom out" disabled={zoom<=60} onClick={()=>setZoom(zoom-10)}>−</button>
        <input type="range" aria-label="Zoom" min={60} max={160} step={10} value={zoom} onChange={e=>setZoom(Number(e.target.value))}/>
        <button className="tool" aria-label="Zoom in" disabled={zoom>=160} onClick={()=>setZoom(zoom+10)}>+</button>
        <span>{zoom}%</span>
      </div>
    </div>
    {confirm && <div className="editor-confirm" role="alertdialog" aria-label="Unsaved changes"><div className="panel p-5">
      <p>Discard live edits to {doc.name}? Existing autosaves stay in Recovery.</p>
      <button className="button-quiet" onClick={()=>setConfirm(false)}>Cancel</button>
      <button className="button" onClick={close}>Discard changes</button>
    </div></div>}
  </div></div>;
}
