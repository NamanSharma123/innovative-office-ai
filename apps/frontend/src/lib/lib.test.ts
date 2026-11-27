import { afterEach, expect, test, vi } from 'vitest';

import { ApiError, apiGet, isHealth, isResources, type ApiPath } from './api';
import { parseRoute } from './router';
import { createBridgeTokenSource } from './session';
import { MAX_SAMPLES, clearTimings, record, recorded } from './timing';
import { retryDelay } from './useConnection';

const TOKEN = 'a'.repeat(43);
const HEALTH = { status: 'ok', version: '1', api_version: 'v1' };

afterEach(() => {
  vi.unstubAllGlobals();
  delete window.pywebview;
  clearTimings();
});

test('the credential is only sent to fixed local API paths', async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal('fetch', fetchMock);
  const hostile = ['https://evil.test/api/v1/health/', '//evil.test/api/v1/health/', '/api/v1/../x/',
    '/api/v1/health/?next=//evil.test', '/metrics'];
  for (const path of hostile) {
    await expect(apiGet(path as ApiPath, TOKEN, isHealth)).rejects.toMatchObject({ code: 'invalid_path' });
  }
  expect(fetchMock).not.toHaveBeenCalled();
});

test('requests are locked down and timing is separated from parsing', async () => {
  const fetchMock = vi.fn().mockResolvedValue(
    new Response(JSON.stringify(HEALTH), { headers: { 'Server-Timing': 'app;dur=2.50, db;dur=0.25', 'X-Request-ID': 'abc' } }),
  );
  vi.stubGlobal('fetch', fetchMock);
  const { network } = await apiGet('/api/v1/health/', TOKEN, isHealth);
  expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({ credentials: 'omit', redirect: 'error', cache: 'no-store' });
  expect(network).toMatchObject({ requestId: 'abc', serverMs: 2.5, dbMs: 0.25, bytes: JSON.stringify(HEALTH).length });
});

test('bad replies, timeouts and cancellation are errors, never data', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<html>', { status: 200 })));
  await expect(apiGet('/api/v1/health/', TOKEN, isHealth)).rejects.toMatchObject({ code: 'invalid_response' });
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('plain', { status: 502 })));
  await expect(apiGet('/api/v1/health/', TOKEN, isHealth)).rejects.toMatchObject({ code: 'http_error', status: 502 });
  vi.stubGlobal('fetch', vi.fn((_path: string, init: RequestInit) => new Promise((_resolve, reject) => {
    const fail = () => reject(new DOMException('aborted', 'AbortError'));
    if (init.signal?.aborted) fail();
    init.signal?.addEventListener('abort', fail);
  })));
  await expect(apiGet('/api/v1/health/', TOKEN, isHealth, { timeoutMs: 5 })).rejects.toMatchObject({ code: 'timeout' });
  const controller = new AbortController();
  controller.abort();
  await expect(apiGet('/api/v1/health/', TOKEN, isHealth, { signal: controller.signal })).rejects.toBeInstanceOf(ApiError);
});

test('reply guards reject the wrong shape', () => {
  expect(isHealth({ status: 'down' })).toBe(false);
  expect(isResources(null)).toBe(false);
  expect(isResources({ dropped_log_records: 0, latency: [] })).toBe(false);
});

test('the token comes only from the bridge and must look like a token', async () => {
  window.history.replaceState(null, '', `/?token=${TOKEN}#token=${TOKEN}`);
  expect(await createBridgeTokenSource(5)()).toBeNull();
  window.history.replaceState(null, '', '/');

  for (const bad of ['short', 42, `${TOKEN} with space`]) {
    window.pywebview = { api: { get_session_token: () => Promise.resolve(bad) } };
    expect(await createBridgeTokenSource(5)()).toBeNull();
  }
  window.pywebview = { api: { get_session_token: () => Promise.reject(new Error('denied')) } };
  expect(await createBridgeTokenSource(5)()).toBeNull();
});

test('the bridge may appear late, is asked once, and a failure can be retried', async () => {
  const source = createBridgeTokenSource(500);
  const first = source();
  const call = vi.fn().mockResolvedValue(TOKEN);
  window.pywebview = { api: { get_session_token: call } };
  window.dispatchEvent(new Event('pywebviewready'));
  expect(await first).toBe(TOKEN);
  expect(await source()).toBe(TOKEN);
  expect(call).toHaveBeenCalledTimes(1);

  delete window.pywebview;
  const retrying = createBridgeTokenSource(5);
  expect(await retrying()).toBeNull();
  window.pywebview = { api: { get_session_token: call } };
  expect(await retrying()).toBe(TOKEN);
});

test('unknown routes fall back to home, backoff and timing storage are bounded', () => {
  expect(parseRoute('#/jobs')).toBe('jobs');
  expect(parseRoute('#/<script>')).toBe('home');
  expect([1, 2, 5, 50].map(retryDelay)).toEqual([2000, 4000, 30000, 30000]);
  for (let index = 0; index < MAX_SAMPLES + 20; index += 1) {
    record({ action: 'navigate', outcome: 'ok', totalMs: index, renderMs: null, network: null });
  }
  expect(recorded()).toHaveLength(MAX_SAMPLES);
  expect(recorded()[0]?.totalMs).toBe(20);
});
