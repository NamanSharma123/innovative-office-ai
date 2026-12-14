/** Documents in progress: private working copies, with explicit save-back, Save As, recovery and discard. */
import { useCallback, useEffect, useRef, useState } from 'react';

import { apiGet, apiPost, isSessionList, isSessionResult, type DocumentSession } from '../lib/api';
import { describeFailure, STATE_TEXT } from '../lib/reasons';
import { DIALOG_TIMEOUT_MS } from './documents';
import { EmptyState } from './ui';

export const SESSION_POLL_MS = 3000;

export function useSessions(connected: boolean) {
  const [sessions, setSessions] = useState<DocumentSession[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    apiGet('/api/v1/documents/sessions/', isSessionList, { signal: controller.signal }).then(
      ({ data }) => {
        setSessions(data);
        setFailed(false);
      },
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => controller.abort();
  }, [connected, version]);
  const refresh = useCallback(() => setVersion((value) => value + 1), []);
  // The user saves and closes in LibreOffice's own window, so this screen looks again when they come back to it,
  // and every few seconds while a document is still open there.
  const watching = (sessions ?? []).some((item) => item.editor_open);
  useEffect(() => {
    window.addEventListener('focus', refresh);
    const timer = watching ? window.setInterval(refresh, SESSION_POLL_MS) : undefined;
    return () => {
      window.removeEventListener('focus', refresh);
      window.clearInterval(timer);
    };
  }, [watching, refresh]);
  return { sessions, failed, refresh };
}

type Pending = { id: string; kind: 'discard' | 'replace' } | null;
type Notice = { kind: 'status' | 'alert'; text: string } | null;

export function SessionsPanel({ connected, onChanged }: { connected: boolean; onChanged?: () => void }) {
  const { sessions, failed, refresh } = useSessions(connected);
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Pending>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const act = useCallback(
    async (id: string, action: string, body: { replace_modified_original?: boolean; confirm?: boolean }, done: (result: string | null) => string) => {
      setBusy(true);
      setNotice(null);
      let next: Notice;
      try {
        const { data } = await apiPost(`/api/v1/documents/sessions/${id}/${action}/`, isSessionResult, {
          timeoutMs: DIALOG_TIMEOUT_MS, body,
        });
        next = data.done || data.result === 'nothing_to_save'
          ? { kind: 'status', text: done(data.result) }
          : data.result === 'cancelled' ? null : { kind: 'status', text: done(data.result) };
      } catch (error) {
        next = { kind: 'alert', text: describeFailure(error) };
      }
      if (!alive.current) return;
      setNotice(next);
      setPending(null);
      setBusy(false);
      refresh();
      onChanged?.();
    },
    [refresh, onChanged],
  );

  if (failed) return <p role="alert">Documents in progress could not be read.</p>;
  if (sessions === null) return <p className="text-muted">Documents in progress appear when the local service is connected.</p>;
  if (sessions.length === 0) {
    return (
      <EmptyState title="No documents in progress">
        When you open a document, you work on a private copy. It is listed here until you save it back or discard it.
      </EmptyState>
    );
  }
  return (
    <div className="space-y-3">
      {notice && <p role={notice.kind} className={notice.kind === 'alert' ? 'alert !mx-0' : ''}>{notice.text}</p>}
      <ul className="panel divide-y divide-line">
        {sessions.map((item) => {
          const changed = item.state === 'edited' || item.state === 'conflict';
          const original = item.state === 'conflict' || item.state === 'original_changed';
          const confirming = pending?.id === item.id ? pending.kind : null;
          return (
            <li key={item.id} className="space-y-2 px-4 py-3" data-session={item.id}>
              <div>
                <p className="font-semibold break-words">{item.name}</p>
                <p className="status-note">{STATE_TEXT[item.state]}</p>
                {item.editor_open && (
                  <p className="status-note">Open in LibreOffice. Save there first; then save back here.</p>
                )}
                {item.macros_bearing && (
                  <p className="status-note">
                    Contains macros ({item.macro_parts} {item.macro_parts === 1 ? 'part' : 'parts'}). They are kept as they are and are not run.
                  </p>
                )}
                {item.saved_back_at && (
                  <p className="status-note">Last saved to the original {new Date(item.saved_back_at).toLocaleString()}.</p>
                )}
              </div>
              {confirming === null ? (
                <div className="flex flex-wrap gap-2">
                  {item.state === 'edited' && (
                    <button type="button" className="button" disabled={busy} aria-label={`Save changes to the original of ${item.name}`}
                      onClick={() => void act(item.id, 'save-back', {}, (r) => r === 'nothing_to_save' ? 'There was nothing new to save.' : 'Saved to the original file. The previous version was kept as a backup.')}>
                      Save changes to original
                    </button>
                  )}
                  {(changed || original || item.state === 'original_missing') && (
                    <button type="button" className={item.state === 'edited' ? 'button-quiet' : 'button'} disabled={busy}
                      aria-label={`Save a copy of ${item.name} under a new name`}
                      onClick={() => void act(item.id, 'save-as', {}, () => 'Saved under the new name. The original was not touched.')}>
                      Save as…
                    </button>
                  )}
                  {item.state === 'conflict' && (
                    <button type="button" className="button-quiet" disabled={busy}
                      onClick={() => setPending({ id: item.id, kind: 'replace' })}>
                      Replace their version…
                    </button>
                  )}
                  <button type="button" className="button-quiet" disabled={busy}
                    aria-label={`Save ${item.name} as PDF`}
                    onClick={() => void act(item.id, 'export-pdf', {}, () => 'The PDF was saved. It shows the document as last saved in LibreOffice.')}>
                    Save as PDF…
                  </button>
                  <button type="button" className="button-quiet" disabled={busy || item.editor_open}
                    aria-label={`Open ${item.name} again`}
                    onClick={() => void act(item.id, 'reopen', {}, () => 'LibreOffice is opening the working copy.')}>
                    Open again
                  </button>
                  <button type="button" className="button-quiet" disabled={busy || item.editor_open}
                    aria-label={`Discard the working copy of ${item.name}`} onClick={() => setPending({ id: item.id, kind: 'discard' })}>
                    Discard…
                  </button>
                </div>
              ) : (
                <div role="alertdialog" aria-label="Confirm" className="alert !mx-0">
                  <p className="max-w-prose">
                    {confirming === 'discard'
                      ? item.copy_modified
                        ? 'Discard this working copy? Changes that are not saved to the original file will be lost. The original is not touched.'
                        : 'Discard this working copy? The original is not touched.'
                      : 'Replace the version someone else saved? Their version is kept as a backup in this application’s private folder.'}
                  </p>
                  <div className="flex gap-2">
                    <button type="button" className="button" disabled={busy}
                      onClick={() => void (confirming === 'discard'
                        ? act(item.id, 'discard', { confirm: true }, () => 'The working copy was discarded.')
                        : act(item.id, 'save-back', { replace_modified_original: true }, () => 'Saved over their version. Their version was kept as a backup.'))}>
                      {confirming === 'discard' ? 'Discard working copy' : 'Replace their version'}
                    </button>
                    <button type="button" className="button-quiet" disabled={busy} onClick={() => setPending(null)}>
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Shown on Home when documents from earlier still hold changes that were never saved back to the original. */
export function RecoveryNotice({ connected }: { connected: boolean }) {
  const { sessions } = useSessions(connected);
  const waiting = (sessions ?? []).filter((item) => item.state !== 'clean');
  if (waiting.length === 0) return null;
  return (
    <p role="status" className="panel mb-4 px-4 py-3">
      {waiting.length === 1
        ? `${waiting[0]?.name ?? 'A document'} has changes that are not saved to the original file. `
        : `${waiting.length} documents have changes that are not saved to the original files. `}
      <a className="underline" href="#/recovery">Review them in Recovery</a>.
    </p>
  );
}
