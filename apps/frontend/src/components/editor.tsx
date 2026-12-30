/**
 * A document edited inside this window (ADR 0009). The page around it is React; the editing surface is the real
 * restricted LibreOffice window, placed by the application over the area below. The page reports where that area is
 * and asks for named commands. It never holds a window handle, a process id or a path.
 */
import { useCallback, useEffect, useRef, useState } from 'react';

import {
  ApiError, apiGet, apiPost, isEditorOpened, isEditorSaved, isEditorStarted, isEditorStatus, isNothing, type EditorRequest,
  type EditorStatus, type EditorTab,
} from '../lib/api';
import { DOCUMENT_TYPES, type DocumentType } from '../lib/catalog';
import { RibbonIcon } from './RibbonIcons';
import { useEditorOverlay } from '../lib/editorOverlay';
import { REASON_TEXT } from '../lib/reasons';
import { takeNew, takeOpen, type OpenRequest } from '../lib/pendingOpen';
import { DIALOG_TIMEOUT_MS, useOpeningEnabled } from './documents';

const POLL_MS = 400;
// Starting asks the server to check the firewall first, which takes several seconds on a busy computer (the page shows
// "Starting..." meanwhile). The ordinary 5 s limit made a slow but successful start look like a failure.
const START_TIMEOUT_MS = 60_000;
const REGION_MS = 40;

interface Region {
  x: number; y: number; width: number; height: number; viewport_width: number;
}

const measure = (element: HTMLElement): Region => {
  const box = element.getBoundingClientRect();
  return { x: box.left, y: box.top, width: box.width, height: box.height, viewport_width: window.innerWidth };
};

const same = (a: Region | null, b: Region) =>
  a !== null && (Object.keys(b) as (keyof Region)[]).every((key) => Math.abs(a[key] - b[key]) < 0.5);

const refusal = (error: unknown): string =>
  error instanceof ApiError && error.reason && REASON_TEXT[error.reason]
    ? REASON_TEXT[error.reason] as string
    : 'The request failed.';

const openRefusal = (error: unknown): string => {
  if (error instanceof ApiError && error.reasons.length > 0 && !(error.reason && REASON_TEXT[error.reason])) {
    return `This file cannot be opened: ${error.reasons.join(' ')}`;
  }
  return refusal(error);
};

interface Command {
  name: string; label: string; hint: string; arguments?: Record<string, number | string>; kinds?: DocumentType['id'][];
}

const W: DocumentType['id'][] = ['writer'];
const S: DocumentType['id'][] = ['sheets'];
const P: DocumentType['id'][] = ['slides'];

const toolbarIcons: Record<string,string> = {
  undo:'undo', redo:'redo', new_slide:'newslide', duplicate_slide:'duplicate', delete_slide:'delete',
  slide_up:'up', slide_down:'down', start_show:'present', align_left:'left', align_center:'center',
  align_right:'right', justify:'justify', bullets:'bullets', numbering:'numbers', insert_table:'table',
  find_replace:'find', autofilter:'filter', insert_chart:'chart', merge_cells:'merge', print:'print',
  bold:'bold', italic:'italic', underline:'underline', sort_ascending:'up', sort_descending:'down',
};

const GROUPS: { label: string; commands: Command[] }[] = [
  { label: 'History', commands: [
    { name: 'undo', label: 'Undo', hint: 'Ctrl+Z' }, { name: 'redo', label: 'Redo', hint: 'Ctrl+Y' },
  ] },
  { label: 'Slide', commands: [
    { name: 'new_slide', label: 'New slide', hint: '', kinds: P },
    { name: 'duplicate_slide', label: 'Duplicate', hint: '', kinds: P },
    { name: 'delete_slide', label: 'Delete slide', hint: '', kinds: P },
    { name: 'slide_up', label: 'Move up', hint: '', kinds: P },
    { name: 'slide_down', label: 'Move down', hint: '', kinds: P },
    { name: 'start_show', label: 'Present', hint: 'F5', kinds: P },
  ] },
  { label: 'Text', commands: [
    { name: 'bold', label: 'Bold', hint: 'Ctrl+B' }, { name: 'italic', label: 'Italic', hint: 'Ctrl+I' },
    { name: 'underline', label: 'Underline', hint: 'Ctrl+U' },
  ] },
  { label: 'Paragraph', commands: [
    { name: 'align_left', label: 'Align left', hint: '' },
    { name: 'align_center', label: 'Centre', hint: '' },
    { name: 'align_right', label: 'Align right', hint: '' },
    { name: 'justify', label: 'Justify', hint: 'Ctrl+J', kinds: W },
    { name: 'bullets', label: 'Bullet list', hint: '', kinds: ['writer', 'slides'] },
    { name: 'numbering', label: 'Numbered list', hint: '', kinds: ['writer', 'slides'] },
  ] },
  { label: 'Insert', commands: [
    { name: 'insert_table', label: 'Table 3 × 3', hint: '', arguments: { columns: 3, rows: 3 }, kinds: W },
  ] },
  { label: 'Document', commands: [
    { name: 'find_replace', label: 'Find and replace', hint: 'Ctrl+H', kinds: ['writer', 'sheets'] },
    { name: 'styles', label: 'Styles', hint: 'F11', kinds: W },
    { name: 'page_setup', label: 'Page setup', hint: '', kinds: W },
  ] },
  { label: 'Data', commands: [
    { name: 'sort_ascending', label: 'Sort A–Z', hint: '', kinds: S },
    { name: 'sort_descending', label: 'Sort Z–A', hint: '', kinds: S },
    { name: 'autofilter', label: 'Filter', hint: '', kinds: S },
    { name: 'insert_chart', label: 'Chart', hint: '', kinds: S },
    { name: 'merge_cells', label: 'Merge cells', hint: '', kinds: S },
    { name: 'currency', label: 'Currency', hint: '', kinds: S },
    { name: 'percent', label: 'Percent', hint: '', kinds: S },
  ] },
  { label: 'View', commands: [
    { name: 'print', label: 'Print', hint: 'Ctrl+P' },
    { name: 'zoom_out', label: 'Zoom out', hint: '' }, { name: 'zoom_in', label: 'Zoom in', hint: '' },
  ] },
];

const PLACEHOLDER: Record<EditorStatus['state'], string> = {
  none: 'Starting…',
  starting: 'Opening your document…',
  ready: '',
  unresponsive: 'The editor is not answering.',
  failed: 'The document could not be opened.',
};

export function EditorStage({ type, onClosed }: { type: DocumentType; onClosed: () => void }) {
  const area = useRef<HTMLDivElement>(null);
  const sent = useRef<Region | null>(null);
  const [status, setStatus] = useState<EditorStatus | null>(null);
  const [message, setMessage] = useState<{ kind: 'status' | 'alert'; text: string } | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null); // the document waiting for an answer
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const requested = useRef<(name: EditorRequest) => void>(() => undefined);
  const leave = useRef(onClosed);
  useEffect(() => { leave.current = onClosed; });
  useEditorOverlay(confirming !== null);

  const sendRegion = useCallback(() => {
    const element = area.current;
    if (!element) return;
    const region = measure(element);
    if (same(sent.current, region) || region.width < 1 || region.height < 1) return;
    sent.current = region;
    void apiPost('/api/v1/editor/region/', isNothing, { body: { ...region } }).catch(() => {
      sent.current = null;
    });
  }, []);

  // Starts the document once the area exists and has a size, or adopts one that is already open.
  useEffect(() => {
    const element = area.current;
    if (!element) return;
    const controller = new AbortController();
    (async () => {
      const { data } = await apiGet('/api/v1/editor/status/', isEditorStatus, { signal: controller.signal });
      if (controller.signal.aborted) return;
      // A document of this kind that is already open is shown again (the newest one); otherwise a new one is started.
      const own = [...data.documents].reverse().find((item) => item.kind === type.id && item.state !== 'failed');
      // A "New ... document" request always starts a fresh untitled document; coming back to a screen shows the open one.
      const fresh = takeNew(type.id);
      const adopt = !fresh && data.state !== 'none' && data.state !== 'failed' && (data.documents.length === 0 || own);
      const wanted = takeOpen();
      if (wanted) {
        // A file was chosen on another screen (or Open was pressed): it opens in its own tab, nothing else is started.
        const result = await openFile(wanted, element);
        // Nothing chosen and nothing else open: back to the previous screen. A refusal stays on screen, with its reason.
        if (result === 'cancelled' && data.documents.length === 0) leave.current();
        else if (result !== 'opened' && data.documents.length > 0) {
          sent.current = null;
          sendRegion();
          void apiPost('/api/v1/editor/overlay/', isNothing, { body: { open: false } }).catch(() => undefined);
        }
      } else if (!adopt) {
        try {
          await apiPost('/api/v1/editor/documents/', isEditorStarted, {
            body: { type: type.id, region: { ...measure(element) } }, timeoutMs: START_TIMEOUT_MS,
          });
        } catch (error) {
          setMessage({ kind: 'alert', text: refusal(error) });
          if (data.documents.length > 0) {
            // Nothing was started (for example not enough memory): the document that is open is shown again, not a
            // blank area.
            sent.current = null;
            sendRegion();
            void apiPost('/api/v1/editor/overlay/', isNothing, { body: { open: false } }).catch(() => undefined);
          }
        }
      } else {
        if (own && own.id !== data.active) {
          await apiPost('/api/v1/editor/activate/', isNothing, { body: { document_id: own.id } });
        }
        sent.current = null;
        sendRegion();
        void apiPost('/api/v1/editor/overlay/', isNothing, { body: { open: false } }).catch(() => undefined);
      }
    })().catch(() => setMessage({ kind: 'alert', text: 'The editor could not be reached.' }));
    return () => {
      controller.abort();
      // Leaving the screen hides the editor window; the document stays open.
      void apiPost('/api/v1/editor/overlay/', isNothing, { body: { open: true } }).catch(() => undefined);
    };
  }, [type.id, sendRegion]);

  // Opens an existing file as a new tab. The application shows the system's own file dialog (or uses the Recent entry);
  // this page never sees a path. Returns false when nothing was opened (dialog cancelled or refused).
  async function openFile(request: OpenRequest, element: HTMLElement): Promise<'opened' | 'cancelled' | 'refused'> {
    try {
      const region = { ...measure(element) };
      const { data } = request.recoverId
        ? await apiPost('/api/v1/editor/recovery/restore/', isEditorOpened, {
          timeoutMs: START_TIMEOUT_MS, body: { id: request.recoverId, region },
        })
        : await apiPost('/api/v1/editor/open/', isEditorOpened, {
          timeoutMs: DIALOG_TIMEOUT_MS + START_TIMEOUT_MS,
          body: { region, ...(request.recentId === undefined ? {} : { recent_id: request.recentId }) },
        });
      sent.current = null;
      return data.opened ? 'opened' : 'cancelled';
    } catch (error) {
      setMessage({ kind: 'alert', text: openRefusal(error) });
      return 'refused';
    }
  }

  // Keeps the application's idea of the editing area exact: size, window moves, scrolling and zoom.
  useEffect(() => {
    const element = area.current;
    if (!element) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const schedule = () => {
      if (timer !== undefined) return;
      timer = setTimeout(() => {
        timer = undefined;
        sendRegion();
      }, REGION_MS);
    };
    const observer = new ResizeObserver(schedule);
    observer.observe(element);
    window.addEventListener('resize', schedule);
    window.addEventListener('scroll', schedule, true);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', schedule);
      window.removeEventListener('scroll', schedule, true);
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [sendRegion]);

  useEffect(() => {
    const controller = new AbortController();
    const read = () =>
      apiGet('/api/v1/editor/status/', isEditorStatus, { signal: controller.signal }).then(
        ({ data }) => {
          setStatus(data);
          if (data.request) requested.current(data.request);
        },
        () => undefined,
      );
    void read();
    const timer = setInterval(() => { if (!document.hidden) void read(); }, POLL_MS);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, []);

  const act = async (work: () => Promise<void>) => {
    setBusy(true);
    setMessage(null);
    try {
      await work();
    } catch (error) {
      setMessage({ kind: 'alert', text: refusal(error) });
    } finally {
      setBusy(false);
    }
  };

  const command = (item: Command) =>
    act(async () => {
      await apiPost('/api/v1/editor/command/', isNothing, { body: { name: item.name, arguments: item.arguments ?? {} } });
    });

  const save = (as = false) =>
    act(async () => {
      const path = as ? '/api/v1/editor/save-as/' : '/api/v1/editor/save/';
      const { data } = await apiPost(path, isEditorSaved, { timeoutMs: DIALOG_TIMEOUT_MS });
      if (data.result === 'saved') setMessage({ kind: 'status', text: 'Saved.' });
    });

  const exportPdf = () =>
    act(async () => {
      const { data } = await apiPost('/api/v1/editor/export-pdf/', isEditorSaved, { timeoutMs: DIALOG_TIMEOUT_MS });
      if (data.result === 'saved') setMessage({ kind: 'status', text: 'PDF saved.' });
    });

  const tabs: EditorTab[] = status?.documents ?? [];
  const activeId = status?.active ?? '';

  const activate = (id: string) =>
    act(async () => {
      if (id === activeId) return;
      await apiPost('/api/v1/editor/activate/', isNothing, { body: { document_id: id } });
      sent.current = null;
      sendRegion();
    });

  // Closes one document (the shown one unless an identifier is given). Another open document stays untouched; only when
  // the last one is gone does the screen go back.
  const close = (discard: boolean, id?: string) =>
    act(async () => {
      const target = id ?? activeId;
      try {
        await apiPost('/api/v1/editor/close/', isNothing, {
          timeoutMs: 20_000, body: id ? { discard, document_id: id } : { discard },
        });
      } catch (error) {
        if (error instanceof ApiError && error.reason === 'unsaved_changes') {
          // The question is asked about the document it is about, so Save first saves that one.
          if (target && target !== activeId) await apiPost('/api/v1/editor/activate/', isNothing, { body: { document_id: target } });
          setConfirming(target || activeId);
          return;
        }
        throw error;
      }
      setConfirming(null);
      if (tabs.length <= 1) onClosed();
    });

  const openExisting = () =>
    act(async () => {
      const element = area.current;
      if (!element) return;
      // The editor window covers the page while a dialog is open, so it is hidden first and shown again afterwards.
      await apiPost('/api/v1/editor/overlay/', isNothing, { body: { open: true } }).catch(() => undefined);
      const opened = (await openFile({}, element)) === 'opened';
      sent.current = null;
      sendRegion();
      if (opened || tabs.length > 0) {
        await apiPost('/api/v1/editor/overlay/', isNothing, { body: { open: false } }).catch(() => undefined);
      }
    });

  const addDocument = (kind: DocumentType['id']) =>
    act(async () => {
      setAdding(false);
      const element = area.current;
      if (!element) return;
      await apiPost('/api/v1/editor/documents/', isEditorStarted, {
        body: { type: kind, region: { ...measure(element) } }, timeoutMs: START_TIMEOUT_MS,
      });
      sent.current = null;
    });

  // Save every document that has something to save, one after the other: each one shows its own Save dialog.
  const saveAll = () =>
    act(async () => {
      for (const tab of tabs) {
        if (tab.state !== 'ready' || tab.modified === false) continue;
        await apiPost('/api/v1/editor/activate/', isNothing, { body: { document_id: tab.id } });
        const { data } = await apiPost('/api/v1/editor/save/', isEditorSaved, { timeoutMs: DIALOG_TIMEOUT_MS });
        if (data.result === 'cancelled') {
          setMessage({ kind: 'status', text: 'Stopped. Documents after this one were not saved.' });
          return;
        }
      }
      setMessage({ kind: 'status', text: 'All documents saved.' });
    });

  // Closes every document that has no unsaved work. The first one that has some is shown and asked about; the person
  // decides, and Close all can be used again for the rest. Nothing is discarded unasked.
  const closeAll = () =>
    act(async () => {
      for (const tab of [...tabs].reverse()) {
        try {
          await apiPost('/api/v1/editor/close/', isNothing, { timeoutMs: 20_000, body: { discard: false, document_id: tab.id } });
        } catch (error) {
          if (error instanceof ApiError && error.reason === 'unsaved_changes') {
            await apiPost('/api/v1/editor/activate/', isNothing, { body: { document_id: tab.id } });
            setConfirming(tab.id);
            return;
          }
          throw error;
        }
      }
      onClosed();
    });

  // File commands given inside the editor arrive with the status and take the same path as the buttons.
  useEffect(() => {
    requested.current = (name) => {
      if (name === 'save') void save();
      else if (name === 'save_as') void save(true);
      else if (name === 'export_pdf') void exportPdf();
      else void close(false);
    };
  });

  // Ctrl+S and Ctrl+Shift+S while the page has the keyboard.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault();
        if (!busy) void save(event.shiftKey);
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'o' && canOpen) {
        event.preventDefault();
        if (!busy) void openExisting();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const canOpen = useOpeningEnabled();
  const state = status?.state ?? 'starting';
  const kind = status?.kind || type.id;
  const ready = state === 'ready';
  return (
    <section className="editor-stage" aria-label={`${type.name} document`} data-editor-state={state}>
      <div className="editor-tabs" role="tablist" aria-label="Open documents">
        {tabs.map((tab, index) => (
          <div className="editor-tab" data-active={tab.id === activeId} key={tab.id}>
            <button type="button" role="tab" aria-selected={tab.id === activeId} tabIndex={tab.id === activeId ? 0 : -1}
              className="editor-tab-label" aria-disabled={busy} onClick={() => { if (!busy) void activate(tab.id); }}
              onKeyDown={(event) => {
                const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
                const jump = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : null;
                const next = jump ?? (step ? (index + step + tabs.length) % tabs.length : null);
                if (next === null) return;
                event.preventDefault();
                const target = tabs[next];
                if (target && !busy) void activate(target.id);
              }}>
              <span className="editor-tab-kind" aria-hidden="true">{tab.kind.slice(0, 1).toUpperCase()}</span>
              <span className="editor-tab-title">{tab.title}</span>
              {tab.modified && (
                <span className="editor-dot" role="img" title={tab.autosaved_at ? `Recovery copy kept ${new Date(tab.autosaved_at).toLocaleTimeString()}` : 'No recovery copy yet'}
                  aria-label={tab.autosaved_at ? 'Has unsaved changes; a recovery copy is kept' : 'Has unsaved changes'} />
              )}
            </button>
            <button type="button" className="editor-tab-close" disabled={busy}
              aria-label={`Close ${tab.title}`} onClick={() => void close(false, tab.id)}>×</button>
          </div>
        ))}
        <div className="editor-tab-new">
          <button type="button" className="button-quiet" aria-expanded={adding} disabled={busy}
            onClick={() => setAdding((value) => !value)}>+ New</button>
          {adding && (
            <div className="editor-tab-menu" role="menu">
              {DOCUMENT_TYPES.map((item) => (
                <button type="button" role="menuitem" className="button-quiet" key={item.id}
                  onClick={() => void addDocument(item.id)}>{item.name}</button>
              ))}
            </div>
          )}
        </div>
        {canOpen && (
          <button type="button" className="button-quiet" disabled={busy} onClick={() => void openExisting()}
            title="Open a file (Ctrl+O)">Open…</button>
        )}
        {tabs.length > 1 && (
          <>
            <button type="button" className="button-quiet" disabled={busy} onClick={() => void saveAll()}>Save all</button>
            <button type="button" className="button-quiet" disabled={busy} onClick={() => void closeAll()}>Close all</button>
          </>
        )}
      </div>
      <header className="editor-bar">
        <div className="editor-title">
          <span className="editor-name">{status?.title ?? 'Untitled'}</span>
          {status?.modified && <span className="editor-dot" role="img" aria-label="Has unsaved changes" title="Unsaved changes" />}
        </div>
        <div className="editor-actions">
          <button type="button" className="button" disabled={!ready || busy} onClick={() => void save()}>Save</button>
          <button type="button" className="button-quiet" disabled={!ready || busy} onClick={() => void save(true)}>
            Save as
          </button>
          <button type="button" className="button-quiet" disabled={!ready || busy} onClick={() => void exportPdf()}>
            Save as PDF
          </button>
          <button type="button" className="button-quiet" disabled={busy} onClick={() => void close(false)}>
            Close document
          </button>
        </div>
      </header>
      <div className="editor-tools" role="toolbar" aria-label="Formatting" onKeyDown={event=>{
        if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        const buttons = Array.from(event.currentTarget.querySelectorAll('button:enabled'));
        const index = buttons.indexOf(event.target as HTMLButtonElement);
        if (index<0) return;
        const delta = event.key==='ArrowRight'?1:event.key==='ArrowLeft'?-1:0;
        const next = event.key==='Home'?0:event.key==='End'?buttons.length-1:
          delta?(index+delta+buttons.length)%buttons.length:null;
        if (next===null) return;
        event.preventDefault();
        (buttons[next] as HTMLButtonElement).focus();
      }}>
        {GROUPS.map((group) => {
          const commands = group.commands.filter((item) => !item.kinds || item.kinds.includes(kind as DocumentType['id']));
          if (commands.length === 0) return null;
          return (
            <div className="editor-group" role="group" aria-label={group.label} key={group.label}>
              {commands.map((item) => (
                <button type="button" className="tool" key={item.name} disabled={!ready || busy}
                  onClick={() => void command(item)} title={item.hint ? `${item.label} (${item.hint})` : item.label}>
                  {toolbarIcons[item.name] && <RibbonIcon name={toolbarIcons[item.name] ?? ''}/>}
                  {item.label}
                </button>
              ))}
            </div>
          );
        })}
      </div>
      {message && (
        <p role={message.kind} className={message.kind === 'alert' ? 'alert !mx-0 !my-1' : 'status-note'}>
          {message.text}
          {message.kind === 'alert' && tabs.length === 0 && (
            <>{' '}<button type="button" className="link" onClick={onClosed}>Back</button></>
          )}
        </p>
      )}
      {state === 'unresponsive' && (
        <p role="alert" className="alert !mx-0 !my-1">
          The editor is not answering. This application is not affected and your document is kept.{' '}
          {status?.reason && REASON_TEXT[status.reason]}
        </p>
      )}
      {state === 'failed' && (
        <p role="alert" className="alert !mx-0 !my-1">
          {PLACEHOLDER.failed} {status?.reason && REASON_TEXT[status.reason]}
          {' '}<button type="button" className="link" onClick={onClosed}>Back</button>
        </p>
      )}
      <div className="editor-area" ref={area} data-testid="editor-area">
        {!ready && <p className="editor-placeholder" role="status">{PLACEHOLDER[state]}</p>}
      </div>
      {confirming !== null && (
        <div className="editor-confirm" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
          <div className="panel p-5">
            <h3 id="confirm-title" className="text-lg">Close without saving?</h3>
            <p className="mt-2 text-sm text-muted">This document has changes that are not saved. They will be lost.</p>
            <div className="mt-4 flex flex-wrap gap-2">
              <button type="button" className="button" onClick={() => { setConfirming(null); void save(); }}>Save first</button>
              <button type="button" className="button-quiet" onClick={() => void close(true, confirming ?? undefined)}>Close without saving</button>
              <button type="button" className="button-quiet" onClick={() => setConfirming(null)}>Keep editing</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
