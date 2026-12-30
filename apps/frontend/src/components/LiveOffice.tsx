import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react';
import { createPortal } from 'react-dom';
import { FormulaBuilder } from './formulas';
import { RibbonIcon } from './RibbonIcons';
import { DOCUMENT_TYPES } from '../lib/catalog';
import { leaveLive, openLive, useLive, type LiveDocument } from '../lib/macLive';
import type { Tab } from '../lib/macDrafts';
import './liveOffice.css';
import './officeRibbon.css';

const fonts = ['Liberation Serif','Liberation Sans','Arial','Times New Roman','Georgia','Helvetica','Courier New','Verdana','Kohinoor Devanagari'];
const keys = ['Enter','Backspace','Delete','ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Escape','Home','End'];
const shortcuts: Record<string,string> = { a:'all', b:'bold', i:'italic', u:'underline', z:'undo', s:'save', x:'cut', c:'copy' };
const picture = (png: string) => 'data:image/png;base64,' + png;

function Worksheets({doc}:{doc:LiveDocument}) {
  const [adding,setAdding]=useState(false);
  const [name,setName]=useState('');
  const active=doc.geometry[4] ?? 0;
  const duplicate=doc.sheets.some(item=>item.toLowerCase()===name.trim().toLowerCase());
  const valid=/^(?:[-a-zA-Z0-9_ ]|[\u0900-\u097f]){1,31}$/u.test(name.trim()) && !duplicate;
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

function Tile({doc, zoom}: {doc: LiveDocument; zoom: number}) {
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
  const composing = useRef(false);
  const [tw=1,th=1,offset=0,,, ,cx=0,cy=0,cw=0,ch=0,sx=0,sy=0,sw=0,sh=0,horizontal=0] = doc.geometry;
  const sheets = doc.kind === 'sheets';
  const imageSource = useMemo(()=>picture(doc.png),[doc.png]);
  const builder = useRef<HTMLDialogElement>(null);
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
    {sheets && <div className="mac-fx"><strong>{address || 'Cell'}</strong><i>ƒx</i>
      <input aria-label="Cell entry" placeholder="Type a value, then press Enter" value={blankEntry ? '' : cell || doc.selection.cell || ''}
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
          if (!navigator.clipboard) return setFeedback('Select the formula and press ⌘C.');
          void navigator.clipboard.writeText(value).then(()=>setFeedback('Copied'),()=>setFeedback('Select the formula and press ⌘C.'));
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
    <div className="lok-scroll" data-zoom={zoom}>
      <div className="lok-frame" data-kind={doc.kind}>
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
      <div className="lok-tile" data-kind={doc.kind} data-paper={tw<10000?"a5":tw<12600?"a4":"letter"} onContextMenu={e=>{
        e.preventDefault(); origin.current=[]; showMenu(e.clientX,e.clientY);
      }} onPointerDown={e=>{
        if (e.button!==0 || (e.ctrlKey && !e.metaKey)) {origin.current=[];return;}
        e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); origin.current=point(e);
      }} onPointerUp={click} onPointerCancel={()=>{origin.current=[];}}>
        <img draggable={false} alt={doc.kind+' · LibreOffice'} src={imageSource} />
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
            if (key==='ContextMenu' || (e.shiftKey && key==='F10')) {
              e.preventDefault();
              showMenu(window.innerWidth/2,window.innerHeight/2);
              return;
            }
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
      <Worksheets doc={doc}/>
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

function Commands({doc,zoom,setZoom,actions}: {doc:LiveDocument; zoom:number; setZoom:(n:number)=>void;actions:React.ReactNode}) {
  const [tab,setTab]=useState('Home');
  const [folded,setFolded]=useState(false);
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
      if (e.isComposing || present || document.querySelector('[role=alertdialog],dialog[open]')) return;
      if (slides && e.key==='F5') { e.preventDefault(); setPresent(true); }
      if (!e.metaKey && !e.ctrlKey) return;
      if (e.key==='p') { e.preventDefault(); if (!doc.busy) doc.send('print'); }
      if (!slides && e.key==='f') { e.preventDefault(); setFolded(false); setTab('Home'); setSearch(true); }
    }
    window.addEventListener('keydown',key);
    return ()=>window.removeEventListener('keydown',key);
  },[doc,slides,present]);
  const [cols,setCols]=useState(3);
  const [rows,setRows]=useState(3);

  const sheets=doc.kind==='sheets';
  const tabs=['File','Home','Insert',...(writer?['Design']:[]),...(sheets?['Data']:['Layout']),...(slides?['Slide Show']:[]),'View','Help'];
  const group=(title:string,children:React.ReactNode)=><div className="rb-group" role="group" aria-label={title}>
    <div className="rb-body">{children}</div><span className="rb-caption">{title}</span>
  </div>;
  function button(op:string,label:string,mode='icon',action=()=>doc.send(op),disabled=false) {
    return <button type="button" className={'rb-button rb-'+mode} data-op={op} aria-label={label}
      title={['cut','copy','paste'].includes(op)?label+' within this document':label}
      aria-pressed={pressed(op)} disabled={disabled} onClick={action}>
      {mode!=='text' && <RibbonIcon name={op}/>}{mode!=='icon' && label}
    </button>;
  }
  const sizes=Array.from({length:91},(_,i)=>i+6);
  function resize(n:number) {
    const size=Math.max(6,Math.min(96,Math.round(n)));
    setPointSize(size);doc.send('size','',size);
  }
  const mark=(op:string,label:string,letter:string)=><button className="rb-button rb-letter" data-op={op}
    aria-pressed={pressed(op)} aria-label={label} title={label} onClick={()=>doc.send(op)}>{letter}</button>;
  const font=group('Font',<div>
    <div className="rb-row">
      <select aria-label="Font family" value={family} onChange={e=>{setFamily(e.target.value);doc.send('font',e.target.value);}}>
        <option value="" disabled>Font family</option>
        {family && !fonts.includes(family) && <option disabled value={family}>{family}</option>}{fonts.map(f=><option key={f}>{f}</option>)}
      </select>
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
      {writer && <select aria-label="Text colour" defaultValue="" onChange={e=>doc.send('color','',+e.target.value)}>
        <option value="" disabled>Colour</option>{['Black','Blue','Red','Green','Purple','Orange'].map((c,i)=>
          <option key={c} value={i}>{c}</option>)}</select>}
    </div>
  </div>);
  const alignment=group(sheets?'Alignment':'Paragraph',<div>
    <div className="rb-row">
      {sheets ? <>{button('wrap','Wrap text','line')}{button('merge','Merge cells')}</> :
        <>{button('bullets','Bullet list')}{button('numbers','Numbered list')}
        {writer && <>{button('outdent','Decrease indent')}{button('indent','Increase indent')}</>}</>}
    </div>
    <div className="rb-row">
      {button('left','Align left')}{button('center','Centre')}{button('right','Align right')}
      {writer && button('justify','Justify')}
    </div>
  </div>);
  const editing=group('Editing',<div>
    {!slides && button('find','Find and replace','line',()=>setSearch(!search))}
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
  </>);
  const show=group('Slide show',button('present','Present','big',()=>setPresent(true)));
  const sort=group('Data',<>
    <div>{button('sortup','Sort A–Z','text')}{button('sortdown','Sort Z–A','text')}</div>
    {button('filter','AutoFilter','big')}{button('chart','Chart','big')}
  </>);
  const number=group('Number',<div>
    <div className="rb-row">{mark('currency','Currency','$')}{mark('percent','Percent','%')}{button('dateformat','Date format','text')}</div>
    <div className="rb-row">{mark('decimalup','Add decimal','+.0')}{mark('decimaldown','Remove decimal','−.0')}</div>
  </div>);
  const styles=group('Styles',<div className="rb-row">
    {['Standard','Title','Heading 1','Heading 2','Subtitle','Text Body'].map(name=>
      <button key={name} className="rb-style" aria-pressed={style===name} onClick={()=>{
        setStyle(name);doc.send('style',name);
      }}>{name==='Standard'?'Normal':name}</button>)}
  </div>);
  const pictures=group('Illustrations',button('image','Insert image','big'));
  const clipboard=group('Clipboard',<>
    {button('paste','Paste','big')}
    <div>{button('cut','Cut','line')}{button('copy','Copy','line')}</div>
  </>);
  const print=button('print','Print','big',()=>doc.send('print'),doc.busy);
  return <div className="office-ribbon" onChange={event=>{
    if (event.target instanceof HTMLSelectElement) document.querySelector<HTMLTextAreaElement>('.lok-input')?.focus({preventScroll:true});
  }} onMouseDown={e=>{
    if ((e.target as HTMLElement).closest('button') && !(e.target as HTMLElement).closest('dialog')) e.preventDefault();
  }}>
    <div className="rb-tabs" role="tablist" aria-label="Ribbon">
      {tabs.map((name,i)=><button role="tab" key={name} aria-selected={tab===name} tabIndex={tab===name?0:-1}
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
    <div id="rb-panel" role="tabpanel" aria-label={tab} hidden={folded} className="lok-tools" key={tab}>
      {tab==='Home' && <>{clipboard}{slides && ordering}{font}{alignment}
        {writer && styles}{sheets && <>{number}{sort}</>}{slides && show}{editing}</>}
      {tab==='File' && <>{group('Document',actions)}{group('Output',print)}
        {group('Local files',<><a href="#/recent">Recent</a><a href="#/recovery">Recovery</a></>)}</>}
      {tab==='Insert' && <>{slides && ordering}{pictures}
        {writer && <>{group('Table',<>
          <label>Columns <input type="number" min="1" max="12" value={cols} onChange={e=>setCols(+e.target.value)}/></label>
          <label>Rows <input type="number" min="1" max="20" value={rows} onChange={e=>setRows(+e.target.value)}/></label>
          {button('table','Insert '+cols+' × '+rows,'big',()=>doc.send('table','',cols,rows),
            !Number.isInteger(cols)||!Number.isInteger(rows)||cols<1||cols>12||rows<1||rows>20)}
        </>)}{group('Pages',button('pagebreak','Page break','big'))}</>}
        {sheets && group('Cells',<>{button('addrow','Row below','text')}{button('addcolumn','Column right','text')}</>)}
        {sheets && group('Charts',button('chart','Chart','big'))}{slides && layout}</>}
      {tab==='Design' && writer && <>{styles}{font}{alignment}</>}
      {tab==='Layout' && writer && <>
        {group('Page setup',<select aria-label="Page setup" value="" onChange={e=>{
          const [w,h]=e.target.value.split(',').map(Number);
          if (w && h) doc.send('paper','',w,h);
        }}><option disabled value="">Paper size</option><option value="21000,29700">A4</option>
          <option value="21590,27940">Letter</option><option value="14800,21000">A5</option></select>)}
        {group('Line spacing',<div>{button('single','Single spacing','text')}{button('double','Double spacing','text')}</div>)}
        {alignment}{styles}</>}
      {tab==='Layout' && slides && <>{layout}{group('Arrange',<>{button('front','Bring to front','big')}
        {button('back','Send to back','big')}</>)}{ordering}</>}
      {tab==='Data' && sheets && <>{sort}{number}{alignment}{editing}</>}
      {tab==='Slide Show' && <>{show}{ordering}<p>Use arrow keys to navigate and Escape to exit.</p></>}
      {tab==='View' && <>{group('Zoom',<>
        {button('minus','Zoom out','text',()=>setZoom(zoom-10),zoom<=60)}
        {button('reset',zoom+'%','text',()=>setZoom(100))}
        {button('plus','Zoom in','text',()=>setZoom(zoom+10),zoom>=160)}</>)}
        {group('Output',print)}{group('Appearance',<a href="#/settings">Settings</a>)}</>}
      {tab==='Help' && <>{group('Shortcuts',<p>⌘S Save a copy · ⌘P Print · ⌘Z Undo · ⇧⌘B Dashboard<br/>
        ⌘V Paste plain text from macOS. Ribbon Cut, Copy and Paste work within this document.</p>)}
        {group('Recovery',<a href="#/recovery">Restore autosaves</a>)}</>}
    </div>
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
    {present && <Presentation doc={doc} exit={()=>setPresent(false)} />}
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
  const host=document.getElementById('office-quick');
  const quick=<div className="rb-quick" data-module={tab.kind}>
    <span className="rb-mark">{tab.kind==='writer'?'W':tab.kind==='sheets'?'S':'P'}</span>
    <button role="switch" aria-checked={doc.autosave} aria-label="AutoSave" className="rb-auto"
      title="Automatically keep encrypted recovery copies" onClick={()=>doc.toggleAutosave()}>
      AutoSave <span>{doc.autosave?'On':'Off'}</span>
    </button>
    <button title="Save as…  ⌘S" aria-label="Save as" disabled={doc.busy || !doc.id} onClick={()=>doc.send('save')}>
      <RibbonIcon name="save"/></button>
    <button title="Undo  ⌘Z" aria-label="Undo" disabled={!doc.id} onClick={()=>doc.send('undo')}><RibbonIcon name="undo"/></button>
    <button title="Redo  ⇧⌘Z" aria-label="Redo" disabled={!doc.id} onClick={()=>doc.send('redo')}><RibbonIcon name="redo"/></button>
    <h1 className="editor-name">{doc.name} {modified?'•':''}</h1>
  </div>;
  const actions=(
      <div className="editor-actions">
        <button className="button-quiet" onClick={draft}>Draft editor</button>
        <button className="button-quiet" disabled={!doc.id || doc.busy || !!doc.cell}
          onClick={()=>doc.send('checkpoint')}>Save recovery copy</button>
        <button className="button" disabled={!doc.id || doc.busy} onClick={()=>doc.send('save')}>Save as {type?.formats}</button>
        <button className="button-quiet" disabled={!doc.id || doc.busy} onClick={()=>doc.send('pdf')}>Save as PDF</button>
        <button className="button-quiet" disabled={doc.busy} onClick={()=>modified?setConfirm(true):close()}>Close document</button>
      </div>
  );
  return <div className="editor-page rb-page"><div className="editor-stage mac-office lok" data-module={tab.kind}>
    {host ? createPortal(quick,host) : quick}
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
    {doc.id ? <Commands doc={doc} zoom={zoom} setZoom={setZoom} actions={actions} /> : actions}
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
