/** Password encryption of a file chosen in an operating system dialog. The password is not kept after use. */
import { useState } from 'react';

import { ApiError, apiPost, isOcrSave, isPdfPick } from '../lib/api';
import { Vault } from './vault';
import { PasswordStrength } from './passwordStrength';

export const LOCKER_ERRORS: Record<string, string> = {
  password_too_short: 'Use at least 10 characters.',
  wrong_password_or_damaged: 'The password is wrong, or the file has been changed or damaged. Nothing was saved.',
  not_a_locked_file: 'This is not a file locked by this application.',
  unsupported_type: 'This type of file cannot be used here.',
  file_too_large: 'The file is larger than 200 MB.',
  target_exists: 'A file with that name already exists. Nothing was replaced.',
  network_or_device_path: 'Choose a file on this computer, not on a network.',
  file_changed: 'The file changed after you chose it. Choose it again.',
  save_failed: 'The file could not be saved.',
};

const MIN_PASSWORD = 10;
const DIALOG_MS = 30 * 60 * 1000;

export function Locker() {
  return (
    <div className="locker-layout">
      <Vault />
      <section aria-label="Lock one file" className="panel space-y-3 p-4">
        <h2 className="font-semibold">Lock or unlock a single file</h2>
        <SingleFile />
      </section>
    </div>
  );
}

export function SingleFile() {
  const [operation, setOperation] = useState<'lock' | 'unlock'>('lock');
  const [file, setFile] = useState<{ id: string; name: string } | null>(null);
  const [password, setPassword] = useState('');
  const [again, setAgain] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const locking = operation === 'lock';
  const ready = file !== null && (locking ? Array.from(password).length >= MIN_PASSWORD && password === again : password !== '');

  const act = async (task: () => Promise<void>) => {
    setBusy(true);
    setMessage('');
    try {
      await task();
    } catch (error) {
      setMessage(error instanceof ApiError ? LOCKER_ERRORS[error.reason ?? ''] ?? error.message : 'The request failed.');
    } finally {
      setBusy(false);
    }
  };

  const choose = () => act(async () => {
    const { data } = await apiPost('/api/v1/locker/pick/', isPdfPick, {
      body: { kind: locking ? 'plain' : 'locked' }, timeoutMs: DIALOG_MS,
    });
    if (data.document) {
      setFile(data.document);
      setPassword('');
      setAgain('');
    }
  });

  const run = () => act(async () => {
    setPassword('');
    setAgain('');
    const { data } = await apiPost('/api/v1/locker/run/', isOcrSave, {
      body: { operation, document: file?.id ?? '', password }, timeoutMs: DIALOG_MS,
    });
    if (!data.saved) return;
    setMessage(locking
      ? `Saved ${data.name}. The original file is unchanged and still readable.`
      : `Saved ${data.name}.`);
  });

  return (
    <div className="panel max-w-2xl space-y-3 p-4">
      <fieldset className="flex gap-5">
        <legend className="sr-only">Lock or unlock</legend>
        {(['lock', 'unlock'] as const).map((option) => (
          <label key={option} className="flex items-center gap-2">
            <input type="radio" name="locker" disabled={busy} checked={operation === option} onChange={() => {
              setOperation(option);
              setFile(null);
              setPassword('');
              setAgain('');
              setMessage('');
            }} />
            {option === 'lock' ? 'Lock a file' : 'Unlock a file'}
          </label>
        ))}
      </fieldset>
      <p className="status-note">
        A forgotten password cannot be recovered. Locking makes an encrypted copy; it does not delete your original, and
        the file name stays visible.
      </p>
      <button type="button" className="button-quiet" disabled={busy} onClick={() => void choose()}>
        {locking ? 'Choose a file to lock' : 'Choose a locked file'}
      </button>
      {file && <p className="break-all">{file.name}</p>}
      <label className="block">
        <span className="font-semibold">Password</span>
        <input className="field mt-1" type="password" disabled={busy} value={password} maxLength={200} autoComplete="off"
          onChange={(event) => setPassword(event.target.value)} />
      </label>
      {locking && <PasswordStrength password={password} minimum={MIN_PASSWORD} />}
      {locking && (
        <label className="block">
          <span className="font-semibold">Password again</span>
          <input className="field mt-1" type="password" disabled={busy} value={again} maxLength={200} autoComplete="off"
            onChange={(event) => setAgain(event.target.value)} />
          <span className="status-note">At least {MIN_PASSWORD} characters.</span>
        </label>
      )}
      {locking && again && again !== password && <p role="alert">The passwords do not match.</p>}
      <button type="button" className="button" disabled={busy || !ready} onClick={() => void run()}>
        {locking ? 'Save locked copy' : 'Save unlocked copy'}
      </button>
      <p role="status" className="status-note">{busy ? 'Working' : message}</p>
    </div>
  );
}
