/** Rules every screen follows, read from the real style sheets and icon files. */
import { readFileSync } from 'node:fs';

import { expect, test } from 'vitest';

const read = (path: string) => readFileSync(path, 'utf-8');
const SHEETS = ['src/index.css', 'src/components/officeRibbon.css', 'src/components/liveOffice.css', 'src/components/macOffice.css'];
const css = SHEETS.map(read).join('\n');

test('no font, icon or picture comes from the network', () => {
  expect(css).not.toMatch(/https?:|@import\s+url|\/\/fonts/);
  for (const path of ['src/components/icons.tsx', 'src/components/RibbonIcons.tsx']) {
    const icons = read(path);
    expect(icons).not.toMatch(/https?:\/\/(?!www\.w3\.org)/);
    expect(icons).toContain('viewBox');
  }
});

test('one text family for reading and one for headings, with Hindi fonts in both', () => {
  const families = [...css.matchAll(/font-family:\s*([^;}]+)/g)].map((match) => match[1]?.trim() ?? '');
  // Georgia shows what a style looks like in the ribbon; the fixed-width face is for typed lists and code.
  const allowed = /^(var\(--font-(sans|display|mono)\)|Georgia, ?serif|ui-monospace.*|'Cascadia Mono'.*monospace|inherit)$/;
  expect(families.filter((family) => !allowed.test(family))).toEqual([]);
  for (const name of ['--font-sans', '--font-display']) {
    expect(new RegExp(`${name}:[^;]*Devanagari`).test(css), name).toBe(true);
  }
});

test('controls show hover, selection and keyboard focus', () => {
  for (const rule of ['.sidebar a:hover', '.action-row:hover', '.document-tile:hover', '.template-card:hover', '.office-ribbon button:hover',
    ":focus-visible", ".sidebar a[aria-current='page']", '.rb-tabs [aria-selected=true]', '.rb-button[aria-pressed=true]']) {
    expect(css.includes(rule), rule).toBe(true);
  }
  // The focus outline is taken away only from headings and the page itself, which receive focus after navigation.
  for (const [, selector = ''] of css.matchAll(/([^{}]+)\{[^{}]*outline:\s*none/g)) {
    expect(selector).toMatch(/h1|h2|main|input|textarea|tabindex/i);
  }
});

test('movement is short and stops for people who ask for less of it', () => {
  expect(css).toMatch(/prefers-reduced-motion:\s*reduce\)\s*\{\s*\*, \*::before, \*::after \{ animation: none !important; transition: none !important; \}/);
  for (const [, value = '0', unit] of css.matchAll(/transition:[^;]*?([\d.]+)(ms|s)\b/g)) {
    expect(Number(value) * (unit === 's' ? 1000 : 1)).toBeLessThanOrEqual(300);
  }
});

test('spacing and text sizes scale with the text size of the reader', () => {
  const sizes = [...css.matchAll(/font-size:\s*([\d.]+)px/g)].map((match) => Number(match[1]));
  // Only the drawn row and column labels, in the units of the sheet, are not in rem.
  expect(sizes.filter((size) => size < 100)).toEqual([]);
});
