import { useCallback, useEffect, useState, type FormEvent } from 'react';

import {
  ApiError, apiGet, apiPost, isCleanResult, isStorageReport, type StorageReport,
} from '../lib/api';
import { savePreferences, usePreferences } from '../lib/preferences';
import { formatSize } from '../lib/format';
import { mac } from '../lib/macDrafts';

// Measuring many files can take longer than an ordinary request.
const STORAGE_TIMEOUT_MS = 30_000;

const CATEGORY: Record<string, [string, string]> = {
  temporary: ['Temporary files', 'Left over from earlier work'],
  editor_profiles: ['Editor settings copies', 'Made fresh each time the editor starts'],
  working_copies: ['Working copies', 'Only copies without changes can be removed'],
  recovery: ['Recovery data', 'Possibly unsaved work. Never removed here'],
  database: ['Application records', 'Job history and recent documents. Never removed here'],
  backups: ['Application backups', 'Never removed here'],
  logs: ['Logs', 'Limited in size automatically'],
};

type Report = { state: 'loading' } | { state: 'ready'; data: StorageReport } | { state: 'error'; message: string };
type Cleanup = { state: 'idle' | 'confirm' | 'working' } | { state: 'done'; freed: number } | { state: 'failed'; message: string };

const messageOf = (error: unknown) => (error instanceof ApiError ? error.message : 'The request failed.');

function Limits() {
  const preferences = usePreferences();
  const [status, setStatus] = useState('');
  if (!preferences) return <p role="status" className="status-note">Saved settings have not been read yet.</p>;
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void savePreferences({
      retention_hours: Number(form.get('retention')), low_disk_gb: Number(form.get('lowdisk')),
      // The macOS editor has its own autosave settings, on the Recovery page.
      ...(mac ? {} : { autosave_minutes: Number(form.get('autosave')) }),
    }).then((saved) => setStatus(saved ? 'Saved.' : 'Not saved. Try again.'));
  };
  return (
    <form className="panel flex flex-wrap items-end gap-4 p-4" onSubmit={submit} onChange={() => setStatus('')}>
      <label className="block">
        <span className="font-semibold">Keep unused files for (hours)</span>
        <input className="field mt-1" name="retention" type="number" min={1} max={720} required
          defaultValue={preferences.retention_hours} />
      </label>
      <label className="block">
        <span className="font-semibold">Warn when free space is below (GB)</span>
        <input className="field mt-1" name="lowdisk" type="number" min={1} max={100} required
          defaultValue={preferences.low_disk_gb} />
      </label>
      {!mac && <label className="block">
        <span className="font-semibold">Keep a recovery copy of unsaved work</span>
        <select className="field mt-1" name="autosave" defaultValue={preferences.autosave_minutes ?? 5}>
          <option value={0}>Never</option>
          {[1, 2, 5, 10, 15, 30].map((minutes) => (
            <option key={minutes} value={minutes}>Every {minutes} {minutes === 1 ? 'minute' : 'minutes'}</option>
          ))}
        </select>
      </label>}
      {mac && <p className="status-note">Autosave times and how long copies are kept are set on the <a className="link" href="#/recovery">Recovery page</a>.</p>}
      <button type="submit" className="button">Save limits</button>
      <p role="status" className="status-note">{status}</p>
    </form>
  );
}

export function StorageManagement() {
  const preferences = usePreferences();
  const [report, setReport] = useState<Report>({ state: 'loading' });
  const [cleanup, setCleanup] = useState<Cleanup>({ state: 'idle' });
  const [attempt, setAttempt] = useState(0);
  const refresh = useCallback(() => setAttempt((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    apiGet('/api/v1/system/storage/', isStorageReport, { signal: controller.signal, timeoutMs: STORAGE_TIMEOUT_MS }).then(
      ({ data }) => { if (!controller.signal.aborted) setReport({ state: 'ready', data }); },
      (error: unknown) => { if (!controller.signal.aborted) setReport({ state: 'error', message: messageOf(error) }); },
    );
    return () => controller.abort();
    // New limits change what counts as removable and as low space.
  }, [attempt, preferences?.retention_hours, preferences?.low_disk_gb]);

  const clean = async () => {
    setCleanup({ state: 'working' });
    try {
      const { data } = await apiPost('/api/v1/system/storage/clean/', isCleanResult, {
        body: { confirm: true }, timeoutMs: STORAGE_TIMEOUT_MS,
      });
      setCleanup({ state: 'done', freed: data.freed_bytes });
    } catch (error) {
      setCleanup({ state: 'failed', message: messageOf(error) });
    }
    refresh();
  };

  const data = report.state === 'ready' ? report.data : null;
  const removable = data?.categories.reduce((sum, item) => sum + item.removable_bytes, 0) ?? 0;
  const items = data?.categories.reduce((sum, item) => sum + item.removable_items, 0) ?? 0;
  return (
    <div className="space-y-4">
      {report.state === 'loading' && <p role="status">Measuring storage</p>}
      {report.state === 'error' && (
        <div role="alert" className="alert"><p>Storage could not be measured. {report.message}</p></div>
      )}
      {data && (
        <>
          <p>
            Free space on this drive: <strong>{formatSize(data.free_bytes)}</strong>.{' '}
            {data.custom_location ? 'Application data is in a folder chosen by your administrator.' : 'Application data is in the standard folder for your account.'}
          </p>
          {data.low_space && (
            <div role="alert" className="alert"><p>Free space is running low. Saving documents may fail.</p></div>
          )}
          <div className="panel overflow-x-auto" tabIndex={0} role="region" aria-label="Storage used">
            <table className="data-table">
              <caption className="sr-only">Storage used by the application</caption>
              <thead><tr><th scope="col">What</th><th scope="col">Size</th><th scope="col">Can be freed</th></tr></thead>
              <tbody>
                {data.categories.map((item) => (
                  <tr key={item.id}>
                    <th scope="row">
                      {CATEGORY[item.id]?.[0] ?? item.id}
                      <span className="status-note block font-normal">{CATEGORY[item.id]?.[1]}</span>
                    </th>
                    <td>{formatSize(item.bytes)}</td>
                    <td>{item.removable_items === 0 ? 'Nothing' : formatSize(item.removable_bytes)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.jobs_active && <p className="status-note">A job is running, so temporary files are left for now.</p>}
          <div className="flex flex-wrap items-center gap-3">
            {cleanup.state === 'confirm' ? (
              <>
                <span>Remove {items} unused {items === 1 ? 'item' : 'items'} ({formatSize(removable)})? Your documents are not touched.</span>
                <button type="button" className="button" onClick={() => void clean()}>Remove now</button>
                <button type="button" className="button" onClick={() => setCleanup({ state: 'idle' })}>Keep them</button>
              </>
            ) : cleanup.state === 'working' ? (
              <span role="status">Cleaning up</span>
            ) : items > 0 ? (
              <button type="button" className="button" onClick={() => setCleanup({ state: 'confirm' })}>Clean up</button>
            ) : (
              <span className="status-note">There is nothing to clean up.</span>
            )}
            <button type="button" className="button" onClick={refresh}>Measure again</button>
          </div>
          {cleanup.state === 'done' && <p role="status">Cleanup finished. {formatSize(cleanup.freed)} freed.</p>}
          {cleanup.state === 'failed' && <p role="alert">Cleanup failed. {cleanup.message}</p>}
        </>
      )}
      <Limits />
    </div>
  );
}
