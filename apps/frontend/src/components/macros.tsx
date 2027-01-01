/** Macro Security Center and Macro Manager. They report facts from the local service; nothing here can turn macros on. */
import { useEffect, useState } from 'react';

import {
  apiGet, apiPost, isMacroInventory, isMacroModules, isMacroPolicy, isMacroSource, isSessionResult,
  type MacroInventory, type MacroModule, type MacroPolicy,
} from '../lib/api';
import { describeFailure } from '../lib/reasons';
import { useSessions } from './sessions';
import { EmptyState } from './ui';

const GATE_LABELS: Record<string, string> = {
  network_protection: 'Network protection for the editor',
  isolation_boundary: 'Separation of macros from your files and the network',
  signature_verification: 'Checking of macro signatures',
  administrator_policy: 'Administrator policy',
};

const GATE_TEXT: Record<string, string> = {
  protected: 'Verified',
  missing: 'Not installed',
  ineffective: 'Installed but not effective',
  unknown: 'Could not be checked',
  unsupported: 'Not available on this system',
  verified: 'Verified',
  not_available: 'Not available yet',
  not_implemented: 'Not implemented yet',
};

export const KIND_TEXT: Record<string, string> = {
  basic: 'Basic module',
  dialog: 'Dialog',
  python: 'Python script',
  'vba-project': 'VBA project',
  'vba-signature': 'Signature',
  'vba-data': 'VBA data',
};

export function formatSize(bytes: number): string {
  return bytes < 1024 ? `${bytes} bytes` : `${(bytes / 1024).toFixed(1)} KB`;
}

export function MacroSecurityCenter({ connected }: { connected: boolean }) {
  const [policy, setPolicy] = useState<MacroPolicy | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    apiGet('/api/v1/macros/policy/', isMacroPolicy, { signal: controller.signal }).then(
      ({ data }) => setPolicy(data),
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => controller.abort();
  }, [connected]);
  if (!connected) return <p className="text-muted">The macro policy needs a connection to the local service.</p>;
  if (failed) return <p role="alert">The macro policy could not be read.</p>;
  if (policy === null) return <p className="text-muted">Reading the macro policy.</p>;
  return (
    <div className="space-y-4">
      <div className="panel p-4">
        <p className="font-semibold">{policy.execution_enabled ? 'Macros can run.' : 'Macros are turned off.'}</p>
        <p className="mt-1 max-w-prose text-muted">
          Macros inside your documents are kept as they are and listed in the Macro Manager, where Basic macros in
          OpenDocument files can be read and edited as text. This build cannot record or run macros. A trusted signature
          or your approval will never replace the checks below.
        </p>
      </div>
      <fieldset className="panel p-4">
        <legend className="px-1 font-semibold">When a document contains macros</legend>
        <p className="status-note">Only an available choice can be used. A locked one needs protections that are not in place yet.</p>
        <div className="mt-3 space-y-2">
          {policy.modes.map((mode) => {
            const note = `macro-mode-${mode.id}`;
            return (
              <div key={mode.id} className="mode-row"
                data-state={policy.mode === mode.id ? 'active' : mode.available ? 'open' : 'locked'}>
                <label className="flex items-start gap-2">
                  <input type="radio" name="macro-mode" className="mt-1" checked={policy.mode === mode.id}
                    disabled={!mode.available} aria-describedby={note} readOnly onChange={() => undefined} />
                  <span>
                    <span className="font-semibold">{mode.title}</span>
                    <span id={note} className="status-note block">
                      {mode.description}
                      {!mode.available && mode.reasons.length > 0 && ` Not available: ${mode.reasons.join(' ')}`}
                    </span>
                  </span>
                </label>
                {(policy.mode === mode.id || !mode.available) && (
                  <span className="mode-badge">{policy.mode === mode.id ? 'In use' : 'Locked'}</span>
                )}
              </div>
            );
          })}
        </div>
      </fieldset>
      <dl className="facts panel" aria-label="What must be true before macros can run">
        {Object.entries(policy.gate).map(([key, value]) => (
          <div key={key}>
            <dt>{GATE_LABELS[key] ?? key}</dt>
            <dd>{GATE_TEXT[value] ?? value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function Inventory({ id }: { id: string }) {
  const [inventory, setInventory] = useState<MacroInventory | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    apiGet(`/api/v1/documents/sessions/${id}/macros/`, isMacroInventory, { signal: controller.signal }).then(
      ({ data }) => setInventory(data),
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => controller.abort();
  }, [id]);
  if (failed) return <p role="alert">The macro list could not be read.</p>;
  if (inventory === null) return <p className="text-muted">Reading the macro list.</p>;
  return (
    <div className="space-y-2">
      {inventory.parts.length > 0 ? (
        <table className="data-table">
          <caption>Macro parts in this document</caption>
          <thead>
            <tr><th scope="col">Part</th><th scope="col">Type</th><th scope="col">Size</th></tr>
          </thead>
          <tbody>
            {inventory.parts.map((part) => (
              <tr key={part.name}>
                <td className="break-all">{part.name}</td>
                <td>{KIND_TEXT[part.kind] ?? part.kind}</td>
                <td>{formatSize(part.size)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="status-note">This document is set up for macros but contains no macro code.</p>
      )}
      <p className="status-note">
        {inventory.events > 0
          ? `${inventory.events} event ${inventory.events === 1 ? 'binding' : 'bindings'} (for example, run when the document opens). Nothing runs. `
          : ''}
        {inventory.signed ? 'A signature is present. It has not been checked.' : 'No signature is present.'}
      </p>
    </div>
  );
}

const OPEN_DOCUMENT = ['.odt', '.ods', '.odp'];
const NEW_SOURCE = 'Sub Main\n\nEnd Sub\n';

type Editing = { library: string; module: string; source: string; create: boolean };

/** Basic source as text. Saving changes the private working copy only; nothing here runs a macro. */
export function MacroEditor({ id, editorOpen }: { id: string; editorOpen: boolean }) {
  const [modules, setModules] = useState<MacroModule[] | null>(null);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: 'status' | 'alert'; text: string } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiGet(`/api/v1/documents/sessions/${id}/modules/`, isMacroModules, { signal: controller.signal }).then(
      ({ data }) => setModules(data),
      (error: unknown) => {
        if (!controller.signal.aborted) setNotice({ kind: 'alert', text: describeFailure(error) });
      },
    );
    return () => controller.abort();
  }, [id, version]);

  const run = async (task: () => Promise<void>) => {
    setBusy(true);
    setNotice(null);
    try {
      await task();
    } catch (error) {
      setNotice({ kind: 'alert', text: describeFailure(error) });
    }
    setBusy(false);
  };

  const show = (item: MacroModule) => run(async () => {
    const { data } = await apiPost(`/api/v1/documents/sessions/${id}/modules/read/`, isMacroSource, {
      body: { library: item.library, module: item.module },
    });
    setEditing({ ...data, create: false });
  });

  const save = (current: Editing) => run(async () => {
    await apiPost(`/api/v1/documents/sessions/${id}/modules/`, isSessionResult, {
      body: { library: current.library, module: current.module, source: current.source, create: current.create },
    });
    setEditing({ ...current, create: false });
    setVersion((value) => value + 1);
    setNotice({ kind: 'status', text: 'Saved in the working copy. Use Save as to write a document that contains this macro; the original is not replaced.' });
  });

  return (
    <div className="space-y-3">
      {notice && <p role={notice.kind} className={notice.kind === 'alert' ? 'alert !mx-0' : 'status-note'}>{notice.text}</p>}
      {editorOpen && <p className="status-note">Close the document in LibreOffice before editing its macros here.</p>}
      <div className="flex flex-wrap gap-2">
        {(modules ?? []).map((item) => (
          <button key={`${item.library}.${item.module}`} type="button" className="button-quiet" disabled={busy}
            onClick={() => void show(item)}>
            {item.library}.{item.module}
          </button>
        ))}
        <button type="button" className="button-quiet" disabled={busy || editorOpen}
          onClick={() => setEditing({ library: 'Standard', module: `Module${(modules?.length ?? 0) + 1}`, source: NEW_SOURCE, create: true })}>
          New module
        </button>
      </div>
      {editing && (
        <div className="space-y-2">
          {editing.create && (
            <label className="block max-w-xs">Module name
              <input className="field" value={editing.module} maxLength={31}
                onChange={(event) => setEditing({ ...editing, module: event.target.value })} />
            </label>
          )}
          <label className="block">Basic source of {editing.library}.{editing.module}
            <textarea className="field code" rows={12} spellCheck={false} value={editing.source} readOnly={editorOpen}
              onChange={(event) => setEditing({ ...editing, source: event.target.value })} />
          </label>
          <div className="flex gap-2">
            <button type="button" className="button" disabled={busy || editorOpen} onClick={() => void save(editing)}>Save module</button>
            <button type="button" className="button-quiet" disabled={busy} onClick={() => setEditing(null)}>Close</button>
          </div>
        </div>
      )}
    </div>
  );
}

export function MacroManager({ connected }: { connected: boolean }) {
  const { sessions, failed } = useSessions(connected);
  const [open, setOpen] = useState<string | null>(null);
  if (!connected) return <p className="text-muted">The Macro Manager needs a connection to the local service.</p>;
  if (failed) return <p role="alert">Documents in progress could not be read.</p>;
  if (sessions === null) return <p className="text-muted">Reading documents in progress.</p>;
  // OpenDocument copies are listed even without macros, so that a first module can be written.
  const carrying = sessions.filter((item) => item.macros_bearing || OPEN_DOCUMENT.includes(item.suffix));
  if (carrying.length === 0) {
    return (
      <EmptyState title="No documents to manage macros for">
        When a document you open contains macros, or is an OpenDocument file, it is listed here. Macros are not run.
      </EmptyState>
    );
  }
  return (
    <ul className="panel divide-y divide-line">
      {carrying.map((item) => (
        <li key={item.id} className="space-y-2 px-4 py-3">
          <div className="flex flex-wrap items-center gap-3">
            <p className="min-w-0 flex-1 font-semibold break-words">{item.name}</p>
            <button type="button" className="button-quiet" aria-expanded={open === item.id}
              aria-label={`${open === item.id ? 'Hide' : 'Show'} the macros in ${item.name}`}
              onClick={() => setOpen(open === item.id ? null : item.id)}>
              {open === item.id ? 'Hide macros' : 'Show macros'}
            </button>
          </div>
          {open === item.id && item.macros_bearing && <Inventory id={item.id} />}
          {open === item.id && (OPEN_DOCUMENT.includes(item.suffix)
            ? <MacroEditor id={item.id} editorOpen={item.editor_open} />
            : <p className="status-note">The text of VBA macros cannot be shown or edited in this build. The macros are kept as they are.</p>)}
        </li>
      ))}
    </ul>
  );
}
