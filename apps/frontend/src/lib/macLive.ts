import { useSyncExternalStore } from 'react';
import { apiPost, type RequestOptions } from './api';
import type { Kind, Tab } from './macDrafts';

type Headers = {rows: [string,number][]; columns: [string,number][]};
export type LiveCopy = {kind:Kind;document:string;modified:number};
type Reply = {selection?:Record<string,string>;sheets?:string[];temporary?:boolean;copies?:LiveCopy[];blocked?:number;result: string; headers?: Headers; document?: string; png?: string; geometry?: number[]; name?: string};
const valid = (data: unknown): data is Reply => {
  if (!data || typeof data !== 'object') return false;
  const r = data as Reply;
  return (!r.selection || Object.values(r.selection).every(v=>typeof v==='string' && v.length<=8192)) &&
    (!r.sheets || (Array.isArray(r.sheets) && r.sheets.length<=30 && r.sheets.every(v=>typeof v==='string'))) &&
    typeof r.result === 'string' && (!r.document || /^[a-f0-9]{32}$/.test(r.document)) &&
    (!r.png || typeof r.png === 'string') && (!r.geometry || (Array.isArray(r.geometry) &&
      r.geometry.length === 15 && r.geometry.every(Number.isFinite)));
};
type Action = { operation: string; text: string; coords: number[] };
const listeners = new Set<() => void>();
let revision = 0;
const subscribe = (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };
function notify() { revision++; listeners.forEach(fn => fn()); }
const reports: Record<string, string> = {
  full: 'Close another live document or free some memory before opening a new one.',
  refused: 'The operation was refused. Check the selection or choose a new filename.',
  cancelled: 'Cancelled', unknown: 'Choose an unchanged file saved by this Mac’s live editor.',
  unavailable: 'The bundled engine could not be found.', failed: 'Engine operation failed. Check the document before retrying.',
  closed: 'This session has ended.',
};
const readOnly = new Set(['start','resume','restore','checkpoint','print','copy','sheet','find','click','part','view','all','save','pdf','close']);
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
  private refreshSelection() {
    const version = this.revision;
    window.clearTimeout(this.selectionTimer);
    this.selectionTimer = window.setTimeout(async()=>{
      if (this.busy || this.revision!==version || documents.get(this.kind)!==this) return;
      try {
        const body={kind:this.kind,operation:'selection',document:this.id};
        const {data}=await apiPost('/api/v1/macos/live/',valid,{body,timeoutMs:5000});
        if (data.selection && this.revision===version && documents.get(this.kind)===this) {
          this.selection=data.selection;
          notify();
        }
      } catch {
        // The next successful foreground command also returns the engine selection.
      }
    },650);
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
  autosave = true;
  toggleAutosave() {
    this.autosave = !this.autosave;
    window.clearTimeout(this.timer);
    this.pendingSince = 0;
    this.recovery = this.autosave ? '' : 'Autosave off · Save before quitting';
    if (this.autosave && this.dirty) this.schedule();
    notify();
  }
  private timer?: number;
  private pendingSince = 0;
  private schedule() {
    if (!this.autosave) return;
    if (!this.pendingSince) this.pendingSince = Date.now();
    window.clearTimeout(this.timer);
    this.recovery = 'Autosave pending';
    this.timer = window.setTimeout(()=>this.send('checkpoint'), Math.max(0,Math.min(4000,this.pendingSince+15000-Date.now())));
  }
  private startData?: RequestOptions['body'];
  constructor(tab: Tab, resume: boolean, restore?:string) {
    this.kind = tab.kind;
    this.emptySlide = !tab.text && !resume && !restore;
    this.startData = restore ? {document:restore,format:'plain',page:0,text:''} : { format: tab.format, page: resume ? 0 : tab.page, text: resume ? '' : tab.text };
    this.status = 'Opening LibreOffice…';
    this.send(restore ? 'restore' : resume ? 'resume' : 'start');
  }
  send(operation: string, text = '', ...coords: number[]) {
    if (!this.id && !['start','resume','restore'].includes(operation)) return;
    this.revision++;
    window.clearTimeout(this.selectionTimer);
    if (operation === 'checkpoint' || operation === 'close') {
      window.clearTimeout(this.timer);
      this.pendingSince = 0;
      if (operation === 'checkpoint' && this.queue.at(-1)?.operation==='checkpoint') return;
    }
    const applyCell = this.cell && !['text','close','view','checkpoint'].includes(operation);
    if (this.queue.length >= (applyCell ? 99 : 100)) {
      this.status = 'Input queue full. Wait before typing again.';
      notify();
      return;
    }
    if (applyCell) {
      const value = this.cell;
      this.cell = '';
      this.send('text',value);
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
      const {operation,text,coords: [x,y,width,height]} = next;
      try {
        const body = {kind:this.kind, operation, document:this.id || undefined, text, x,y,width,height, ...this.startData};
        this.startData = undefined;
        const {data} = await apiPost('/api/v1/macos/live/',valid,{body,timeoutMs:900000});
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
          this.queue.length = 0;
          break;
        }
        if (data.result !== 'ok') {
          if (operation === 'text' && this.kind === 'sheets' && !this.cell) this.cell = text;
          this.status = reports[data.result] ?? 'Could not complete the operation.';
          this.queue.length = 0;
          break;
        }
        if (data.document) this.id = data.document;
        if (data.geometry && data.png) {
          this.geometry = data.geometry;
          this.selection = data.selection ?? {};
          if (data.sheets) this.sheets=data.sheets;
          this.refreshSelection();
          if (data.headers) this.headers = data.headers;
          this.png = data.png;
          if (this.kind === 'slides') {
            if (['newslide','delete','up','down','duplicate'].includes(operation)) this.thumbnails.clear();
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
        if (data.name && operation === 'save') { this.name = data.name; this.dirty = false; }
        this.status = data.name ? 'Saved ' + data.name + (data.temporary?' · Reopen limited to this session':'') : '';
      } catch {
        if (operation === 'checkpoint') {
          this.recovery = 'Autosave failed · Save a copy';
          notify();
          continue;
        }
        if (operation === 'text' && this.kind === 'sheets' && !this.cell) this.cell = text;
        this.queue.length = 0;
        this.status = 'The editor did not respond. Check the document before continuing.';
      }
      notify();
    }
    this.busy = false;
    notify();
  }
}
const documents = new Map<Kind,LiveDocument>();
export function openLive(tab: Tab, resume = false, restore?:string) {
  if (documents.has(tab.kind)) return;
  documents.set(tab.kind, new LiveDocument(tab, resume, restore));
  notify();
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
    && /^[a-f0-9]{32}$/.test(item.document) && Number.isFinite(item.modified))) throw new Error('Unavailable');
  return data;
}
