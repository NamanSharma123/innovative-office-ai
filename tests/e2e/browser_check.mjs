/**
 * Drives headless Edge over the DevTools protocol against the real local server. Developer tool only.
 * Input (stdin JSON, so the token never appears in a command line): {url, token, edge, profile, outDir, reloads}.
 * Request interception here is a TEST STAND-IN for the desktop shell's header injection (tests/native covers the real one).
 * Output: one JSON report on stdout. Network results cover this page only, not browser or OS processes.
 */
import { spawn } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const input = JSON.parse(readFileSync(0, 'utf8'));
const { url, token, edge, profile, outDir, reloads } = input;

const browser = spawn(edge, [
  '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run',
  '--no-default-browser-check', '--disable-background-networking', '--disable-component-update', '--disable-sync',
  '--disable-extensions', 'about:blank',
], { stdio: 'ignore' });

async function waitFor(check, what, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const value = await check();
    if (value) return value;
    if (Date.now() > deadline) throw new Error(`timed out waiting for ${what}`);
    await sleep(25);
  }
}

const portFile = join(profile, 'DevToolsActivePort');
const [port, wsPath] = (await waitFor(() => existsSync(portFile) && readFileSync(portFile, 'utf8').includes('\n')
  && readFileSync(portFile, 'utf8'), 'the browser')).trim().split('\n');
const socket = new WebSocket(`ws://127.0.0.1:${port}${wsPath}`);
await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });

let nextId = 0;
let sessionId;
const waiting = new Map();
const requests = [];
const problems = [];
socket.onmessage = ({ data }) => {
  const message = JSON.parse(data);
  if (message.method === 'Fetch.requestPaused') {
    const { requestId, request } = message.params;
    const headers = Object.entries({ ...request.headers, Authorization: `Bearer ${token}` })
      .map(([name, value]) => ({ name, value }));
    void send('Fetch.continueRequest', { requestId, headers }).catch(() => {});
  } else if (message.id) {
    const pending = waiting.get(message.id);
    waiting.delete(message.id);
    if (message.error) pending.reject(new Error(message.error.message));
    else pending.resolve(message.result);
  } else if (message.method === 'Network.requestWillBeSent') requests.push(message.params.request.url);
  else if (message.method === 'Runtime.exceptionThrown') problems.push(`exception: ${message.params.exceptionDetails.text}`);
  else if (message.method === 'Log.entryAdded' && message.params.entry.level === 'error') {
    problems.push(`${message.params.entry.source}: ${message.params.entry.text} ${message.params.entry.url ?? ''}`);
  }
};
function send(method, params = {}, session = sessionId) {
  const id = ++nextId;
  socket.send(JSON.stringify({ id, method, params, sessionId: session }));
  return new Promise((resolve, reject) => waiting.set(id, { resolve, reject }));
}
async function evaluate(expression) {
  const result = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(`evaluate failed: ${expression}`);
  return result.result.value;
}
const text = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)})?.textContent ?? null`);
const waitStatus = (label) => waitFor(async () => (await text('.status-badge')) === label, `status "${label}"`);
const waitHeading = (label) => waitFor(async () => (await text('h1')) === label, `heading "${label}"`);

async function press(key, code, extra = {}) {
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key, windowsVirtualKeyCode: code, ...extra });
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key, windowsVirtualKeyCode: code });
}
const focused = () => evaluate(`(() => { const e = document.activeElement; return {
  tag: e.tagName, text: e.textContent.slice(0, 40), outline: getComputedStyle(e).outlineStyle }; })()`);
const viewport = (width, height) => send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
async function screenshot(name) {
  const { data } = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(join(outDir, name), Buffer.from(data, 'base64'));
}

const CONTRAST = `(() => {
  const parse = (c) => (c.match(/[\\d.]+/g) ?? []).map(Number);
  const lum = ([r, g, b]) => [r, g, b].map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; })
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const background = (e) => { for (; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor);
    if (c.length === 3 || c[3] === 1) return c; } return [255, 255, 255]; };
  const failures = []; let checked = 0;
  for (const e of document.querySelectorAll('body *')) {
    if (![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue;
    const style = getComputedStyle(e); const box = e.getBoundingClientRect();
    if (box.width <= 1 || box.height <= 1 || style.visibility === 'hidden' || box.bottom < 0 || e.closest('.skip-link')) continue;
    const bg = background(e);
    let alpha = 1; for (let n = e; n; n = n.parentElement) alpha *= Number(getComputedStyle(n).opacity);
    const fg = parse(style.color).slice(0, 3).map((v, i) => v * alpha + bg[i] * (1 - alpha));
    const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x);
    const ratio = (a + 0.05) / (b + 0.05);
    const large = parseFloat(style.fontSize) >= 24 || (parseFloat(style.fontSize) >= 18.66 && Number(style.fontWeight) >= 700);
    checked += 1;
    if (ratio < (large ? 3 : 4.5)) failures.push({ text: e.textContent.trim().slice(0, 40), ratio: Number(ratio.toFixed(2)) });
  }
  return { checked, failures };
})()`;

const report = {};
try {
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' }, undefined);
  ({ sessionId } = await send('Target.attachToTarget', { targetId, flatten: true }, undefined));
  for (const domain of ['Page', 'Runtime', 'Network', 'Log']) await send(`${domain}.enable`);
  await viewport(1280, 860);
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.__csp = [];
    addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI));
    new MutationObserver((_, observer) => {
      if (document.querySelector('.status-badge')?.textContent === 'Local service ready') {
        window.__readyAt = performance.now(); observer.disconnect();
      }
    }).observe(document, { subtree: true, childList: true, characterData: true });` });

  // 1. Without the shell's credential, the page is refused and stops asking.
  await send('Page.navigate', { url });
  await waitStatus('Not connected');
  await sleep(2500);
  report.noSession = {
    alert: await text('[role=alert] p'),
    apiRequests: requests.filter((u) => u.includes('/api/')).length,
    csp: await evaluate('window.__csp'),
  };
  await screenshot('no-session.png');
  // The refusal itself is logged by the browser as a 401 error; it is expected only here.
  report.noSession.problems = problems.splice(0);

  // 2. With the stand-in credential.
  await send('Fetch.enable', { patterns: [{ urlPattern: `${url}api/v1/*` }] });
  const loads = [];
  for (let index = 0; index <= reloads; index += 1) {
    await evaluate('window.__stale = true');
    if (index === 0) await send('Page.navigate', { url: `${url}?run=first` });
    else await send('Page.reload');
    await waitFor(() => evaluate('!window.__stale && window.__readyAt > 0').catch(() => false), 'a ready dashboard');
    loads.push(await evaluate(`({ readyMs: window.__readyAt,
      fcpMs: performance.getEntriesByName('first-contentful-paint')[0]?.startTime ?? null })`));
  }
  report.loads = loads;
  report.initialResources = await evaluate(
    `performance.getEntriesByType('resource').map((r) => r.name.replace(location.origin, ''))`);

  // 3. Keyboard only.
  await send('Page.reload');
  await sleep(100);
  await waitStatus('Local service ready');
  const order = [];
  for (let index = 0; index < 8; index += 1) {
    await press('Tab', 9);
    order.push(await focused());
  }
  report.tabOrder = order;
  for (let index = 0; index < 5; index += 1) await press('Tab', 9, { modifiers: 8 });
  await press('Enter', 13, { text: '\r' });
  await waitHeading('Recent');
  await waitFor(async () => (await focused()).tag === 'H1', 'focus on the new heading');
  report.keyboardNavigation = await focused();
  await send('Page.reload');
  await sleep(100);
  await waitStatus('Local service ready');
  await press('Tab', 9);
  await press('Enter', 13, { text: '\r' });
  report.skipTarget = await evaluate('document.activeElement.id');

  // 4. Every screen, three widths, both themes.
  const layout = [];
  const contrast = [];
  const routes = [['home', 'Home'], ['recent', 'Recent'], ['writer', 'Writer'], ['sheets', 'Sheets'],
    ['slides', 'Slides'], ['templates', 'Templates'], ['pdf', 'PDF Studio'], ['ocr', 'Document OCR'],
    ['locker', 'Secure Locker'], ['ai', 'AI Assistant'], ['translator', 'Translator'], ['recovery', 'Recovery'],
    ['macros', 'Macro Manager'], ['jobs', 'Jobs'], ['settings', 'Settings']];
  for (const theme of ['light', 'dark']) {
    await evaluate(`document.documentElement.dataset.theme = '${theme}'`);
    for (const [route, heading] of routes) {
      for (const width of [1280, 800, 480]) {
        await viewport(width, 860);
        await evaluate(`location.hash = '#/${route}'`);
        await waitHeading(heading);
        if (route === 'settings') await waitFor(() => evaluate("!!document.querySelector('.data-table')"), 'diagnostics');
        layout.push({ theme, route, width, ...(await evaluate(`(() => { const m = document.querySelector('main'); return {
          pageOverflow: document.documentElement.scrollWidth - innerWidth, mainOverflow: m.scrollWidth - m.clientWidth,
          pageOverflowY: document.documentElement.scrollHeight - innerHeight,
          wide: [...m.querySelectorAll('*')].filter((e) => e.getBoundingClientRect().right > m.getBoundingClientRect().right + 1)
            .slice(0, 8).map((e) => e.tagName + '.' + e.className + ' ' + (e.textContent ?? '').slice(0, 40)) }; })()`)) });
        if (width !== 800) contrast.push({ theme, route, width, ...(await evaluate(CONTRAST)) });
        if (['home', 'settings'].includes(route) && width !== 800) await screenshot(`${route}-${theme}-${width}.png`);
      }
    }
  }
  report.layout = layout;
  report.contrast = contrast;

  await viewport(1280, 860);
  // A real job, started and followed through the UI.
  await evaluate("location.hash = '#/settings'");
  await waitHeading('Settings');
  await evaluate("[...document.querySelectorAll('button')].find((b) => b.textContent === 'Back up application data').click()");
  await waitFor(async () => ((await text('main')) ?? '').includes('Backup started'), 'backup accepted');
  await evaluate("location.hash = '#/jobs'");
  await waitHeading('Jobs');
  await waitFor(async () => ((await text('main li')) ?? '').includes('Completed'), 'backup completed');
  report.jobRow = await text('main li');
  await screenshot('jobs-with-backup.png');
  await evaluate("location.hash = '#/settings'");
  // The table is built from the samples recorded so far: "load diagnostics" is recorded when its request finishes,
  // which can be after the first row is drawn. Wait for the rows the test needs, and re-open the screen (a new render
  // of the recorded samples) instead of reading too early.
  const readRows = () => evaluate(`[...document.querySelectorAll('.data-table tbody tr')].map((r) =>
    [...r.children].map((c) => c.textContent))`);
  const hasTiming = async () => {
    const rows = await readRows();
    return ['navigate', 'load diagnostics'].every((name) => rows.some((row) => row[0] === name));
  };
  for (let attempt = 0; ; attempt += 1) {
    try {
      await waitFor(hasTiming, 'the navigation and diagnostics timing rows', 6000);
      break;
    } catch (error) {
      if (attempt >= 3) throw error;
      await evaluate("location.hash = '#/jobs'");
      await waitHeading('Jobs');
      await evaluate("location.hash = '#/settings'");
      await waitHeading('Settings');
    }
  }
  report.diagnostics = await text('.facts + .space-y-4, main');
  report.timingRows = await readRows();

  // 5. The token must stay in memory.
  report.leaks = await evaluate(`(() => { const t = ${JSON.stringify(token)}; return {
    dom: document.documentElement.outerHTML.includes(t), url: location.href.includes(t), cookie: document.cookie,
    localStorage: localStorage.length, sessionStorage: sessionStorage.length }; })()`);
  report.csp = await evaluate('window.__csp');
  report.requestsWithToken = requests.filter((u) => u.includes(token)).length;
  report.foreignRequests = requests.filter((u) => !u.startsWith(url) && !u.startsWith('data:') && u !== 'about:blank');
  report.requestCount = requests.length;
  report.problems = problems;
  report.browserVersion = (await send('Browser.getVersion', {}, undefined)).product;
} catch (error) {
  report.error = String(error.message).replaceAll(token, '[token]');
  report.problems = problems;
} finally {
  await Promise.race([send('Browser.close', {}, undefined).catch(() => {}), sleep(5000)]);
  socket.close();
  browser.kill();
}
process.stdout.write(JSON.stringify(report));
