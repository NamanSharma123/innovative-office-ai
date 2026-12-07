/** Unsaved work left behind when LibreOffice ended unexpectedly. It is saved as a new file; nothing is replaced. */
import { useCallback, useEffect, useState } from 'react';

import { apiGet, apiPost, isRecoveryList, isSessionResult, type RecoveryItem } from '../lib/api';
import { formatSize } from '../lib/format';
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
