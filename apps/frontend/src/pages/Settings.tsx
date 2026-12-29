import { mac } from '../lib/macDrafts';
import { useCallback, useEffect, useRef, useState } from 'react';

import logo from '../assets/logo.png';
import { engineDescription, PROTECTION_TEXT, useEngine } from '../components/documents';
import { StorageManagement } from '../components/storage';
import { LicencePanel } from '../components/offline';
import { Page, Section, sectionId } from '../components/ui';
import { ApiError, apiGet, apiPost, isJobAccepted, isResources, type Resources } from '../lib/api';
import { formatSize } from '../lib/format';
import { savePreferences, usePreferences } from '../lib/preferences';
import { THEMES, setTheme, useTheme, type Theme } from '../lib/theme';
import { recorded, startAction, type ActionTiming } from '../lib/timing';
import type { Connection } from '../lib/useConnection';

const THEME_LABELS: Record<Theme, string> = { system: mac ? 'System' : 'Match Windows or system', light: mac ? 'Crystal White' : 'Light', dark: mac ? 'Aurora Midnight' : 'Dark' };
const UNKNOWN = 'Unavailable';

const ms = (value: number | null | undefined) => (value == null ? '-' : value.toFixed(1));

type Diagnostics =
  | { state: 'loading' }
  | { state: 'ready'; data: Resources; timings: readonly ActionTiming[] }
  | { state: 'error'; message: string; requestId: string | null };

function useDiagnostics() {
  const [result, setResult] = useState<Diagnostics>({ state: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const startedAt = useRef<number | undefined>(undefined);

  useEffect(() => {
    const controller = new AbortController();
    const action = startAction('load_diagnostics', startedAt.current);
    apiGet('/api/v1/system/resources/', isResources, { signal: controller.signal }).then(
      ({ data, network }) => {
        if (controller.signal.aborted) return;
        setResult({ state: 'ready', data, timings: recorded() });
        action.rendered('ok', network);
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        const failure = error instanceof ApiError ? error : new ApiError('unreachable', 'The request failed.');
        setResult({ state: 'error', message: failure.message, requestId: failure.requestId });
        action.rendered('error', failure.network);
      },
    );
    return () => controller.abort();
  }, [attempt]);

  const refresh = useCallback(() => {
    startedAt.current = performance.now();
    setResult({ state: 'loading' });
    setAttempt((value) => value + 1);
  }, []);
  return { result, refresh };
}

function Facts({ items }: { items: [string, string][] }) {
  return (
    <dl className="facts panel">
      {items.map(([term, value]) => (
        <div key={term}>
          <dt>{term}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Below this, saving documents and recovery copies can start to fail. */
export const LOW_DISK_BYTES = 2 * 1024 ** 3;

function describeFreeSpace(bytes: number | null): string {
  const size = formatSize(bytes);
  return bytes !== null && bytes < LOW_DISK_BYTES ? ` — running low. Free some space on this drive.` : size;
}

function DiagnosticsPanel() {
  const { result, refresh } = useDiagnostics();
  return (
    <div className="space-y-4">
      <p className="max-w-prose text-muted">Information that can help if something is slow or goes wrong. It stays on this computer.</p>
      <button type="button" className="button" onClick={refresh} disabled={result.state === 'loading'}>
        Refresh diagnostics
      </button>
      {result.state === 'loading' && <p role="status">Reading diagnostics</p>}
      {result.state === 'error' && (
        <div role="alert" className="alert">
          <p>
            Diagnostics could not be read. {result.message}
            {result.requestId ? ` Reference: ${result.requestId}` : ''}
          </p>
        </div>
      )}
      {result.state === 'ready' && (
        <>
          <Facts
            items={[
              ['Free space on the drive that holds app data', describeFreeSpace(result.data.disk_free_bytes)],
              ['Memory used by the application', formatSize(result.data.backend_rss_bytes)],
              ['Memory used by its helper programs', formatSize(result.data.children_rss_bytes)],
              ['Helper programs running', result.data.child_processes?.toString() ?? UNKNOWN],
              ['How busy this computer\u2019s processor is', result.data.cpu_utilization_ratio === null ? UNKNOWN : `${(result.data.cpu_utilization_ratio * 100).toFixed(0)}%`],
              ['Application log', result.data.dropped_log_records === 0 ? 'No problems saving it' : `${result.data.dropped_log_records} entries could not be saved`],
            ]}
          />
          <details className="panel technical">
          <summary>Technical details for support: screen response times</summary>
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Screen response times">
            <table className="data-table">
              <caption>Screen response times in this window, in milliseconds</caption>
              <thead>
                <tr><th scope="col">Action</th><th scope="col">Result</th><th scope="col">Total</th><th scope="col">Request</th><th scope="col">Service</th><th scope="col">Display</th></tr>
              </thead>
              <tbody>
                {result.timings.slice(-10).map((sample, index) => (
                  <tr key={index}>
                    <th scope="row">{sample.action.replace('_', ' ')}</th>
                    <td>{sample.outcome}</td>
                    <td>{ms(sample.totalMs)}</td>
                    <td>{ms(sample.network?.fetchMs)}</td>
                    <td>{ms(sample.network?.serverMs)}</td>
                    <td>{ms(sample.renderMs)}</td>
                  </tr>
                ))}
                {result.timings.length === 0 && <tr><td colSpan={6}>No samples yet.</td></tr>}
              </tbody>
            </table>
          </div>
          </details>
        </>
      )}
    </div>
  );
}

function BackupPanel() {
  const [state, setState] = useState<{ state: 'idle' | 'starting' | 'started' } | { state: 'error'; message: string }>(
    { state: 'idle' },
  );
  const start = async () => {
    setState({ state: 'starting' });
    try {
      await apiPost('/api/v1/system/backup/', isJobAccepted);
      setState({ state: 'started' });
    } catch (error) {
      setState({ state: 'error', message: error instanceof ApiError ? error.message : 'The request failed.' });
    }
  };
  return (
    <div className="panel p-4">
      <p className="max-w-prose">
        Copies the application's own records, such as job history, to a private folder on this computer. It does
        <strong> not </strong>back up your documents. The five newest copies are kept.
      </p>
      <button type="button" className="button mt-3" onClick={() => void start()} disabled={state.state === 'starting'}>
        Back up application data
      </button>
      {state.state === 'started' && (
        <p role="status" className="mt-2">Backup started. See <a className="underline" href="#/jobs">Jobs</a> for the result.</p>
      )}
      {state.state === 'error' && <p role="alert" className="mt-2">The backup did not start. {state.message}</p>}
    </div>
  );
}

const CATEGORIES = [
  'General', 'Appearance', 'Office', 'PDF and OCR', 'AI and models', 'Privacy and security', 'Storage',
  'Licensing and updates', 'Diagnostics', 'About',
] as const;

/** Buttons, not links: the address after "#" names the screen. */
function SettingsIndex() {
  const show = (title: string) => {
    const heading = document.getElementById(sectionId(title));
    heading?.scrollIntoView?.({ block: 'start' });
    heading?.focus({ preventScroll: true });
  };
  return (
    <nav className="settings-index" aria-label="Settings categories">
      {CATEGORIES.map((title) => <button key={title} type="button" onClick={() => show(title)}>{title}</button>)}
    </nav>
  );
}

export default function Settings({ connection }: { connection: Connection }) {
  const theme = useTheme();
  const engine = useEngine();
  const saved = usePreferences();
  const connected = connection.state === 'connected';
  const choose = (option: Theme) => {
    setTheme(option);
    void savePreferences({ theme: option });
  };
  const needs = (what: string) => <p className="text-muted">{what} needs a connection to the local service.</p>;
  return (
    <Page title="Settings" icon="settings">
      <div className="settings-layout">
        <SettingsIndex />
        <div className="min-w-0 space-y-6">
          <Section title="General">
            {connected ? <BackupPanel /> : needs('Backup')}
          </Section>
          <Section title="Appearance">
            <fieldset className="panel p-4">
              <legend className="sr-only">Colour theme</legend>
              <div className="flex flex-wrap gap-5">
                {THEMES.map((option) => (
                  <label key={option} className="flex items-center gap-2">
                    <input type="radio" name="theme" checked={theme === option} onChange={() => choose(option)} />
                    {THEME_LABELS[option]}
                  </label>
                ))}
              </div>
              <p className="status-note mt-3">
                {saved?.theme === theme ? 'This choice is saved.' : 'This choice applies until you close the application.'}
              </p>
            </fieldset>
          </Section>
          <Section title="Office">
            <Facts
              items={[
                ['Office editor', mac ? 'LibreOfficeKit draft tools · External Office files restricted' : engineDescription(engine)],
                ['Network protection for the editor', engine.state === 'available' ? PROTECTION_TEXT[engine.network_protection] : 'Not applicable'],
              ]}
            />
          </Section>
          <Section title="PDF and OCR">
            <p className="panel p-4">
              Files are read inside a protected area that is checked on this computer before any file is accepted. The
              result of that check is shown in <a className="underline" href="#/pdf">PDF Studio</a> and <a className="underline" href="#/ocr">Document OCR</a>.
            </p>
          </Section>
          <Section title="AI and models">
            <p className="panel p-4">
              Translation uses its own optional files; the <a className="underline" href="#/translator">Translator</a> screen says whether they are installed. The writing assistant is a second optional add-on; its screen says whether it is installed. Signed model packs are managed on the <a className="underline" href="#/ai">AI Assistant</a> screen.
            </p>
          </Section>
          <Section title="Privacy and security">
            <Facts
              items={[
                ['Cloud services', 'None. The application does not send your files or usage anywhere.'],
                ['Usage reporting', 'None'],
                ['Macros', 'Switched off'],
              ]}
            />
            <p className="status-note mt-2">
              Macro settings are in <a className="underline" href="#/macros">Macro Manager</a>; password protection is in <a className="underline" href="#/locker">Secure Locker</a>.
            </p>
          </Section>
          <Section title="Storage">
            {connected ? <StorageManagement /> : needs('Storage information')}
          </Section>
          <Section title="Licensing and updates">
            <LicencePanel connected={connected} />
          </Section>
          <Section title="Diagnostics">
            {connected ? <DiagnosticsPanel /> : needs('Diagnostics information')}
          </Section>
          <Section title="About">
            <div className="panel flex flex-wrap items-start gap-4 p-4">
              <img src={logo} alt="Innovative AI Solutions logo" className="size-24 rounded-full bg-white" />
              <div className="min-w-0 flex-1">
                <p className="section-title">Innovative Office AI</p>
                <p>Innovative AI Solutions, innovativeais.com</p>
                <p className="status-note">Internal alpha. Not released for sale or distribution.</p>
              </div>
            </div>
            <div className="mt-3">
              <Facts
                items={[
                  ['Application version', connected ? connection.health.version : UNKNOWN],
                  ['Local service version', connected ? connection.health.api_version : UNKNOWN],
                  ['Build', connected ? (connection.health.build ?? UNKNOWN) : UNKNOWN],
                ]}
              />
            </div>
          </Section>
        </div>
      </div>
    </Page>
  );
}
