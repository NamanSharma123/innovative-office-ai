import { formatSize } from '../lib/format';
import { create, mac, useDrafts } from '../lib/macDrafts';
import { FILES } from '../lib/device';
import { openLive, useLive } from '../lib/macLive';
/** Real document actions. Buttons appear only when a supported LibreOffice installation was found. */
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';

import {
  ApiError, apiGet, apiPost, isCreateResult, isEngine, isJob, isRecentList,
  type ApiPath, type Engine, type NetworkProtection, type RecentDocument, type RequestOptions,
} from '../lib/api';
import { kindOfFile, requestOpen } from '../lib/pendingOpen';
import { REASON_TEXT } from '../lib/reasons';
import type { DocumentType } from '../lib/catalog';
import { PageArt } from './icons';
import { PROTECTION_WHY, ProtectionSetup } from './protection';
import { EmptyState, Notice } from './ui';

// The request waits while the user is in the Windows file dialog.
export const DIALOG_TIMEOUT_MS = 15 * 60 * 1000;
export const JOB_POLL_MS = 500;
// The service reads the Windows firewall before answering, which takes several seconds (measured p95 about 7 s;
// the service gives up after 60 s). A shorter wait showed "could not be checked" for a working installation.
export const ENGINE_TIMEOUT_MS = 75_000;

export type EngineState = Engine | { state: 'checking' } | { state: 'unknown' };

const EngineContext = createContext<EngineState>({ state: 'checking' });
export const useEngine = () => useContext(EngineContext);
// Asks the service again, after protection was set up or removed.
const EngineRefresh = createContext<() => void>(() => undefined);

export const OPENING_OFF = 'Opening existing files is turned off in this build while its security checks are finished.';

/** True only if the local service says so. The service enforces it whatever the screen shows. */
export function useOpeningEnabled(): boolean {
  const engine = useEngine();
  return engine.state === 'available' && engine.opening_enabled && engine.network_protection === 'protected';
}

/** Documents are created and opened only while the editor's network protection is verified. */
export function useEditorReady(): boolean {
  const engine = useEngine();
  return engine.state === 'available' && engine.network_protection === 'protected';
}

export const PROTECTION_TEXT: Record<NetworkProtection, string> = {
  protected: 'Verified',
  missing: 'Not installed on this computer',
  ineffective: 'Installed, but not effective',
  unknown: 'Could not be checked',
  unsupported: 'Not available on this system',
};

/** Why documents cannot be created or opened, and what to do. Shown instead of buttons that would fail. */
export const PROTECTION_NEEDED =
  `${PROTECTION_WHY} Open Writer, Sheets or Slides to set it up.`;

export function EngineProvider({ connected, children }: { connected: boolean; children: ReactNode }) {
  const [engine, setEngine] = useState<EngineState>({ state: 'checking' });
  const [attempt, setAttempt] = useState(0);
  const refresh = useCallback(() => setAttempt((value) => value + 1), []);
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    apiGet('/api/v1/engine/', isEngine, { signal: controller.signal, timeoutMs: ENGINE_TIMEOUT_MS }).then(
      ({ data }) => setEngine(data),
      () => {
        if (!controller.signal.aborted) setEngine({ state: 'unknown' });
      },
    );
    return () => controller.abort();
  }, [connected, attempt]);
  return (
    <EngineRefresh.Provider value={refresh}>
      <EngineContext.Provider value={engine}>{children}</EngineContext.Provider>
    </EngineRefresh.Provider>
  );
}

/** Why a document cannot be made here: the real restriction, never a general "not available". */
export function createBlockedReason(engine: EngineState): string {
  switch (engine.state) {
    case 'available':
      return `Blocked for security. Network protection: ${PROTECTION_TEXT[engine.network_protection].toLowerCase()}.`;
    case 'missing':
      return 'Needs the editor component, which is not installed.';
    case 'untrusted':
      return 'Blocked for security: the editor component is in a folder others can change.';
    case 'unsupported':
      return 'Needs a supported LibreOffice version.';
    case 'checking':
      return 'Checking the office editor';
    default:
      return 'The office editor could not be checked.';
  }
}

export function engineDescription(engine: EngineState): string {
  switch (engine.state) {
    case 'available':
      return `LibreOffice ${engine.version ?? ''} found. Documents open inside this window.`.replace('  ', ' ');
    case 'missing':
      if (mac) {
        return 'Writer, Sheets and Slides editing is unavailable in this development build.';
      }
      return 'The editor component is not installed. An administrator installs it with Install-Engine.ps1 from the '
        + 'engine package; then open Innovative Office AI again.';
    case 'untrusted':
      return 'The editor component is in a folder that other accounts can change, so it is not used. Install it again '
        + 'with the engine package.';
    case 'unsupported':
      return `LibreOffice ${engine.version ?? '(unknown version)'} is not a supported version. This build was tested with LibreOffice 26.8.3.`;
    case 'checking':
      return 'Checking for the office editor';
    default:
      return 'The office editor could not be checked.';
  }
}

type Feedback = { kind: 'status' | 'alert'; text: string } | null;

const CREATE_FAILURES: Record<string, string> = {
  conflict: 'A file with that name already exists. Choose a new name; existing files are never replaced.',
  bad_request: 'That location or text cannot be used. Choose a folder on this computer and check the text.',
};
const JOB_FAILURES: Record<string, string> = {
  target_exists: 'A file with that name appeared before saving. Nothing was replaced.',
  save_failed: 'The file could not be saved. Check free space and access to the folder.',
  content_unavailable: 'The text was no longer waiting to be written. Please try again.',
  save_location_refused: 'The chosen folder can no longer be used.',
};

function describe(error: unknown, table: Record<string, string>): string {
  if (!(error instanceof ApiError)) return 'The request failed.';
  const known = error.reason ? REASON_TEXT[error.reason] : undefined;
  if (known) return known;
  if (error.reasons.length > 0) return `This document was not opened: ${error.reasons.join(' ')}`;
  return table[error.code] ?? error.message;
}

export function useDocumentActions(onChanged: () => void) {
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const run = useCallback(
    async (action: () => Promise<Feedback>, failures: Record<string, string>) => {
      setBusy(true);
      setFeedback(null);
      let result: Feedback;
      try {
        result = await action();
      } catch (error) {
        result = { kind: 'alert', text: describe(error, failures) };
      }
      if (!alive.current) return;
      setFeedback(result);
      setBusy(false);
      onChanged();
    },
    [onChanged],
  );

  /** Waits for a create or generate job and reports what actually happened. */
  const follow = async (jobId: string, working: string): Promise<Feedback> => {
    if (alive.current) setFeedback({ kind: 'status', text: working });
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, JOB_POLL_MS));
      if (!alive.current) return null;
      const { data: job } = await apiGet(`/api/v1/jobs/${jobId}/`, isJob);
      if (job.state === 'queued' || job.state === 'running') continue;
      if (job.state === 'cancelled') return { kind: 'status', text: 'Creating the document was cancelled.' };
      if (job.state === 'failed') {
        return { kind: 'alert', text: JOB_FAILURES[job.error_code] ?? `The document was not created (${job.error_code}).` };
      }
      return job.notice === 'editor_not_started'
        ? { kind: 'alert', text: 'The document was saved, but LibreOffice could not be started.' }
        : { kind: 'status', text: 'Document saved. LibreOffice is opening it in a separate window.' };
    }
  };

  const make = (path: ApiPath, body: RequestOptions['body'], working: string) =>
    run(async () => {
      const { data } = await apiPost(path, isCreateResult, { timeoutMs: DIALOG_TIMEOUT_MS, body });
      return data.selected && data.job_id ? follow(data.job_id, working) : null;
    }, CREATE_FAILURES);

  const create = (type: DocumentType) =>
    make('/api/v1/documents/create/', { type: type.id }, `Creating the ${type.name} document`);

  const generate = (title: string, body: string) =>
    make('/api/v1/generate/document/', { title, body }, 'Creating the document from your text');

  // A file opens in its own tab inside this window: the editor screen carries the request out (it knows where the
  // editing area is). Nothing is read or shown here, and no separate editor window is ever started.
  const open = async (recentId?: number, name?: string) => {
    requestOpen(recentId === undefined ? {} : { recentId });
    window.location.hash = `#/${kindOfFile(name)}`;
  };

  return { busy, feedback, create, generate, open };
}

export type DocumentActions = ReturnType<typeof useDocumentActions>;

export function FeedbackMessage({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null;
  return <p role={feedback.kind} className={feedback.kind === 'alert' ? 'alert !mx-0 mb-3' : 'mb-3'}>{feedback.text}</p>;
}

export function DocumentTiles({ types, actions, onNew }: {
  types: readonly DocumentType[]; actions: DocumentActions;
  /** Starts the document inside this window instead of the older create-then-open job. */
  onNew?: (type: DocumentType) => void;
}) {
  const engine = useEngine();
  const available = useEditorReady();
  const refresh = useContext(EngineRefresh);
  const blocked = engine.state === 'available' && !available;
  return (
    <>
    {blocked && types.length > 1 && (
      <div role="status" className="mb-3">
        <Notice>{PROTECTION_WHY} <a className="link" href="#/writer">Set up protection</a></Notice>
      </div>
    )}
    {blocked && types.length === 1 && <div className="mb-3"><ProtectionSetup onChanged={refresh} /></div>}
    <ul className={`grid gap-3 ${types.length > 1 ? 'lg:grid-cols-3' : 'max-w-xl'}`}>
      {types.map((type) => (
        <li key={type.id} className="document-tile" data-type={type.id}>
          <PageArt type={type.id} />
          <div>
            <h3 className="text-lg">{type.name}</h3>
            <p className="text-sm text-muted">{type.summary} ({type.formats})</p>
            {mac ? <a className="button mt-3" href={'#/' + type.id}>Open {type.name}</a> : available ? (
              <button type="button" className="button mt-3" disabled={actions.busy} onClick={() => (onNew ? onNew(type) : void actions.create(type))}>
                New {type.name} document
              </button>
            ) : (
              <p className="status-note mt-2">{createBlockedReason(engine)}</p>
            )}
          </div>
        </li>
      ))}
    </ul>
    </>
  );
}

export function useRecentDocuments(connected: boolean) {
  const [documents, setDocuments] = useState<RecentDocument[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    apiGet('/api/v1/documents/recent/', isRecentList, { signal: controller.signal }).then(
      ({ data }) => {
        setDocuments(data);
        setFailed(false);
      },
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => controller.abort();
  }, [connected, version]);
  const refresh = useCallback(() => setVersion((value) => value + 1), []);
  return { documents, failed, refresh };
}

export const fileType = (name: string) => name.match(/\.([a-z0-9]{1,10})$/i)?.[1]?.toUpperCase() ?? 'Other';

const LIVE_KINDS = { DOCX: 'writer', XLSX: 'sheets', PPTX: 'slides' } as const;

/** Mac: opens a recent file in its editor. The service allows it only if the file is unchanged since this Mac saved it. */
export function useReopen() {
  const { current } = useDrafts();
  const { documents } = useLive('writer');
  return (item: RecentDocument): string => {
    const kind = LIVE_KINDS[fileType(item.name) as keyof typeof LIVE_KINDS];
    if (documents.some((doc) => doc.kind === kind)) return 'Close the document that is open in that editor first, then open this one.';
    if (current(kind).text) create(kind);
    openLive(current(kind), true, undefined, item.id);
    window.location.hash = `#/${kind}`;
    return '';
  };
}

/** Mac: the system's own file dialog, for a file this Mac's editor saved. */
export function useOpenSaved() {
  const { current } = useDrafts();
  const { documents } = useLive('writer');
  return (kind: 'writer' | 'sheets' | 'slides'): string => {
    if (documents.some((doc) => doc.kind === kind)) return 'Close the document that is open in that editor first, then open another.';
    if (current(kind).text) create(kind);
    openLive(current(kind), true);
    window.location.hash = `#/${kind}`;
    return '';
  };
}

export function RecentList({ documents, failed, actions, limit, onForget, onPin, onLocate, onReveal, onFavorite, onOpen, onDuplicate }: {
  documents: RecentDocument[] | null; failed: boolean; actions: DocumentActions; limit?: number;
  /** Removes one entry from the list. The file itself is not touched. */
  onPin?: (id: number, pinned: boolean) => void;
  onForget?: (id: number) => void;
  /** Lets the person show where a moved file is now. */
  onLocate?: (id: number) => void;
  onReveal?: (id: number) => void;
  onFavorite?: (id: number, favorite: boolean) => void;
  /** Mac only: opens the file again in the live editor. */
  onOpen?: (item: RecentDocument) => void;
  onDuplicate?: (id: number) => void;
}) {
  const canOpen = useOpeningEnabled();
  if (failed) return <p role="alert">Recent files could not be read.</p>;
  if (documents === null) return <p className="text-muted">Recent files appear when the local service is connected.</p>;
  if (documents.length === 0) {
    return <EmptyState title="No recent files to show">Documents you create or open here are listed on this computer only.</EmptyState>;
  }
  return (
    <ul className="panel divide-y divide-line long-list">
      {documents.slice(0, limit).map((item) => (
        <li key={item.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
          <div className="min-w-0 flex-1">
            <p className="font-semibold break-words">{item.name}</p>
            <p className="status-note">
              {fileType(item.name)}{item.size !== undefined && `, ${formatSize(item.size)}`}, last used {new Date(item.opened_at).toLocaleString()}
              {item.modified_at && `, changed ${new Date(item.modified_at).toLocaleString()}`}
            </p>
            {(item.folder || item.created_at || item.last_opened_at) && <p className="status-note">
              {[item.folder && `In folder ${item.folder}`,
                item.created_at && `created here ${new Date(item.created_at).toLocaleDateString()}`,
                item.last_opened_at && `opened here ${new Date(item.last_opened_at).toLocaleDateString()}`].filter(Boolean).join(', ')}
            </p>}
            {item.missing && <p className="text-sm font-semibold text-[var(--warn)]">The file was moved, renamed or deleted.</p>}
          </div>
          {item.missing && onLocate && <button type="button" className="button-quiet" aria-label={`Locate ${item.name}`}
            onClick={() => onLocate(item.id)}>Locate</button>}
          {!item.missing && onOpen && /\.(docx|xlsx|pptx)$/i.test(item.name) && <button type="button" className="button"
            aria-label={`Open ${item.name}`} onClick={() => onOpen(item)}>Open</button>}
          {!item.missing && onDuplicate && <button type="button" className="button-quiet" aria-label={`Duplicate ${item.name}`}
            onClick={() => onDuplicate(item.id)}>Duplicate</button>}
          {!item.missing && onReveal && <button type="button" className="button-quiet" aria-label={`Show ${item.name} in ${FILES}`}
            onClick={() => onReveal(item.id)}>Show in {FILES}</button>}
          {onFavorite ? <button type="button" className="button-quiet" aria-pressed={!!item.favorite}
            aria-label={`${item.favorite ? 'Remove' : 'Add'} ${item.name} ${item.favorite ? 'from' : 'to'} favourites`}
            onClick={() => onFavorite(item.id, !item.favorite)}>{item.favorite ? '★ Favourite' : '☆ Favourite'}</button>
            : item.favorite && <span className="status-note">★ Favourite</span>}
          {onPin ? <button type="button" className="button-quiet" aria-pressed={!!item.pinned}
            aria-label={`${item.pinned ? 'Unpin' : 'Pin'} ${item.name}`} onClick={()=>onPin(item.id,!item.pinned)}>
            {item.pinned ? 'Unpin' : 'Pin'}</button> : item.pinned && <span className="status-note">Pinned</span>}
          {!mac && canOpen && !item.missing && (
            <button type="button" className="button" disabled={actions.busy} onClick={() => void actions.open(item.id, item.name)}
              aria-label={`Open ${item.name}`}>
              Open
            </button>
          )}
          {onForget && (
            <button type="button" className="button-quiet" onClick={() => onForget(item.id)}
              aria-label={`Remove ${item.name} from the list`}>
              Remove from list
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}
