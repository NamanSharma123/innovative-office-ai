/**
 * The per-launch token comes only from the desktop shell's native bridge (threat model SR-06, SR-24).
 * It is never read from the URL, the page, cookies or storage, and the UI keeps it in memory only.
 * The native side of this contract is built in P1-08.
 */

declare global {
  interface Window {
    pywebview?: { api?: { get_session_token?: () => Promise<unknown> } };
  }
}

const TOKEN = /^[A-Za-z0-9_-]{43,200}$/;

export type TokenSource = () => Promise<string | null>;

function bridgeCall() {
  const api = window.pywebview?.api;
  return typeof api?.get_session_token === 'function' ? api : null;
}

function waitForBridge(waitMs: number): Promise<void> {
  if (bridgeCall()) return Promise.resolve();
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      window.removeEventListener('pywebviewready', done);
      resolve();
    };
    const timer = setTimeout(done, waitMs);
    window.addEventListener('pywebviewready', done);
  });
}

async function readToken(waitMs: number): Promise<string | null> {
  await waitForBridge(waitMs);
  try {
    const value = await bridgeCall()?.get_session_token?.();
    return typeof value === 'string' && TOKEN.test(value) ? value : null;
  } catch {
    return null;
  }
}

/** Asks the bridge once and remembers a successful answer; a failed attempt can be retried. */
export function createBridgeTokenSource(waitMs = 2000): TokenSource {
  let pending: Promise<string | null> | null = null;
  return () => {
    pending ??= readToken(waitMs).then((token) => {
      if (token === null) pending = null;
      return token;
    });
    return pending;
  };
}
