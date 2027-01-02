/** The Secure Locker vault: files kept encrypted under one password. The password is typed here, sent once and never kept;
 *  the vault locks itself after a time without use, and the page shows only what the service says. */
import { useCallback, useEffect, useState } from 'react';

import {
  ApiError, apiGet, apiPost, isVaultDone, isVaultItems, isVaultState, type VaultItem, type VaultState,
} from '../lib/api';
import { formatSize } from '../lib/format';
import { PasswordStrength } from './passwordStrength';

// The key store of this system, by the name its own settings use. Only the Linux window calls itself GTK.
const LINUX = navigator.userAgent.includes('InnovativeOfficeAI-GTK');
const KEYS = LINUX ? 'login keyring' : 'Keychain';
const COMPUTER = LINUX ? 'computer' : 'Mac';
const KEYS_MS = 120_000; // the system may first ask the person for a password

export const VAULT_ERRORS: Record<string, string> = {
  password_too_short: 'Use at least 10 characters.',
  wrong_password: 'The password is wrong.',
  too_many_attempts: 'Too many wrong passwords. Wait a little before trying again.',
  vault_locked: 'The locker is locked. Unlock it first.',
  vault_exists: 'A locker already exists on this computer.',
  no_vault: 'There is no locker yet. Create one first.',
  vault_damaged: 'The locker files have been changed or damaged. Nothing was opened.',
  integrity_failed: 'This file has been changed or damaged inside the locker. Nothing was saved.',
  item_missing: 'The stored file is missing.',
  vault_full: 'The locker holds the most files it can (500).',
  file_too_large: 'The file is larger than 200 MB.',
  unsupported_type: 'This type of file cannot be used here.',
  target_exists: 'A file with that name already exists. Nothing was replaced.',
  network_or_device_path: 'Choose a file on this computer, not on a network.',
  too_many_files: 'Choose at most 100 files at a time.',
  not_found: 'The file is no longer there.',
  keychain_off: `Opening with the ${KEYS} is off. Use your password.`,
  keychain_refused: `The ${KEYS} key does not fit this locker. Use your password.`,
  keychain_unavailable: `The ${KEYS} could not be used. Use your password.`,
  save_failed: 'The file could not be saved.',
};

const MIN_PASSWORD = 10;
const DIALOG_MS = 30 * 60 * 1000;
const IDLE_CHOICES = [1, 5, 15, 30];

const problem = (error: unknown) =>
  error instanceof ApiError ? VAULT_ERRORS[error.reason ?? ''] ?? error.message : 'The request failed.';

export function Vault() {
  const [state, setState] = useState<VaultState | null>(null);
  const [items, setItems] = useState<VaultItem[]>([]);
  const [password, setPassword] = useState('');
  const [again, setAgain] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState<string | null>(null);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    const { data } = await apiGet('/api/v1/vault/', isVaultState, { signal });
    setState(data);
    if (data.unlocked) {
      const listed = await apiGet('/api/v1/vault/items/', isVaultItems, { signal });
      setItems(listed.data.items);
    } else {
      setItems([]);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const poll = () => refresh(controller.signal).catch((error: unknown) => {
      if (!controller.signal.aborted) setMessage(problem(error));
    });
    void poll();
    // Asking does not count as using the locker, so this cannot keep it open; it shows when it locked itself.
    const timer = setInterval(() => void poll(), 10_000);
    return () => { controller.abort(); clearInterval(timer); };
  }, [refresh]);

  const act = async (task: () => Promise<void>) => {
    setBusy(true);
    setMessage('');
    try {
      await task();
    } catch (error) {
      setMessage(problem(error));
      await refresh().catch(() => undefined);
    } finally {
      setBusy(false);
    }
  };

  const create = () => act(async () => {
    const { data } = await apiPost('/api/v1/vault/create/', isVaultState, { body: { password } });
    setPassword('');
    setAgain('');
    setState(data);
    setMessage('Your locker is ready. A forgotten password cannot be recovered.');
  });
  const unlock = () => act(async () => {
    await apiPost('/api/v1/vault/unlock/', isVaultState, { body: { password } });
    setPassword('');
    await refresh();
  });
  const keychain = (enabled: boolean) => act(async () => {
    const { data } = await apiPost('/api/v1/vault/keychain/', isVaultState, { body: { enabled }, timeoutMs: KEYS_MS });
    setState(data);
    setMessage(enabled ? `This ${COMPUTER} can now open the locker without the password.` : 'The password is needed again.');
  });
  const unlockWithKeychain = () => act(async () => {
    await apiPost('/api/v1/vault/keychain/unlock/', isVaultState, { body: {}, timeoutMs: KEYS_MS });
    await refresh();
  });
  const lock = () => act(async () => {
    await apiPost('/api/v1/vault/lock/', isVaultState, { body: {} });
    await refresh();
    setMessage('Locked.');
  });
  const add = () => act(async () => {
    const { data } = await apiPost('/api/v1/vault/import/', isVaultDone, { body: {}, timeoutMs: DIALOG_MS });
    await refresh();
    const names = Array.isArray(data.added) ? data.added.map(String) : data.imported ? [String(data.name)] : [];
    const refused = Array.isArray(data.refused) ? data.refused as { name: string; reason: string }[] : [];
    const added = names.length > 1 ? `Added ${names.length} files. The originals are unchanged.`
      : names.length ? `Added ${names[0]}. The original file is unchanged.` : '';
    const left = refused.map((item) => `${item.name} was not added: ${VAULT_ERRORS[item.reason] ?? 'It could not be read.'}`);
    setMessage([added, ...left].filter(Boolean).join(' '));
  });
  const exportItem = (item: VaultItem) => act(async () => {
    const { data } = await apiPost('/api/v1/vault/export/', isVaultDone, { body: { id: item.id }, timeoutMs: DIALOG_MS });
    if (data.saved) setMessage(`Saved ${String(data.name)}, checked against the stored copy.`);
  });
  const check = (item: VaultItem) => act(async () => {
    await apiPost('/api/v1/vault/verify/', isVaultDone, { body: { id: item.id }, timeoutMs: 120_000 });
    setMessage(`${item.name} is intact.`);
  });
  const remove = (item: VaultItem) => act(async () => {
    await apiPost('/api/v1/vault/remove/', isVaultDone, { body: { id: item.id, confirm: true } });
    setRemoving(null);
    await refresh();
    setMessage(`Removed ${item.name} from the locker.`);
  });
  const idle = (minutes: number) => act(async () => {
    const { data } = await apiPost('/api/v1/vault/settings/', isVaultState, { body: { idle_minutes: minutes } });
    setState(data);
  });

  if (state === null) return <p className="status-note">{message || 'Checking the locker'}</p>;
  const passwordField = (
    <label className="block">
      <span className="font-semibold">Password</span>
      <input className="field mt-1" type="password" value={password} maxLength={200} autoComplete="off"
        onChange={(event) => setPassword(event.target.value)} />
    </label>
  );

  if (!state.exists) {
    return (
      <div className="panel max-w-2xl space-y-3 p-4">
        <h2 className="font-semibold">Create your locker</h2>
        <p className="status-note">
          Files you add are encrypted on this computer under one password. A forgotten password cannot be recovered.
        </p>
        {passwordField}
        <PasswordStrength password={password} minimum={MIN_PASSWORD} />
        <label className="block">
          <span className="font-semibold">Password again</span>
          <input className="field mt-1" type="password" value={again} maxLength={200} autoComplete="off"
            onChange={(event) => setAgain(event.target.value)} />
          <span className="status-note">At least {MIN_PASSWORD} characters.</span>
        </label>
        {again && again !== password && <p role="alert">The passwords do not match.</p>}
        <button type="button" className="button" onClick={() => void create()}
          disabled={busy || password.length < MIN_PASSWORD || password !== again}>Create locker</button>
        <p role="status" className="status-note">{busy ? 'Working' : message}</p>
      </div>
    );
  }

  if (!state.unlocked) {
    return (
      <div className="panel max-w-2xl space-y-3 p-4">
        <h2 className="font-semibold">The locker is locked</h2>
        {passwordField}
        <button type="button" className="button" onClick={() => void unlock()}
          disabled={busy || password === '' || state.retry_after > 0}>Unlock</button>
        {state.keychain === 'on' && <button type="button" className="button-quiet ml-2" disabled={busy}
          onClick={() => void unlockWithKeychain()}>Open with this {COMPUTER}&apos;s {KEYS}</button>}
        {state.retry_after > 0 && <p className="status-note">Wait {state.retry_after} seconds before the next try.</p>}
        <p role="status" className="status-note">{busy ? 'Working' : message}</p>
      </div>
    );
  }

  return (
    <div className="panel max-w-3xl space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">Your locker is open</h2>
        <button type="button" className="button" disabled={busy} onClick={() => void add()}>Add files</button>
        <button type="button" className="button-quiet" disabled={busy} onClick={() => void lock()}>Lock now</button>
        <label className="flex items-center gap-2">
          <span>Lock after</span>
          <select className="field w-auto" value={state.idle_minutes} disabled={busy}
            onChange={(event) => void idle(Number(event.target.value))}>
            {IDLE_CHOICES.map((minutes) => <option key={minutes} value={minutes}>{minutes} min of no use</option>)}
          </select>
        </label>
      </div>
      {items.length === 0 ? (
        <p className="status-note">Nothing is stored yet. Add files to keep encrypted copies here.</p>
      ) : (
        <ul className="space-y-1.5" aria-label="Files in the locker">
          {items.map((item) => (
            <li key={item.id} className="file-row">
              <span className="min-w-0 flex-1 break-all">{item.name}</span>
              <span className="status-note">{formatSize(item.size)}</span>
              <button type="button" className="button-quiet" disabled={busy} onClick={() => void exportItem(item)}
                aria-label={`Save a copy of ${item.name}`}>Save a copy</button>
              <button type="button" className="button-quiet" disabled={busy} onClick={() => void check(item)}
                aria-label={`Check ${item.name}`}>Check</button>
              {removing === item.id ? (
                <>
                  <button type="button" className="button" disabled={busy} onClick={() => void remove(item)}
                    aria-label={`Remove ${item.name} permanently`}>Remove permanently</button>
                  <button type="button" className="button-quiet" onClick={() => setRemoving(null)}>Keep</button>
                </>
              ) : (
                <button type="button" className="button-quiet" disabled={busy} onClick={() => setRemoving(item.id)}
                  aria-label={`Remove ${item.name}`}>Remove</button>
              )}
            </li>
          ))}
        </ul>
      )}
      {(state.keychain === 'on' || state.keychain === 'off') && (
        <div>
          <label className="flex items-center gap-2 font-semibold">
            <input type="checkbox" checked={state.keychain === 'on'} disabled={busy}
              onChange={(event) => void keychain(event.target.checked)} />
            Open the locker with this {COMPUTER}&apos;s {KEYS}
          </label>
          <p className="status-note">
            With this on, anyone using your signed-in {COMPUTER} account can open the locker without its password. Your password keeps working.
          </p>
        </div>
      )}
      <p className="status-note">
        Locks itself after {state.idle_minutes} minutes of no use. File names are hidden on disk. Adding a file leaves
        your original where it is.
      </p>
      <p role="status" className="status-note">{busy ? 'Working' : message}</p>
    </div>
  );
}
