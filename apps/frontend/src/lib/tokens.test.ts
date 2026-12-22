/**
 * The Aurora Elite colours are read from the real stylesheet and checked for contrast (WCAG 2.1 AA: 4.5:1 for text).
 * A colour that fails here cannot ship by accident.
 */
import { readFileSync } from 'node:fs';

import { expect, test } from 'vitest';

const css = readFileSync('src/index.css', 'utf-8').replace(/\r\n/g, '\n');

function block(start: string): Record<string, string> {
  const from = css.indexOf(start);
  expect(from).toBeGreaterThanOrEqual(0);
  const body = css.slice(from, css.indexOf('\n}', from));
  return Object.fromEntries([...body.matchAll(/(--[a-z0-9-]+):\s*(#[0-9a-f]{6})/gi)].map((m) => [m[1] ?? '', (m[2] ?? '').toLowerCase()]));
}

const colour = (tokens: Record<string, string>, name: string): string => tokens[name] ?? '#000000';
const light = block(':root {\n  color-scheme: light;');
// A theme block only lists what it changes; the rest is inherited from :root, exactly as in the browser.
const dark = { ...light, ...block(":root[data-theme='dark'] {") };
const systemDark = block(':root:not([data-theme=\'light\']):not([data-theme=\'dark\']) {');

const channel = (value: number) => {
  const c = value / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
};
const luminance = (hex: string) => {
  const n = parseInt(hex.slice(1), 16);
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
};
const ratio = (a: string, b: string) => {
  const first = luminance(a);
  const second = luminance(b);
  return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
};

const MODULES = ['writer', 'sheets', 'slides', 'pdf', 'ocr', 'locker', 'translator', 'formula'];

test.each([['Crystal White', light, ['ground', 'surface', 'raised', 'accent-soft']],
           ['Aurora Midnight', dark, ['ground', 'surface', 'raised', 'elevated']]] as const)(
  '%s: text, links and module colours reach 4.5:1 on its surfaces',
  (_name, tokens, surfaces) => {
    for (const surface of surfaces) {
      const background = colour(tokens, `--${surface}`);
      expect(background, surface).toBeTruthy();
      for (const text of ['ink', 'muted', 'accent-ink', ...MODULES]) {
        // the module colours carry icons and text on the plain surfaces only, not on the selected tint or on pop-ups
        if ((surface === 'accent-soft' || surface === 'elevated') && MODULES.includes(text)) continue;
        expect(ratio(colour(tokens, `--${text}`), background), `${text} on ${surface}`).toBeGreaterThanOrEqual(4.5);
      }
    }
    expect(ratio(colour(tokens, '--on-accent'), colour(tokens, '--accent')), 'text on a primary button').toBeGreaterThanOrEqual(4.5);
    expect(ratio(colour(tokens, '--on-accent'), colour(tokens, '--accent-hover')), 'text on a hovered primary button').toBeGreaterThanOrEqual(4.5);
  },
);

test('the midnight navigation keeps readable text in both themes', () => {
  for (const tokens of [light, dark]) {
    expect(ratio(colour(tokens, '--night-ink'), colour(tokens, '--night'))).toBeGreaterThanOrEqual(4.5);
    expect(ratio(colour(tokens, '--night-muted'), colour(tokens, '--night'))).toBeGreaterThanOrEqual(4.5);
  }
});

test('System on a dark system uses exactly the Aurora Midnight values', () => {
  for (const [name, value] of Object.entries(systemDark)) {
    expect(dark[name], name).toBe(value);
  }
});

test('the signature palette of the owner-approved design sheet is present', () => {
  expect(light['--accent']).toBe('#635bff');
  expect(light['--ground']).toBe('#f0f2fa');
  expect(light['--ink']).toBe('#202942');
  expect(light['--night']).toBe('#0b1026');
  expect(dark['--ground']).toBe('#0e1428');
  expect(dark['--surface']).toBe('#192139');
  expect(dark['--accent']).toBe('#9275ff');
  expect(dark['--focus']).toBe('#a5b4fc');
  expect(css).toContain('linear-gradient(135deg, #29235c 0%, #635bdf 60%, #438de0 100%)');
});
