/**
 * Client-side latency (V3-METRICS): performance.now() from user action through fetch, parsing and visible
 * render. Server durations come from Server-Timing and are never subtracted from client clocks.
 * Samples stay in memory; nothing is sent anywhere.
 */

export type ActionName = 'startup' | 'navigate' | 'service_check' | 'load_diagnostics';

export interface NetworkTiming {
  requestId: string | null;
  fetchMs: number;
  parseMs: number;
  bytes: number;
  serverMs: number | null;
  dbMs: number | null;
}

export interface ActionTiming {
  action: ActionName;
  outcome: 'ok' | 'error';
  totalMs: number;
  renderMs: number | null;
  network: NetworkTiming | null;
}

export const MAX_SAMPLES = 100;
const samples: ActionTiming[] = [];

export function record(sample: ActionTiming): void {
  samples.push(sample);
  if (samples.length > MAX_SAMPLES) samples.shift();
}

export function recorded(): readonly ActionTiming[] {
  return samples.slice();
}

export function clearTimings(): void {
  samples.length = 0;
}

/** Runs after the browser has had a chance to paint the committed update: an approximation of "visible". */
export function afterPaint(callback: () => void): void {
  requestAnimationFrame(() => setTimeout(callback, 0));
}

export interface PendingAction {
  /** Call when the data is ready and the state update has been requested. */
  rendered: (outcome: ActionTiming['outcome'], network?: NetworkTiming | null) => void;
}

export function startAction(action: ActionName, startedAt: number = performance.now()): PendingAction {
  return {
    rendered(outcome, network = null) {
      const dataReady = performance.now();
      afterPaint(() => {
        const end = performance.now();
        record({ action, outcome, totalMs: end - startedAt, renderMs: end - dataReady, network });
      });
    },
  };
}
