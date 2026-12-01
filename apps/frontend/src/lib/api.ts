/**
 * The only network access in the UI: same-origin calls to the local API. The UI holds no credential. The
 * desktop shell adds it to these requests inside WebView2 (threat model SR-24), so a page opened any other
 * way is refused by the server.
 */
import type { NetworkTiming } from './timing';

export type ApiPath = `/api/v1/${string}`;

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number | null = null,
    readonly requestId: string | null = null,
    readonly network: NetworkTiming | null = null,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export interface Health {
  status: 'ok';
  version: string;
  api_version: string;
}

export interface Latency {
  route: string;
  method: string;
  count: number;
  p50_ms: number;
  p95_ms: number;
  p99_ms: number;
}

export interface Resources {
  backend_rss_bytes: number | null;
  children_rss_bytes: number | null;
  child_processes: number | null;
  cpu_utilization_ratio: number | null;
  disk_free_bytes: number | null;
  dropped_log_records: number;
  latency: Latency[];
}

type Guard<T> = (value: unknown) => value is T;

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

export const isHealth: Guard<Health> = (value): value is Health =>
  isObject(value) && value.status === 'ok' && typeof value.version === 'string' && typeof value.api_version === 'string';

const isCount = (value: unknown) => value === null || typeof value === 'number';

export const isResources: Guard<Resources> = (value): value is Resources =>
  isObject(value) &&
  ['backend_rss_bytes', 'children_rss_bytes', 'child_processes', 'cpu_utilization_ratio', 'disk_free_bytes'].every(
    (key) => isCount(value[key]),
  ) &&
  typeof value.dropped_log_records === 'number' &&
  Array.isArray(value.latency);

export interface Job {
  id: string;
  kind: string;
  state: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  cancel_requested: boolean;
  progress: number;
  error_code: string;
  notice?: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

const JOB_STATES = ['queued', 'running', 'succeeded', 'failed', 'cancelled'];

export const isJob: Guard<Job> = (value): value is Job =>
  isObject(value) &&
  typeof value.id === 'string' && /^[0-9a-f]{32}$/.test(value.id) &&
  typeof value.kind === 'string' &&
  JOB_STATES.includes(value.state as string) &&
  typeof value.cancel_requested === 'boolean' &&
  typeof value.progress === 'number' &&
  typeof value.error_code === 'string' &&
  typeof value.created_at === 'string';

export const isJobList: Guard<Job[]> = (value): value is Job[] => Array.isArray(value) && value.every(isJob);

export const isJobAccepted: Guard<{ job_id: string }> = (value): value is { job_id: string } =>
  isObject(value) && typeof value.job_id === 'string';

export interface Engine {
  state: 'available' | 'missing' | 'unsupported' | 'untrusted';
  version: string | null;
  opening_enabled: boolean;
}

export const isEngine: Guard<Engine> = (value): value is Engine =>
  isObject(value) && ['available', 'missing', 'unsupported', 'untrusted'].includes(value.state as string) &&
  (value.version === null || typeof value.version === 'string') && typeof value.opening_enabled === 'boolean';

export interface RecentDocument {
  id: number;
  name: string;
  opened_at: string;
}

export const isRecentList: Guard<RecentDocument[]> = (value): value is RecentDocument[] =>
  Array.isArray(value) && value.every((item) =>
    isObject(item) && typeof item.id === 'number' && typeof item.name === 'string' && typeof item.opened_at === 'string');

export const isCreateResult: Guard<{ selected: boolean; job_id: string | null }> = (
  value,
): value is { selected: boolean; job_id: string | null } =>
  isObject(value) && typeof value.selected === 'boolean' &&
  (value.job_id === null || (typeof value.job_id === 'string' && /^[0-9a-f]{32}$/.test(value.job_id)));

export const isOpenResult: Guard<{ opened: boolean; name: string | null }> = (
  value,
): value is { opened: boolean; name: string | null } =>
  isObject(value) && typeof value.opened === 'boolean' && (value.name === null || typeof value.name === 'string');

function serverTiming(header: string | null, name: string): number | null {
  const match = header?.match(new RegExp(`(?:^|,)\\s*${name};dur=([0-9]+(?:\\.[0-9]+)?)`));
  return match ? Number(match[1]) : null;
}

export interface Exchange<T> {
  data: T;
  network: NetworkTiming;
}

export interface RequestOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
  /** Small fixed choices only. The client never sends paths. */
  body?: { type?: string; recent_id?: number };
}

const SAFE_PATH = /^\/api\/v1\/(?:[a-z0-9-]+\/)+$/;

export function apiGet<T>(path: ApiPath, guard: Guard<T>, options?: RequestOptions): Promise<Exchange<T>> {
  return request('GET', path, guard, options);
}

/** Without a body, an empty JSON object is sent. */
export function apiPost<T>(path: ApiPath, guard: Guard<T>, options?: RequestOptions): Promise<Exchange<T>> {
  return request('POST', path, guard, options);
}

async function request<T>(
  method: 'GET' | 'POST',
  path: ApiPath,
  guard: Guard<T>,
  { signal, timeoutMs = 5000, body: input }: RequestOptions = {},
): Promise<Exchange<T>> {
  // The shell attaches the credential to local API requests only; the UI also refuses anything else.
  if (!SAFE_PATH.test(path)) throw new ApiError('invalid_path', 'The request was not sent.');
  const controller = new AbortController();
  const cancel = () => controller.abort();
  signal?.addEventListener('abort', cancel);
  if (signal?.aborted) cancel();
  const timer = setTimeout(cancel, timeoutMs);
  const started = performance.now();
  try {
    const response = await fetch(path, {
      method,
      headers: method === 'POST'
        ? { Accept: 'application/json', 'Content-Type': 'application/json' }
        : { Accept: 'application/json' },
      body: method === 'POST' ? JSON.stringify(input ?? {}) : undefined,
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
      referrerPolicy: 'no-referrer',
      signal: controller.signal,
    });
    const text = await response.text();
    const received = performance.now();
    let body: unknown = null;
    try {
      body = JSON.parse(text);
    } catch {
      // Handled below: a non-JSON body is never treated as data.
    }
    const header = response.headers.get('Server-Timing');
    const network: NetworkTiming = {
      requestId: response.headers.get('X-Request-ID'),
      fetchMs: received - started,
      parseMs: performance.now() - received,
      bytes: new TextEncoder().encode(text).length,
      serverMs: serverTiming(header, 'app'),
      dbMs: serverTiming(header, 'db'),
    };
    if (!response.ok) {
      const code = isObject(body) && typeof body.code === 'string' ? body.code : 'http_error';
      const message = isObject(body) && typeof body.message === 'string' ? body.message : 'The request failed.';
      throw new ApiError(code, message, response.status, network.requestId, network);
    }
    if (!guard(body)) {
      throw new ApiError('invalid_response', 'The local service sent an unexpected reply.', response.status, network.requestId, network);
    }
    return { data: body, network };
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (signal?.aborted) throw new ApiError('cancelled', 'The request was cancelled.');
    if (controller.signal.aborted) throw new ApiError('timeout', 'The local service did not answer in time.');
    throw new ApiError('unreachable', 'The local service could not be reached.');
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', cancel);
  }
}
