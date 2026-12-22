/** Unsaved work left behind when LibreOffice ended unexpectedly. It is saved as a new file; nothing is replaced. */
import { useCallback, useEffect, useState } from 'react';

import {
  apiGet, apiPost, isAutosaveList, isNothing, isRecoveryList, isSessionResult, type AutosaveItem, type RecoveryItem,
} from '../lib/api';
import { formatSize } from '../lib/format';
import { requestOpen } from '../lib/pendingOpen';
import { describeFailure } from '../lib/reasons';
import { DIALOG_TIMEOUT_MS } from './documents';
import { EmptyState } from './ui';

/** LibreOffice names a recovery copy after the document: `letter.docx_001.odt` is the work on `letter.docx`. */
export function documentName(file: string): string {
  return /^(.+)_\d+\.od[tsp]$/.exec(file)?.[1] ?? file;
}

export function RecoveryPanel({ connected }: { connected: boolean }) {
  const [items, setItems] = useState<RecoveryItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: 'status' | 'alert'; text: string } | null>(null);

  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    apiGet('/api/v1/documents/recovery/', isRecoveryList, { signal: controller.signal }).then(
      ({ data }) => {
        setItems(data);
        setFailed(false);
      },
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => controller.abort();
  }, [connected, version]);

  const act = useCallback(async (action: 'save' | 'discard', body: { set_id: string; name?: string; confirm?: boolean }) => {
    setBusy(true);
    setNotice(null);
    try {
      const { data } = await apiPost(`/api/v1/documents/recovery/${action}/`, isSessionResult, {
        body, timeoutMs: DIALOG_TIMEOUT_MS,
      });
      if (data.done) {
        setNotice({
          kind: 'status',
          text: action === 'save' ? `Saved ${data.name ?? 'the document'}. The recovered data is still kept.` : 'The recovered data was removed.',
        });
      }
    } catch (error) {
      setNotice({ kind: 'alert', text: describeFailure(error) });
    }
    setAsking(null);
    setBusy(false);
    setVersion((value) => value + 1);
  }, []);

  if (failed) return <p role="alert">Recovered work could not be read.</p>;
  if (items === null) return <p className="text-muted">Recovered work appears when the local service is connected.</p>;
  return (
    <div className="space-y-3">
      {notice && <p role={notice.kind} className={notice.kind === 'alert' ? 'alert !mx-0' : ''}>{notice.text}</p>}
      {items.length === 0 ? (
        <EmptyState title="Nothing to recover">
          If LibreOffice closes unexpectedly, the work it had set aside is listed here the next time.
        </EmptyState>
      ) : (
        <ul className="panel divide-y divide-line">
          {items.map((item) => {
            const key = `${item.set_id}/${item.name}`;
            return (
              <li key={key} className="space-y-2 px-4 py-3">
                <div>
                  <p className="font-semibold break-words">Unsaved work in {documentName(item.name)}</p>
                  <p className="status-note">
                    Set aside {new Date(item.preserved_at).toLocaleString()} · {formatSize(item.size)} · saved as {item.suffix.slice(1).toUpperCase()}
                  </p>
                </div>
                {asking === key ? (
                  <div role="alertdialog" aria-label="Confirm" className="alert !mx-0">
                    <p className="max-w-prose">Remove this recovered data? Save a copy first if you need it.</p>
                    <div className="flex gap-2">
                      <button type="button" className="button" disabled={busy}
                        onClick={() => void act('discard', { set_id: item.set_id, confirm: true })}>Remove</button>
                      <button type="button" className="button-quiet" disabled={busy} onClick={() => setAsking(null)}>Keep</button>
                    </div>
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className="button" disabled={busy} aria-label={`Save a copy of recovered ${item.name}`}
                      onClick={() => void act('save', { set_id: item.set_id, name: item.name })}>Save a copy…</button>
                    <button type="button" className="button-quiet" disabled={busy} aria-label={`Remove recovered ${item.name}`}
                      onClick={() => setAsking(key)}>Remove…</button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

const KIND_NAME = { writer: 'Writer', sheets: 'Sheets', slides: 'Slides' } as const;

/** Reads the recovery copies left by sessions that ended with unsaved work. Metadata only. */
export function useAutosaved(connected: boolean, version = 0): { items: AutosaveItem[] | null; failed: boolean } {
  const [items, setItems] = useState<AutosaveItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    apiGet('/api/v1/editor/recovery/', isAutosaveList, { signal: controller.signal }).then(
      ({ data }) => {
        setItems(data);
        setFailed(false);
      },
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => controller.abort();
  }, [connected, version]);
  return { items, failed };
}

/** Shown on Home when an earlier session ended with unsaved work that a recovery copy still holds. */
export function AutosaveNotice({ connected }: { connected: boolean }) {
  const { items } = useAutosaved(connected);
  if (!items || items.length === 0) return null;
  return (
    <p role="status" className="panel mb-4 px-4 py-3">
      {items.length === 1
        ? `${items[0]?.title ?? 'A document'} had unsaved work when the application last ended. `
        : `${items.length} documents had unsaved work when the application last ended. `}
      <a className="underline" href="#/recovery">Bring it back in Recovery</a>.
    </p>
  );
}

/** Documents that had unsaved work when an earlier session ended. "Recover" opens a copy in a new tab as an unsaved,
 *  untitled document: saving asks for a name, so no file is overwritten. */
export function AutosavePanel({ connected }: { connected: boolean }) {
  const [version, setVersion] = useState(0);
  const { items, failed } = useAutosaved(connected, version);
  const [asking, setAsking] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: 'status' | 'alert'; text: string } | null>(null);

  const discard = async (item: AutosaveItem) => {
    setBusy(true);
    setNotice(null);
    try {
      await apiPost('/api/v1/editor/recovery/discard/', isNothing, { body: { id: item.id, confirm: true } });
      setNotice({ kind: 'status', text: 'The recovery copy was removed.' });
    } catch (error) {
      setNotice({ kind: 'alert', text: describeFailure(error) });
    }
    setAsking(null);
    setBusy(false);
    setVersion((value) => value + 1);
  };

  if (failed) return <p role="alert">Recovery copies could not be read.</p>;
  if (items === null) return <p className="text-muted">Recovery copies appear when the local service is connected.</p>;
  return (
    <div className="space-y-3">
      {notice && <p role={notice.kind} className={notice.kind === 'alert' ? 'alert !mx-0' : ''}>{notice.text}</p>}
      {items.length === 0 ? (
        <EmptyState title="Nothing was left unsaved">
          While you work, a recovery copy of unsaved documents is kept. If the application ends unexpectedly, it is listed here the next time.
        </EmptyState>
      ) : (
        <ul className="panel divide-y divide-line">
          {items.map((item) => (
            <li key={item.id} className="space-y-2 px-4 py-3">
              <div>
                <p className="font-semibold break-words">{item.title}</p>
                <p className="status-note">
                  {KIND_NAME[item.kind]} · kept {new Date(item.saved_at).toLocaleString()} · {formatSize(item.size)}
                  {item.source_name ? ` · from ${item.source_name}` : ''}
                </p>
              </div>
              {asking === item.id ? (
                <div role="alertdialog" aria-label="Confirm" className="alert !mx-0">
                  <p className="max-w-prose">Remove this recovery copy? The work in it cannot be brought back afterwards.</p>
                  <div className="flex gap-2">
                    <button type="button" className="button" disabled={busy} onClick={() => void discard(item)}>Remove</button>
                    <button type="button" className="button-quiet" disabled={busy} onClick={() => setAsking(null)}>Keep</button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-wrap gap-2">
                  <a className="button" href={`#/${item.kind}`} aria-label={`Recover ${item.title} (${KIND_NAME[item.kind]})`}
                    onClick={() => requestOpen({ recoverId: item.id })}>Recover</a>
                  <button type="button" className="button-quiet" disabled={busy} aria-label={`Remove recovery copy of ${item.title} (${KIND_NAME[item.kind]})`}
                    onClick={() => setAsking(item.id)}>Remove…</button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
