/** State of the local service, from the real health endpoint with bounded backoff. */
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, apiGet, isHealth, type Health } from './api';
import type { TokenSource } from './session';
import { startAction, type PendingAction } from './timing';

export type Connection =
  | { state: 'connecting' }
  | { state: 'connected'; health: Health; token: string }
  | { state: 'no_session' }
  | { state: 'refused'; requestId: string | null }
  | { state: 'unreachable'; code: string };

export const HEALTHY_INTERVAL_MS = 15_000;
export const RETRY_DELAYS_MS = [2_000, 4_000, 8_000, 16_000, 30_000] as const;

export function retryDelay(failures: number): number {
  return RETRY_DELAYS_MS[Math.min(Math.max(failures, 1), RETRY_DELAYS_MS.length) - 1] ?? 30_000;
}

export function useConnection(tokenSource: TokenSource): { connection: Connection; retry: () => void } {
  const [connection, setConnection] = useState<Connection>({ state: 'connecting' });
  const [attempt, setAttempt] = useState(0);
  const manualStart = useRef<number | null>(null);
  const startupMeasured = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;

    const check = async () => {
      // A hidden window does not poll; it checks again on the next tick after it is shown.
      if (document.hidden && startupMeasured.current) {
        timer = setTimeout(check, HEALTHY_INTERVAL_MS);
        return;
      }
      let measured: PendingAction | null = null;
      if (!startupMeasured.current) measured = startAction('startup', 0);
      else if (manualStart.current !== null) measured = startAction('service_check', manualStart.current);
      manualStart.current = null;

      const token = await tokenSource();
      if (controller.signal.aborted) return;
      if (token === null) {
        // No bridge means no credential: stop instead of polling. "Try again" asks once more.
        setConnection({ state: 'no_session' });
        return;
      }
      try {
        const { data, network } = await apiGet('/api/v1/health/', token, isHealth, { signal: controller.signal });
        failures = 0;
        startupMeasured.current = true;
        setConnection({ state: 'connected', health: data, token });
        measured?.rendered('ok', network);
        timer = setTimeout(check, HEALTHY_INTERVAL_MS);
      } catch (error) {
        if (controller.signal.aborted) return;
        const failure = error instanceof ApiError ? error : new ApiError('unreachable', 'Unreachable');
        const refused = failure.status === 401 || failure.status === 403;
        setConnection(
          refused ? { state: 'refused', requestId: failure.requestId } : { state: 'unreachable', code: failure.code },
        );
        measured?.rendered('error', failure.network);
        if (!refused) {
          failures += 1;
          timer = setTimeout(check, retryDelay(failures));
        }
      }
    };

    void check();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [tokenSource, attempt]);

  const retry = useCallback(() => {
    manualStart.current = performance.now();
    setConnection({ state: 'connecting' });
    setAttempt((value) => value + 1);
  }, []);

  return { connection, retry };
}
