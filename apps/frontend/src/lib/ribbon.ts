import { linux, shortcut } from './device';

/** The parts of the ribbon a person can arrange. The settings hold names from these lists; any other name is ignored. */
export const QUICK_COMMANDS = {
  save: 'Save', undo: 'Undo', redo: 'Redo', print: 'Print', pdf: 'Save as PDF', cut: 'Cut', copy: 'Copy', paste: 'Paste',
  bold: 'Bold', italic: 'Italic', underline: 'Underline', image: 'Insert image',
} as const;
export type QuickCommand = keyof typeof QUICK_COMMANDS;
export const QUICK_DEFAULT: QuickCommand[] = ['save', 'undo', 'redo'];
export const QUICK_LIMIT = 8;

/** File, Home and Help always stay, so that nobody can hide the way back. */
export const HIDEABLE = ['Insert', 'Draw', 'Design', 'Layout', 'References', 'Mailings', 'Review', 'Formulas', 'Data', 'Transitions',
  'Animations', 'View'] as const;

export const SHORTCUTS: Record<string, string> = {
  save: '⌘S', undo: '⌘Z', redo: '⇧⌘Z', print: '⌘P', cut: '⌘X', copy: '⌘C', paste: '⌘V', bold: '⌘B', italic: '⌘I', underline: '⌘U',
  all: '⌘A', find: '⌘F', left: '⌘L', center: '⌘E', right: '⌘R', justify: '⌘J', present: 'F5',
};
export const tip = (op: string, label: string) => SHORTCUTS[op] ? `${label} (${shortcut(SHORTCUTS[op])})` : label;

/** The same shortcut in the form that a screen reader announces. */
export const ariaKeys = (op: string) => SHORTCUTS[op]?.replace('⇧⌘', linux ? 'Control+Shift+' : 'Shift+Meta+').replace('⌘', linux ? 'Control+' : 'Meta+');

export const quickCommands = (chosen: readonly string[] | undefined): QuickCommand[] =>
  (chosen ?? QUICK_DEFAULT).filter((name): name is QuickCommand => Object.hasOwn(QUICK_COMMANDS, name));

/** The people typed or pasted for a mail merge, checked here only to help while typing; the service checks again. */
export function readPeople(text: string): { fields: string[]; count: number; problem: string } {
  const lines = text.split('\n').filter((line) => line.trim());
  const mark = lines[0]?.includes('\t') ? '\t' : ',';
  const fields = (lines[0] ?? '').split(mark).map((name) => name.trim());
  const count = Math.max(0, lines.length - 1);
  const named = fields.every((name) => /^(?:[A-Za-z]|[\u0900-\u097f])(?:[A-Za-z0-9 ]|[\u0900-\u097f]){0,29}$/u.test(name));
  const problem = !lines.length ? '' : !named || fields.length > 12 || new Set(fields).size !== fields.length
    ? 'Start with one line of different field names, such as Name, City.'
    : lines.slice(1).some((line) => line.split(mark).length > fields.length) ? 'A line has more values than there are fields.'
      : count > 50 ? 'Use at most 50 people at a time.' : '';
  return { fields, count, problem };
}
