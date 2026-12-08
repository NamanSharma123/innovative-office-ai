/**
 * Editor protection setup. Every button does a real thing; success is shown only when the service's own firewall
 * check says "protected". Windows, not this page, asks for administrator consent.
 */
import { useCallback, useEffect, useState } from 'react';

import {
  ApiError, apiGet, apiPost, isJob, isJobAccepted, isProtection, type Protection,
} from '../lib/api';
import { Icon } from './icons';

export const PROTECTION_WHY =
  'LibreOffice may only start when network protection for it is verified on this computer, so that documents cannot contact the network.';

const HEADLINES: Record<Protection['network_protection'], string> = {
  protected: 'Protection is in place',
  missing: 'Protection is not set up yet',
  ineffective: 'Protection is installed but not working',
  unknown: 'Protection could not be checked',
  unsupported: 'Protection setup is not available on this system',
};

export const SETUP_ERRORS: Record<string, string> = {
  consent_declined: 'Administrator permission was not given. Nothing was changed.',
  protection_not_verified: 'Setup ran, but the check still does not find working protection. See the details below.',
  protection_not_removed: 'Removal ran, but the check still finds rules.',
  protection_command_failed: 'Windows could not change the firewall rules. Your administrator or security software may be blocking it.',
  protection_folder_invalid: 'The LibreOffice folder could not be used.',
  protection_script_changed: 'The setup file of this installation is missing or has been changed. Reinstall the application.',
  protection_unavailable: 'Setup needs Windows and a supported LibreOffice in Program Files.',
  interrupted: 'Setup was interrupted. Check again before retrying.',
  protection_unfinished: 'Windows has not finished yet. Wait a minute, then use Check again before retrying.',
};
const FAILED = 'Setup did not finish.';
const FINISHED = ['succeeded', 'failed', 'cancelled'];
// Reading 29 firewall rules takes several seconds; the service gives up after 60.
const CHECK_TIMEOUT_MS = 75_000;
const POLL_MS = 700;

const problem = (error: unknown) =>
  error instanceof ApiError ? SETUP_ERRORS[error.reason ?? ''] ?? error.message : 'The request failed.';

export function ProtectionSetup({ onChanged }: { onChanged: () => void }) {
  const [found, setFound] = useState<Protection | null>(null);
  const [busy, setBusy] = useState('Checking protection…');
  const [message, setMessage] = useState('');
  const [asking, setAsking] = useState<'install' | 'remove' | null>(null);

  const check = useCallback(async (signal?: AbortSignal) => {
    setBusy('Checking protection…');
    try {
      const { data } = await apiPost('/api/v1/protection/check/', isProtection, { timeoutMs: CHECK_TIMEOUT_MS, signal });
      setFound(data);
      return data;
    } catch (error) {
      if (!signal?.aborted) setMessage(problem(error));
      return null;
    } finally {
      if (!signal?.aborted) setBusy('');
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    apiGet('/api/v1/protection/', isProtection, { timeoutMs: CHECK_TIMEOUT_MS, signal: controller.signal }).then(
      ({ data }) => {
        setFound(data);
        setBusy('');
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        setMessage(problem(error));
        setBusy('');
      },
    );
    return () => controller.abort();
  }, []);

  const recheck = async () => {
    setMessage('');
    const data = await check();
    if (data?.network_protection === 'protected') onChanged();
  };

  const run = async (action: 'install' | 'remove') => {
    setAsking(null);
    setMessage('');
    setBusy('Waiting for Windows. Answer the permission prompt, then wait while the rules are set.');
    try {
      const { data } = await apiPost('/api/v1/protection/setup/', isJobAccepted, { body: { action, confirm: true } });
      for (;;) {
        const job = (await apiGet(`/api/v1/jobs/${data.job_id}/`, isJob)).data;
        if (FINISHED.includes(job.state)) {
          setMessage(job.state === 'succeeded'
            ? action === 'install' ? 'Protection was set up and checked.' : 'The protection rules were removed.'
            : SETUP_ERRORS[job.error_code] ?? FAILED);
          break;
        }
        await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      }
    } catch (error) {
      setMessage(problem(error));
      setBusy('');
      return;
    }
    await check();
    onChanged();
  };

  const state = found?.network_protection;
  return (
    <section className="setup panel" aria-labelledby="protection-title">
      <div className="setup-head">
        <span className="setup-mark" data-good={state === 'protected'}><Icon name="lock" className="size-6" /></span>
        <div className="min-w-0">
          <h3 id="protection-title" className="text-lg">{state ? HEADLINES[state] : 'Editor protection'}</h3>
          <p className="text-sm text-muted">{PROTECTION_WHY}</p>
        </div>
      </div>

      <p role="status" className="setup-status">{busy || message}</p>

      {asking === null ? (
        <div className="flex flex-wrap gap-2">
          {found?.setup_available && state !== 'protected' && (
            <button type="button" className="button" disabled={busy !== ''} onClick={() => setAsking('install')}>
              {state === 'ineffective' ? 'Repair protection' : 'Set up protection'}
            </button>
          )}
          <button type="button" className="button-quiet" disabled={busy !== ''} onClick={() => void recheck()}>
            Check again
          </button>
          {found?.setup_available && (state === 'protected' || state === 'ineffective') && (
            <button type="button" className="button-quiet" disabled={busy !== ''} onClick={() => setAsking('remove')}>
              Remove protection
            </button>
          )}
        </div>
      ) : (
        <div className="setup-confirm" role="group" aria-label="Confirm the change">
          {asking === 'install' ? (
            <>
              <p className="font-semibold">This changes Windows Firewall on this computer</p>
              <ul>
                <li>Adds rules that stop the {found?.programs} LibreOffice programs from using the network.</li>
                <li>This also applies when you use LibreOffice without this application, for example its online update check.</li>
                <li>Browsers and other applications are not changed. You can remove the rules here at any time.</li>
                <li>Needs an administrator. This setup has not yet been proven on a separate test computer.</li>
              </ul>
            </>
          ) : (
            <p>
              This removes only the rules this application added. Documents can then not be created or opened here
              until protection is set up again.
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button type="button" className="button" onClick={() => void run(asking)}>
              {asking === 'install' ? 'Continue and ask Windows' : 'Remove the rules'}
            </button>
            <button type="button" className="button-quiet" onClick={() => setAsking(null)}>Cancel</button>
          </div>
        </div>
      )}

      {found && (
        <details className="setup-details">
          <summary>Diagnostic details</summary>
          <dl className="facts">
            <div><dt>Result of the check</dt><dd>{found.network_protection}</dd></div>
            <div><dt>What it found</dt><dd>{found.problems.join('; ') || 'No problems'}</dd></div>
            <div><dt>LibreOffice programs to cover</dt><dd>{found.programs}</dd></div>
            <div><dt>Firewall rule group</dt><dd>{found.rule_group}</dd></div>
          </dl>
          <p className="text-sm text-muted">
            The check reads the rules. It cannot prove that traffic is blocked: that needs a capture on a test computer.
          </p>
        </details>
      )}
    </section>
  );
}
