import { useSyncExternalStore } from 'react';
import { apiPost, type RequestOptions } from './api';
import { computer } from './device';
import type { Kind, Tab } from './macDrafts';
import { currentPreferences } from './preferences';

type Headers = {rows: [string,number][]; columns: [string,number][]};
export type LiveCopy = {kind:Kind;document:string;modified:number;versions?:number[]};
export type SlideEffect = {transition:number;animations:number;seconds?:number;notes?:string;section?:string;recordings?:string[]};
export type Heading = {text:string;level:number;skip:number};
export type Misspelt = {word:string;count:number;guesses:string[]};
export type Source = {author:string;year:string;title:string;publisher:string};
export type Reply = {headings?:(Heading|string)[];words?:Misspelt[];choices?:string[];place?:number[];pages?:number;page?:number;count?:number;type?:string;data?:string;sections?:string[];effects?:SlideEffect[];recent?:number|null;rebuilt?:boolean;letters?:number;template?:string;selection?:Record<string,string>;sheets?:string[];temporary?:boolean;copies?:LiveCopy[];blocked?:number;result: string; headers?: Headers; document?: string; png?: string; geometry?: number[]; name?: string};
const valid = (data: unknown): data is Reply => {
  if (!data || typeof data !== 'object') return false;
  const r = data as Reply;
  return (!r.effects || (Array.isArray(r.effects) && r.effects.every(v=>Number.isInteger(v.transition) && Number.isInteger(v.animations)))) &&
    (!r.selection || Object.values(r.selection).every(v=>typeof v==='string' && v.length<=8192)) &&
    (!r.sheets || (Array.isArray(r.sheets) && r.sheets.length<=30 && r.sheets.every(v=>typeof v==='string'))) &&
    typeof r.result === 'string' && (!r.document || /^[a-f0-9]{32}$/.test(r.document)) &&
    (!r.png || typeof r.png === 'string') && (!r.geometry || (Array.isArray(r.geometry) &&
      r.geometry.length === 15 && r.geometry.every(Number.isFinite)));
};
type Action = { operation: string; text: string; coords: number[]; done?: (reply?: Reply) => void };
const listeners = new Set<() => void>();
let revision = 0;
const subscribe = (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };
function notify() { revision++; listeners.forEach(fn => fn()); }
const reports: Record<string, string> = {
  full: 'Close another live document or free some memory before opening a new one.',
  refused: 'The operation was refused. Check the selection or choose a new filename.',
  cancelled: 'Cancelled', unknown: `Choose an unchanged file saved by this ${computer}’s live editor.`,
  unavailable: 'The bundled engine could not be found.', failed: 'Engine operation failed. Check the document before retrying.',
  closed: 'This session has ended.',
  protected: 'This worksheet is protected. Choose Review, then Unprotect sheet, to change it.',
  not_allowed: 'This cell takes only the values chosen under Data validation.',
  no_headings: 'There are no headings yet. Give a line the style Heading 1 or Heading 2 first.',
  no_file: 'This document has no file yet. Save it first.',
  changed_outside: 'The file was changed, moved or deleted outside this editor. Use Save as to keep your version.',
  name_taken: 'A file with this name is already in the folder. Choose another name.',
  no_fields: 'The letter has none of the listed fields. Insert a field first.',
};
/** What a document opened for viewing still allows. A drag is not here: it could move a picture. */
const viewing = new Set(['start','resume','restore','checkpoint','print','copy','sheet','find','click','part','view','all','marks','save','pdf','close','effects','savetemplate',
  'savecopy','export','preview','outline','jump','goto','peek','recording','fullscreen']);
const reshaped = new Set(['newslide','delete','up','down','duplicate','undo','redo','transition','animate','notes','timing','sections','media','text']);
/** Every slide looks different after these. */
const redrawn = new Set(['newslide','delete','up','down','duplicate','slidesize','undo','redo','background','dress','slidenumbers','master']);
const readOnly = new Set(['savesame','savecopy','renamefile','export','preview','outline','jump','spelling','headings','choices','object','peek',
  'painter','goto','recording','fullscreen','effects','savetemplate','merge','start','resume','restore','checkpoint','print','copy','sheet','find','click','part','view','all','marks','save','pdf','close']);
const SOON = 15;
/** The saved setting; the safest one until the settings have been read. */
const autosaveSeconds = () => currentPreferences()?.live_autosave_seconds ?? SOON;
const PIECE = 8000;
/** The engine takes a long text in parts. A character made of two units is never cut. */
function pieces(text: string) {
  const parts: string[] = [];
  for (let from=0; from<text.length;) {
    let to = Math.min(text.length,from+PIECE);
    if (to<text.length && /[\uD800-\uDBFF]/.test(text[to-1] ?? '')) to--;
    parts.push(text.slice(from,to));
    from = to;
  }
  return parts;
}
/** Milliseconds before each look at the engine's state after a command, counted from the one before. */
const READS = [650, 900, 2000];
export class LiveDocument {
  readonly kind: Kind;
  readonly queue: Action[] = [];
  readonly thumbnails = new Map<number,string>();
  id = '';
  name = 'Untitled';
  status = '';
  png = '';
  geometry: number[] = [];
  headers: Headers = {rows: [], columns: []};
  readonly emptySlide: boolean;
  selection: Record<string,string> = {};
  sheets: string[] = [];
  private selectionTimer?: number;
  private revision = 0;
  /** The engine's state after the last command was not read yet. */
  private stale = false;
  /**
   * The engine reports what can be undone a moment after its answer: about 0.3 s later for text, 0.7 to 1 s later with a
   * drawing selected, and later still on a slow computer. One read can come too early, so there are READS of them.
   */
  private refreshSelection(read = 0) {
    const version = this.revision;
    window.clearTimeout(this.selectionTimer);
    this.selectionTimer = window.setTimeout(async()=>{
      if (this.busy || this.revision!==version || documents.get(this.kind)!==this) return;
      try {
        // On a high-density screen the same moment also fetches the picture at twice the size.
        const sharp = window.devicePixelRatio>1 && read===0;
        // The last read also fetches the picture: typing that began while the page was still loading is drawn a moment
        // after the answer that carried the first picture, which would otherwise stay blank.
        const settled = read===READS.length-1;
        const body={kind:this.kind,operation:sharp?'sharp':settled?'view':'selection',document:this.id};
        const {data}=await apiPost('/api/v1/macos/live/',valid,{body,timeoutMs:5000});
        if (data.selection && this.revision===version && documents.get(this.kind)===this) {
          if (read+1<READS.length) this.refreshSelection(read+1);
          else this.stale=false;
          this.selection=data.selection;
          if ((sharp || settled) && data.png) {
            this.png=data.png;
            if (this.kind==='slides') this.thumbnails.set(this.geometry[4] ?? 0,data.png);
          }
          notify();
        }
      } catch {
        // The next successful foreground command also returns the engine selection.
      }
    },READS[read]);
  }
  cell = '';
  setCell(value: string) {
    this.cell = value;
    if (value) this.status = '';
    notify();
  }
  busy = false;
  dirty = false;
  recovery = '';
  autosave = autosaveSeconds() > 0;
  /** What the next Save as proposes, once the user has typed a name. */
  private proposed = '';
  rename(value: string) {
    const name = value.replace(/[/\\:\p{Cc}]/gu,' ').replace(/^[\s.]+/,'').trim().slice(0,100);
    if (!name || name===this.name) return;
    // Once there is a file, the file itself gets the new name.
    if (this.hasFile) { this.send('renamefile',name); return; }
    this.proposed = name.replace(/\.(docx|xlsx|pptx)$/i,'');
    this.name = name;
    notify();
  }
  /** The list for letters. Kept only while the document is open. */
  people = '';
  mode: 'edit'|'view' = 'edit';
  setMode(mode: 'edit'|'view') { this.mode = mode; notify(); }
  /** The last file saved from here, as its number in the recent list. */
  savedAs: number|null = null;
  /** For each slide; undefined until the engine has been asked, and again after the slides change. */
  effects?: SlideEffect[];
  toggleAutosave() {
    this.autosave = !this.autosave;
    window.clearTimeout(this.timer);
    this.pendingSince = 0;
    this.recovery = this.autosave ? '' : 'Autosave off · Save before quitting';
    if (this.autosave && this.dirty) this.schedule();
    notify();
  }
  private drop() { for (const item of this.queue.splice(0)) item.done?.(); }
  /** Sends one operation and resolves to its reply, or to nothing if it was refused or never ran. */
  ask(operation: string, text = '', ...coords: number[]) {
    return new Promise<Reply|undefined>(resolve=>{ this.send(operation,text,...coords);
      const last=this.queue.at(-1) ?? this.running;
      if (last?.operation===operation && last.text===text && !last.done) last.done=resolve; else resolve(undefined); });
  }
  private running?: Action;
  /** Asked to close, and the service has not answered yet. */
  get closing(): boolean {
    return this.running?.operation==='close' || this.queue.some(item=>item.operation==='close');
  }
  /** True once the document has a file that Save can write to again. */
  hasFile = false;
  save() { this.send(this.hasFile ? 'savesame' : 'save'); }
  /** Works cited in this document. Kept while it is open; the citations themselves are text in the document. */
  sources: Source[] = [];
  setSources(list: Source[]) { this.sources = list; notify(); }
  private timer?: number;
  private pendingSince = 0;
  private schedule() {
    if (!this.autosave) return;
    if (!this.pendingSince) this.pendingSince = Date.now();
    window.clearTimeout(this.timer);
    this.recovery = 'Autosave pending';
    // The shortest setting also saves as soon as typing pauses. Longer ones wait for their full time.
    const seconds = autosaveSeconds() || SOON;
    const left = this.pendingSince+seconds*1000-Date.now();
    this.timer = window.setTimeout(()=>this.send('checkpoint'), Math.max(0,seconds<=SOON ? Math.min(4000,left) : left));
  }
  private startData?: RequestOptions['body'];
  constructor(tab: Tab, resume: boolean, restore?:string, recent?:number, version?:number, template?:string, ending='') {
    this.kind = tab.kind;
    this.emptySlide = !tab.text && !resume && !restore && !template;
    this.startData = template ? {template,format:'plain',page:0,text:''} : restore ? {document:restore,format:'plain',page:0,text:'',...(version ? { version } : {})} : { format: tab.format, page: resume ? 0 : tab.page, text: resume ? ending : tab.text, ...(recent ? { recent } : {}) };
    this.status = 'Opening LibreOffice…';
    // Checking the office engine takes minutes on the very first start after an install, while the antivirus scans its files.
    window.setTimeout(()=>{
      if (!this.id && this.status==='Opening LibreOffice…') {
        this.status = 'Still opening LibreOffice… The first start after installing checks the office engine and can take a few minutes. Later starts are quick.';
        notify();
      }
    },8000);
    this.send(restore ? 'restore' : resume ? 'resume' : 'start');
  }
  send(operation: string, text = '', ...coords: number[]) {
    if (!this.id && !['start','resume','restore'].includes(operation)) return;
    if (this.mode==='view' && !viewing.has(operation) && !(operation==='key' && /^(Arrow|Home|End|Escape)/.test(text))) {
      this.status = 'Open for viewing only. Choose Editing to make changes.';
      notify();
      return;
    }
    if ((operation==='save' || operation==='pdf') && !text) text = this.proposed;
    if (operation==='text' && text.length>PIECE) {
      if (this.kind==='sheets') {
        this.status = 'That is too much for one paste. Paste up to 8,000 characters at a time.';
        notify();
        return;
      }
      for (const piece of pieces(text)) this.send('text',piece);
      return;
    }
    this.revision++;
    window.clearTimeout(this.selectionTimer);
    if (operation === 'checkpoint' || operation === 'close') {
      window.clearTimeout(this.timer);
      this.pendingSince = 0;
      if (operation === 'checkpoint' && this.queue.at(-1)?.operation==='checkpoint') return;
    }
    const applyCell = this.cell && !['text','formula','peek','choices','close','view','checkpoint'].includes(operation);
    if (this.queue.length >= (applyCell ? 99 : 100)) {
      this.status = 'Input queue full. Wait before typing again.';
      notify();
      return;
    }
    if (applyCell) {
      const value = this.cell;
      this.cell = '';
      this.send(value.trimStart().startsWith('=') ? 'formula' : 'text',value.trimStart().startsWith('=') ? value.trim() : value);
    }

    const last = this.queue.at(-1);
    if (this.kind !== 'sheets' && operation === 'text' && last?.operation === 'text' && text.length + last.text.length <= 8192) last.text += text;
    else this.queue.push({operation,text,coords});
    if (!this.busy) void this.drain();
  }
  private async drain() {
    this.busy = true;
    notify();
    while (this.queue.length) {
      const next = this.queue.shift();
      if (!next) break;
      this.running = next;
      let reply: Reply|undefined;
      const {operation,text,coords: [x,y,width,height]} = next;
      const cell = this.kind==='sheets' && (operation==='text' || operation==='formula');
      try {
        const body = {kind:this.kind, operation, document:this.id || undefined, text, x,y,width,height, ...this.startData};
        this.startData = undefined;
        const {data} = await apiPost('/api/v1/macos/live/',valid,{body,timeoutMs:900000});
        if (data.result==='ok') reply = data;
        if (operation === 'checkpoint') {
          if (data.result === 'recovery_full') {
            this.recovery = 'Recovery full · Save As now, then remove an old copy in Recovery';
          } else {
            this.recovery = data.result === 'ok' ? 'Autosaved ' + new Date().toLocaleTimeString() : 'Autosave failed · Save a copy';
          }
          notify();
          continue;
        }
        if (data.result === 'closed' && operation === 'close') {
          documents.delete(this.kind);
          this.drop();
          break;
        }
        if (data.result !== 'ok') {
          if (cell && !this.cell) this.cell = text;
          this.status = operation==='formula' && data.result==='refused'
            ? 'This formula was not accepted. Check the function name, the brackets and the cells.'
            : reports[data.result] ?? 'Could not complete the operation.';
          if (data.result==='no_file' || data.result==='changed_outside') this.hasFile = false;
          this.drop();
          break;
        }
        if (operation==='peek') continue;
        if (data.document) this.id = data.document;
        if (data.effects) this.effects = data.effects;
        else if (reshaped.has(operation)) this.effects = undefined;
        if (data.geometry && data.png) {
          this.geometry = data.geometry;
          this.selection = data.selection ?? {};
          if (data.sheets) this.sheets=data.sheets;
          this.stale=true;
          if (data.headers) this.headers = data.headers;
          this.png = data.png;
          if (this.kind === 'slides') {
            if (redrawn.has(operation)) this.thumbnails.clear();
            this.thumbnails.set(this.geometry[4] ?? 0, this.png);
          }
        }
        if (operation === 'restore') {
          this.dirty = true;
          this.recovery = 'Restored copy · Save as a new file';
        }
        if (!readOnly.has(operation) && (operation !== 'key' || ['Backspace','Delete','Enter'].includes(text))) {
          this.dirty = true;
          this.schedule();
        }
        if (data.name && ['save','savesame','renamefile'].includes(operation)) { this.hasFile = true; this.name = data.name; this.proposed = ''; this.savedAs = data.recent ?? null; if (operation!=='renamefile') this.dirty = false; }
        if (data.name && operation === 'resume') { this.name = data.name; this.hasFile = /\.(docx|xlsx|pptx)$/i.test(data.name); }
        this.status = data.name && operation === 'renamefile' ? 'Renamed to ' + data.name
          : data.name && operation !== 'resume' ? 'Saved ' + data.name + (data.temporary?' · Reopen limited to this session':'')
          : data.template ? 'Saved in My templates' : data.rebuilt ? 'Done. Undo starts again from here.' : '';
        if (data.count!==undefined && operation==='dedupe') this.status = data.count ? `${data.count} duplicate ${data.count===1?'row':'rows'} removed` : 'There were no duplicate rows';
        if (data.count!==undefined && operation==='filllike') this.status = data.count ? `${data.count} ${data.count===1?'cell':'cells'} filled in` : 'No pattern was found. Type one or two more examples.';
        if (data.letters) this.status = `Saved ${data.letters} letters in ${data.name}`;
      } catch {
        if (operation === 'checkpoint') {
          this.recovery = 'Autosave failed · Save a copy';
          notify();
          continue;
        }
        if (cell && !this.cell) this.cell = text;
        this.drop();
        this.status = 'The editor did not respond. Check the document before continuing.';
      } finally {
        const done = next.done; next.done = undefined;
        if (done) queueMicrotask(()=>done(reply));
        this.running = undefined;
      }
      notify();
    }
    this.busy = false;
    // An autosave or another command in between takes the place of a planned read, so it is planned again here.
    if (this.stale) this.refreshSelection();
    notify();
  }
}
const documents = new Map<Kind,LiveDocument>();
export function openLive(tab: Tab, resume = false, restore?:string, recent?:number, version?:number, ending?:string) {
  if (documents.has(tab.kind)) return;
  documents.set(tab.kind, new LiveDocument(tab, resume, restore, recent, version, undefined, ending));
  notify();
}
/** Opens a template in its editor. False if that editor already holds a document. */
export function openTemplate(tab: Tab, template: string, name: string): boolean {
  if (documents.has(tab.kind)) return false;
  const doc = new LiveDocument(tab, false, undefined, undefined, undefined, template);
  doc.name = name;
  documents.set(tab.kind, doc);
  notify();
  return true;
}
/** A message in the editor's status line, for a command that was given on another screen. */
export function tellLive(kind: Kind, message: string) {
  const doc = documents.get(kind);
  if (doc) { doc.status = message; notify(); }
}
/**
 * Starts a document in this editor: now if it is free, or as soon as the document that is being closed is gone. False if
 * a document is open there and stays open. If closing fails, the editor is shown, which says why.
 */
export function whenFree(kind: Kind, start: () => void): boolean {
  const doc = documents.get(kind);
  if (!doc) { start(); return true; }
  if (!doc.closing) return false;
  const stop = subscribe(() => {
    if (documents.get(kind)===doc && doc.closing) return;
    stop();
    if (!documents.has(kind)) start();
    else window.location.hash = '#/' + kind;
  });
  return true;
}
export function leaveLive(doc: LiveDocument) {
  if (doc.busy) return;
  if (doc.id) doc.send('close');
  else { documents.delete(doc.kind); notify(); }
}
export function useLive(kind: Kind) {
  useSyncExternalStore(subscribe, () => revision);
  return {doc: documents.get(kind), documents: Array.from(documents.values())};
}

export async function liveCopies(remove?: LiveCopy) {
  const body = remove ? {operation:'remove', kind:remove.kind, document:remove.document} : {operation:'copies',kind:'writer'};
  const {data} = await apiPost('/api/v1/macos/live/',valid,{body});
  if (remove && data.result==='removed') return;
  if (!Array.isArray(data.copies) || !data.copies.every(item=>['writer','sheets','slides'].includes(item.kind)
    && /^[a-f0-9]{32}$/.test(item.document) && Number.isFinite(item.modified)
    && (item.versions ?? []).every(Number.isFinite))) throw new Error('Unavailable');
  return data;
}

/** A file saved by this Mac's editor, as a PDF. Both files are chosen in system dialogs. Resolves to what happened. */
export async function convertToPdf(kind: Kind): Promise<string> {
  try {
    const {data} = await apiPost('/api/v1/macos/live/',valid,{body:{kind,operation:'convert'},timeoutMs:900000});
    if (data.result==='ok') return `Saved ${data.name}.`;
    if (data.result==='refused') return 'It could not be converted. Choose a new file name and try again.';
    return reports[data.result] ?? 'It could not be converted.';
  } catch { return 'The converter did not respond. Nothing was saved.'; }
}
