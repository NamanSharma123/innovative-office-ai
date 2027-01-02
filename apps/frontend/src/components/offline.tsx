/** Licence, update and model-pack import. Files are chosen in operating system dialogs; nothing is downloaded. */
import { useCallback, useEffect, useState } from 'react';

import { ApiError, apiGet, apiPost } from '../lib/api';

export interface OfflineState {
  installation_id: string;
  keys_configured: boolean;
  editions: Record<string, string[]>;
  license: { state: string; customer: string | null; edition: string | null; expires: string | null; features: string[] };
  models: { id: string; name: string; task: string; languages: string[]; ram_mb: number; license: string;
    version: string; enough_memory: boolean }[];
  version: string;
  staged_update: { version: string; size: number; notes: string } | null;
  update_can_install: boolean;
  update_scheduled: string | null;
  going_back: boolean;
  previous_version: string | null;
}

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null;
const isState = (value: unknown): value is OfflineState =>
  isRecord(value) && typeof value.installation_id === 'string' && typeof value.keys_configured === 'boolean' &&
  isRecord(value.license) && typeof value.license.state === 'string' && Array.isArray(value.license.features) &&
  Array.isArray(value.models) && isRecord(value.editions);
const isImported = (value: unknown): value is { imported: boolean } =>
  isRecord(value) && typeof value.imported === 'boolean';
const isScheduled = (value: unknown): value is { version: string } =>
  isRecord(value) && typeof value.version === 'string';
const isRemoved = (value: unknown): value is { id: string } => isRecord(value) && typeof value.id === 'string';

export const OFFLINE_ERRORS: Record<string, string> = {
  unknown_key: 'This file was signed with a key this build does not trust.',
  bad_signature: 'The signature does not match. The file was changed or is not genuine.',
  malformed: 'This is not a valid file of this kind.',
  wrong_product: 'This file is for a different product.',
  wrong_installation: 'This licence was issued for a different installation.',
  expired: 'The licence has expired.',
  clock_turned_back: 'The computer date is earlier than expected. Correct the date and try again.',
  not_newer: 'This is not newer than what was already accepted.',
  installed_version_too_old: 'The installed version is too old for this package.',
  files_differ: 'The package files are missing, added or changed. Nothing was imported.',
  link_in_package: 'The package contains a link. Nothing was imported.',
  not_licensed: 'The current licence does not include this feature.',
  not_enough_space: 'There is not enough free disk space.',
  package_too_large: 'The package is larger than this application accepts.',
  unsupported_type: 'Choose a file of the expected type, stored on this computer.',
  import_failed: 'The file could not be read or stored.',
  does_not_start: 'The other version does not start on this Mac. Nothing was changed.',
  no_previous: 'No earlier version is kept on this computer.',
  no_older_database: 'The earlier version cannot read the present data, and no older copy of it was found. Nothing was changed.',
  database_unavailable: 'The application data could not be read. Nothing was changed.',
  no_update: 'There is no kept update to install.',
  not_installable: 'This update does not contain a program package. Nothing was changed.',
  not_installed_copy: 'Updates can only be installed into a copy set up by the installer.',
  install_failed: 'The update could not be prepared. Nothing was changed.',
  elevated: 'Close the application, start it normally (not as administrator) and install the update again.',
  update_scheduled: 'An update is already waiting to install. Close the application first.',
};

const FEATURE_NAMES: Record<string, string> = {
  office: 'Writer, Sheets and Slides', templates: 'Templates', pdf_basic: 'PDF tools', ocr_basic: 'Text recognition',
  pdf_advanced: 'Advanced PDF tools', ocr_advanced: 'Advanced recognition', ai: 'Writing assistant',
  translation: 'Translation', locker: 'Secure Locker', macros: 'Macro tools', deployment: 'Silent deployment',
  oem: 'OEM setup', policies: 'Organisation policies', licence_admin: 'Licence administration',
};
const EDITION_NAMES: Record<string, string> = {
  standard: 'Standard', professional: 'Professional', enterprise: 'Enterprise and OEM', evaluation: 'Internal Evaluation',
};
const names = (features: string[]) => features.map((feature) => FEATURE_NAMES[feature] ?? feature).join(', ');

const LICENCE_STATE: Record<string, string> = { none: 'No licence imported', valid: 'Valid' };
const DIALOG_MS = 30 * 60 * 1000;

function useOffline(connected: boolean) {
  const [state, setState] = useState<OfflineState | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async () => {
    try {
      setState((await apiGet('/api/v1/offline/', isState)).data);
    } catch {
      setMessage('The licence and model information could not be read.');
    }
  }, []);
  useEffect(() => {
    if (!connected) return;
    apiGet('/api/v1/offline/', isState).then(
      ({ data }) => setState(data),
      () => setMessage('The licence and model information could not be read.'),
    );
  }, [connected]);
  const act = async (task: () => Promise<string>) => {
    setBusy(true);
    setMessage('');
    try {
      setMessage(await task());
      await refresh();
    } catch (error) {
      setMessage(error instanceof ApiError ? OFFLINE_ERRORS[error.reason ?? ''] ?? error.message : 'The request failed.');
    } finally {
      setBusy(false);
    }
  };
  const importFile = (kind: 'license' | 'update' | 'model-pack', done: string) => act(async () => {
    const { data } = await apiPost('/api/v1/offline/import/', isImported, { body: { kind }, timeoutMs: DIALOG_MS });
    return data.imported ? done : '';
  });
  return { state, message, busy, act, importFile };
}

const NO_KEY = 'This build has no trusted signing key, so no licence, update or model pack can be accepted.';
const ALWAYS = 'Opening your documents, recovery, unlocking your files, security setup and updates never need a licence.';

export function LicencePanel({ connected }: { connected: boolean }) {
  const { state, message, busy, act, importFile } = useOffline(connected);
  if (!state) return <p className="text-muted">{message || 'Needs a connection to the local service.'}</p>;
  const { license } = state;
  return (
    <div className="panel space-y-3 p-4">
      <dl className="facts">
        {([
          ['Licence', LICENCE_STATE[license.state] ?? OFFLINE_ERRORS[license.state] ?? 'Not valid'],
          ['Licensed to', license.customer],
          ['Edition', license.edition ? EDITION_NAMES[license.edition] ?? license.edition
            : !state.keys_configured && 'Internal evaluation build: nothing is limited'],
          ['Expires', license.state === 'valid' && (license.expires ?? 'Never')],
          ['Includes', names(license.features)],
          ['Installation ID', state.installation_id],
          ['Installed version', state.version],
          ['Verified update', state.staged_update && (state.update_scheduled && !state.going_back
            ? `${state.staged_update.version} (installs when you close the application)`
            : `${state.staged_update.version} (not installed)`)],
          ['Going back', state.going_back && `Version ${state.update_scheduled} returns when you close the application`],
        ] as const).filter(([, value]) => value).map(([name, value]) => (
          <div key={name}><dt>{name}</dt><dd className="break-all">{value}</dd></div>
        ))}
      </dl>
      {!state.keys_configured && <p className="status-note">{NO_KEY}</p>}
      <details>
        <summary>What each edition includes</summary>
        <dl className="facts">
          {Object.entries(state.editions).filter(([id]) => id !== 'evaluation').map(([id, features]) => (
            <div key={id}><dt>{EDITION_NAMES[id] ?? id}</dt><dd>{names(features)}</dd></div>
          ))}
        </dl>
        <p className="text-muted">{ALWAYS}</p>
      </details>
      <div className="flex flex-wrap gap-3">
        <button type="button" className="button" disabled={busy || !state.keys_configured}
          onClick={() => void importFile('license', 'Licence accepted.')}>Import licence</button>
        <button type="button" className="button-quiet" disabled={busy || !state.keys_configured}
          onClick={() => void importFile('update', 'Update verified and kept.')}>
          Import update
        </button>
      </div>
      {state.staged_update && !state.update_scheduled && (
        <section aria-label="Update preview" className="space-y-2">
          <h3>Before you install version {state.staged_update.version}</h3>
          <p>
            It replaces version {state.version}. The package is {megabytes(state.staged_update.size)} MB. Your documents
            and settings stay.
          </p>
          <p className="whitespace-pre-wrap break-words">
            {state.staged_update.notes || 'The package does not say what is new.'}
          </p>
          {state.update_can_install ? (
            <button type="button" className="button-quiet" disabled={busy}
              onClick={() => void act(async () => {
                await apiPost('/api/v1/offline/update/install/', isScheduled,
                  { body: { confirm: true }, timeoutMs: DIALOG_MS });
                return 'Ready. Close the application to install the update, then start it again.';
              })}>Install when I close the application</button>
          ) : <p className="text-muted">{OFFLINE_ERRORS.not_installed_copy}</p>}
        </section>
      )}
      {state.previous_version && !state.update_scheduled && (
        <section aria-label="Earlier version" className="space-y-2">
          <p>
            Version {state.previous_version} is kept on this computer. Documents and settings stay when you go back. If
            version {state.version} changed the list of earlier tasks, the list from before the update returns.
          </p>
          <button type="button" className="button-quiet" disabled={busy}
            onClick={() => void act(async () => {
              await apiPost('/api/v1/offline/update/back/', isScheduled,
                { body: { confirm: true }, timeoutMs: DIALOG_MS });
              return 'Ready. Close the application to go back, then start it again.';
            })}>Go back to version {state.previous_version} when I close the application</button>
        </section>
      )}
      <p role="status" className="status-note">{busy ? 'Working' : message}</p>
    </div>
  );
}

// A package is never shown as 0 MB.
const megabytes = (bytes: number) => Math.max(1, Math.round(bytes / 1024 ** 2));

const TASK_NAMES: Record<string, string> = { translation: 'Translation', assistant: 'Writing assistant' };

export function ModelPanel({ connected }: { connected: boolean }) {
  const { state, message, busy, act, importFile } = useOffline(connected);
  if (!state) return <p className="text-muted">{message || 'Needs a connection to the local service.'}</p>;
  return (
    <div className="panel space-y-3 p-4">
      <p className="max-w-prose">
        Summaries and writing help <strong>cannot run in this build</strong>: no engine for them is included. Signed
        model packs can be checked and stored. Translation has its own files and screen.
      </p>
      {state.models.length === 0 && <p className="text-muted">No model packs are installed.</p>}
      <ul className="space-y-2">
        {state.models.map((model) => (
          <li key={model.id} className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {model.name} {model.version}: {TASK_NAMES[model.task] ?? model.task}, {model.languages.join(', ')},
              needs {model.ram_mb} MB memory{model.enough_memory ? '' : ' (more than is free now)'}, {model.license}
            </span>
            <button type="button" className="button-quiet" disabled={busy}
              onClick={() => void act(async () => {
                await apiPost('/api/v1/offline/models/remove/', isRemoved, { body: { id: model.id } });
                return 'Model removed.';
              })}>Remove {model.name}</button>
          </li>
        ))}
      </ul>
      {!state.keys_configured && <p className="status-note">{NO_KEY}</p>}
      <button type="button" className="button" disabled={busy || !state.keys_configured}
        onClick={() => void importFile('model-pack', 'Model pack verified and stored.')}>Import model pack</button>
      <p role="status" className="status-note">{busy ? 'Working' : message}</p>
    </div>
  );
}
