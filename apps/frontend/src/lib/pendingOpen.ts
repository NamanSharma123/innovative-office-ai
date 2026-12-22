/**
 * "Open this file" is a request the editor screen carries out: the document opens in its own tab inside this window,
 * so the screen that owns the editing area has to ask (it knows where the area is). The page never holds a path; it
 * names a Recent entry by its number, or asks for the operating system's own file dialog.
 */
import type { DocumentType } from './catalog';

export interface OpenRequest {
  recentId?: number;
  /** An autosave snapshot to bring back (an opaque identifier from the service, never a path). */
  recoverId?: string;
}

let pending: OpenRequest | null = null;

export function requestOpen(request: OpenRequest = {}): void {
  pending = request;
}

let freshKind: DocumentType['id'] | null = null;

/** "Start a new untitled document of this kind" (Home tiles): the editor screen starts one even if another is open. */
export function requestNew(kind: DocumentType['id']): void {
  freshKind = kind;
}

/** Hands over a waiting new-document request once; true when one was waiting for this kind. */
export function takeNew(kind: DocumentType['id']): boolean {
  const wanted = freshKind === kind;
  freshKind = null;
  return wanted;
}

export const hasPendingNew = (kind: DocumentType['id']): boolean => freshKind === kind;

/** Hands over the waiting request once. */
export function takeOpen(): OpenRequest | null {
  const request = pending;
  pending = null;
  return request;
}

export const hasPendingOpen = (): boolean => pending !== null;

/** Which editor screen shows a file of this name. Only the types the editor can open are Writer, Sheets, Slides. */
export function kindOfFile(name: string | undefined): DocumentType['id'] {
  const lower = (name ?? '').toLowerCase();
  if (/\.(xlsx|xlsm|xls|ods|csv)$/.test(lower)) return 'sheets';
  if (/\.(pptx|pptm|ppt|odp)$/.test(lower)) return 'slides';
  return 'writer';
}
