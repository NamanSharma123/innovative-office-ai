/** Parts around the ribbon: the document's name, Quick Access, sharing, the pen, letters for many people and the choices. */
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';

import { apiPost, isRevealed, type Preferences } from '../lib/api';
import { FILES } from '../lib/device';
import type { LiveDocument } from '../lib/macLive';
import { savePreferences, usePreferences } from '../lib/preferences';
import { HIDEABLE, QUICK_COMMANDS, QUICK_DEFAULT, QUICK_LIMIT, ariaKeys, quickCommands, readPeople, tip } from '../lib/ribbon';
import { RibbonIcon } from './RibbonIcons';
import { COLOURS, MenuItems, RibbonMenu } from './RibbonMenu';

export function DocumentName({ doc, modified }: { doc: LiveDocument; modified: boolean }) {
  const [value, setValue] = useState<string>();
  const dropped = useRef(false);
  return (
    <span className="rb-name">
      <h1 className="sr-only">{doc.name}</h1>
      <input className="editor-name" aria-label="Document name" maxLength={100} value={value ?? doc.name}
        title="Used as the file name when you save" size={Math.min(34, Math.max(8, (value ?? doc.name).length))}
        onFocus={(event) => { dropped.current = false; event.currentTarget.select(); }}
        onChange={(event) => setValue(event.target.value)}
        onBlur={() => { if (value !== undefined && !dropped.current) doc.rename(value); setValue(undefined); }}
        onKeyDown={(event) => {
          if (event.nativeEvent.isComposing || !['Enter', 'Escape'].includes(event.key)) return;
          event.preventDefault();
          dropped.current = event.key === 'Escape';
          event.currentTarget.blur();
          document.querySelector<HTMLTextAreaElement>('.lok-input')?.focus({ preventScroll: true });
        }} />
      {modified && <span aria-label="Unsaved changes" role="img" className="rb-dot" />}
    </span>
  );
}

/** Undo and Redo follow the engine; Cut and Copy need something selected. */
export function unavailable(doc: LiveDocument, op: string): boolean {
  const field = { undo: 'canundo', redo: 'canredo', cut: 'cancut', copy: 'cancut', group: 'cangroup', ungroup: 'canungroup' }[op];
  return !!field && doc.selection[field] === 'disabled';
}

export function QuickAccess({ doc, customise }: { doc: LiveDocument; customise: () => void }) {
  const chosen = quickCommands(usePreferences()?.quick_access);
  return (
    <div className="rb-access" role="toolbar" aria-label="Quick Access">
      {chosen.map((op) => (
        <button key={op} type="button" aria-label={QUICK_COMMANDS[op]} title={tip(op, QUICK_COMMANDS[op])} aria-keyshortcuts={ariaKeys(op)}
          disabled={!doc.id || (['save', 'print', 'pdf'].includes(op) && doc.busy) || unavailable(doc, op)}
          onClick={() => { if (op === 'save') doc.save(); else doc.send(op); }}><RibbonIcon name={op} /></button>
      ))}
      <button type="button" aria-label="Customise Quick Access and ribbon" title="Customise Quick Access and ribbon" onClick={customise}>
        <RibbonIcon name="customize" /></button>
    </div>
  );
}

export function ModeSelect({ doc }: { doc: LiveDocument }) {
  const writer = doc.kind === 'writer';
  const tracking = doc.selection.track === 'true';
  return (
    <select className="rb-mode" aria-label="Editing mode" title="Editing mode" disabled={!doc.id}
      value={doc.mode === 'view' ? 'view' : writer && tracking ? 'suggest' : 'edit'}
      onChange={(event) => {
        const mode = event.target.value;
        doc.setMode(mode === 'view' ? 'view' : 'edit');
        if (writer && mode !== 'view' && tracking !== (mode === 'suggest')) doc.send('track', '', mode === 'suggest' ? 1 : 0);
        document.querySelector<HTMLTextAreaElement>('.lok-input')?.focus({ preventScroll: true });
      }}>
      <option value="edit">Editing</option>
      {writer && <option value="suggest">Suggesting</option>}
      <option value="view">Viewing</option>
    </select>
  );
}

/** Sharing stays on this computer: it makes a file, or shows where the file is. */
export function ShareMenu({ doc }: { doc: LiveDocument }) {
  const [problem, setProblem] = useState('');
  const saved = doc.savedAs;
  const show = () => {
    setProblem('');
    apiPost('/api/v1/documents/recent/reveal/', isRevealed, { body: { recent_id: saved ?? 0 } })
      .catch(() => setProblem('The file could not be shown. It may have been moved.'));
  };
  return (
    <div className="rb-share">
      <RibbonMenu op="share" label="Share" disabled={!doc.id || doc.busy}>{(close) => <>
        <MenuItems close={close} items={[
          ['Save a copy…', () => doc.send('savecopy', `${doc.name.replace(/\.\w{4}$/, '')} copy`)], ['Save as PDF…', () => doc.send('pdf')], ['Print…', () => doc.send('print')],
          ...(saved ? [[`Show in ${FILES}`, show] as const] : []),
        ]} />
        <a className="rb-item" href="#/locker">Lock a saved file with a password</a>
        <p className="rb-note">Nothing is uploaded. Send the saved file yourself.</p>
      </>}</RibbonMenu>
      {problem && <span role="alert">{problem}</span>}
    </div>
  );
}

export function useDialog(open: boolean) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!open) return;
    const panel = dialog.current;
    // A test page has no dialogs of its own; there the panel is simply shown.
    if (panel?.showModal) panel.showModal();
    else panel?.setAttribute('open', '');
    return () => panel?.close?.();
  }, [open]);
  return dialog;
}

export function CustomiseDialog({ close }: { close: () => void }) {
  const preferences = usePreferences();
  const dialog = useDialog(true);
  const [problem, setProblem] = useState('');
  const quick = quickCommands(preferences?.quick_access);
  const hidden = preferences?.ribbon_hidden ?? [];
  const save = (change: Partial<Preferences>) => {
    setProblem('');
    void savePreferences(change).then((done) => { if (!done) setProblem('The choice could not be saved.'); });
  };
  const other = (list: readonly string[], name: string) => list.includes(name) ? list.filter((item) => item !== name) : [...list, name];
  return (
    <dialog ref={dialog} className="rb-dialog" aria-label="Customise the ribbon" onClose={close}>
      <h2>Customise the ribbon</h2>
      <fieldset disabled={!preferences}>
        <legend>Quick Access toolbar</legend>
        <div className="rb-choices">
          {Object.entries(QUICK_COMMANDS).map(([op, label]) => (
            <label key={op}><input type="checkbox" checked={quick.includes(op as keyof typeof QUICK_COMMANDS)}
              disabled={!quick.includes(op as keyof typeof QUICK_COMMANDS) && quick.length >= QUICK_LIMIT}
              onChange={() => save({ quick_access: other(quick, op) })} />{label}</label>
          ))}
        </div>
        <p className="rb-note">Up to {QUICK_LIMIT} commands, in the order you tick them.</p>
      </fieldset>
      <fieldset disabled={!preferences}>
        <legend>Tabs to show</legend>
        <div className="rb-choices">
          {HIDEABLE.map((name) => (
            <label key={name}><input type="checkbox" checked={!hidden.includes(name)}
              onChange={() => save({ ribbon_hidden: other(hidden, name) })} />{name}</label>
          ))}
        </div>
        <p className="rb-note">File, Home and Help always stay. A tab appears only in the editors that have it.</p>
      </fieldset>
      <fieldset disabled={!preferences}>
        <legend>Size</legend>
        <label><input type="checkbox" checked={!!preferences?.ribbon_compact}
          onChange={(event) => save({ ribbon_compact: event.target.checked })} />Compact ribbon</label>
      </fieldset>
      {problem && <p role="alert">{problem}</p>}
      <div className="rb-dialog-end">
        <button type="button" className="button-quiet" disabled={!preferences}
          onClick={() => save({ quick_access: [...QUICK_DEFAULT], ribbon_hidden: [], ribbon_compact: false })}>Reset</button>
        <button type="button" className="button" onClick={close}>Done</button>
      </div>
    </dialog>
  );
}

/** The groups in a row, with a button at each side when the window is too narrow for all of them. */
export function RibbonRow({ children }: { children: ReactNode }) {
  const row = useRef<HTMLDivElement>(null);
  const [more, setMore] = useState([false, false]);
  useLayoutEffect(() => {
    const box = row.current;
    if (!box) return;
    const measure = () => {
      const next = [box.scrollLeft > 4, box.scrollLeft + box.clientWidth < box.scrollWidth - 4];
      setMore((now) => now[0] === next[0] && now[1] === next[1] ? now : next);
    };
    measure();
    box.addEventListener('scroll', measure);
    const watcher = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(measure);
    watcher?.observe(box);
    return () => { box.removeEventListener('scroll', measure); watcher?.disconnect(); };
  }, []);
  const step = (direction: number) => row.current?.scrollBy({ left: direction * row.current.clientWidth * 0.7 });
  return <>
    {more[0] && <button type="button" className="rb-more" aria-label="Earlier ribbon commands" onClick={() => step(-1)}>‹</button>}
    <div className="rb-groups" ref={row}>{children}</div>
    {more[1] && <button type="button" className="rb-more" aria-label="More ribbon commands" onClick={() => step(1)}>›</button>}
  </>;
}

export const PEN_WIDTHS = [['Fine', 35], ['Medium', 90], ['Thick', 210]] as const;
export interface Pen {
  on: boolean; colour: number; width: number; strokes: number[][];
  set: (change: Partial<Omit<Pen, 'set'>>) => void;
}
export const inkText = (strokes: readonly number[][]) => strokes.map((stroke) => stroke.join(' ')).join(';');
const MAX_STROKES = 60;
const MAX_POINTS = 500;
const MAX_TEXT = 30000;

export function usePen(): Pen {
  const [state, setState] = useState({ on: false, colour: 1, width: 1, strokes: [] as number[][] });
  return { ...state, set: (change) => setState((now) => ({ ...now, ...change })) };
}

/** Strokes stay on this layer, in the document's own units, until the user adds them to the document. */
export function PenLayer({ pen, width, height }: { pen: Pen; width: number; height: number }) {
  const [line, setLine] = useState<number[]>([]);
  const full = pen.strokes.length >= MAX_STROKES || inkText(pen.strokes).length > MAX_TEXT - 12 * MAX_POINTS;
  const at = (event: React.PointerEvent) => {
    const box = event.currentTarget.getBoundingClientRect();
    return [Math.round(Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)) * width),
      Math.round(Math.min(1, Math.max(0, (event.clientY - box.top) / box.height)) * height)] as const;
  };
  const colour = COLOURS[pen.colour]?.[1];
  const thickness = (PEN_WIDTHS[pen.width]?.[1] ?? 90) * 0.567;
  return (
    <svg className="rb-pen" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label="Drawing area"
      onPointerDown={(event) => {
        event.stopPropagation();
        event.preventDefault();
        if (event.button !== 0 || full) return;
        event.currentTarget.setPointerCapture?.(event.pointerId);
        setLine([...at(event)]);
      }}
      onPointerMove={(event) => {
        if (!line.length || line.length >= 2 * MAX_POINTS) return;
        const [x, y] = at(event);
        if (Math.hypot(x - (line.at(-2) ?? 0), y - (line.at(-1) ?? 0)) >= 40) setLine([...line, x, y]);
      }}
      onPointerUp={(event) => {
        event.stopPropagation();
        // A tap has one point; the engine needs a line.
        if (line.length >= 4) pen.set({ strokes: [...pen.strokes, line] });
        setLine([]);
      }}
      onPointerCancel={() => setLine([])}>
      <rect width={width} height={height} fill="transparent" />
      {[...pen.strokes, line].map((stroke, index) => (
        <polyline key={index} points={stroke.join(' ')} fill="none" stroke={colour} strokeWidth={thickness} strokeLinecap="round"
          strokeLinejoin="round" />
      ))}
      {full && <title>Add this drawing before drawing more</title>}
    </svg>
  );
}

export function PeopleDialog({ value, save, close }: { value: string; save: (text: string) => void; close: () => void }) {
  const dialog = useDialog(true);
  const [text, setText] = useState(value);
  const people = readPeople(text);
  return (
    <dialog ref={dialog} className="rb-dialog" aria-label="Recipients" onClose={close}>
      <h2>Recipients</h2>
      <label>One person on each line, with the field names in the first line
        <textarea rows={9} value={text} maxLength={20000} spellCheck={false} placeholder={'Name,City\nAsha,Pune\nRavi,Delhi'}
          onChange={(event) => setText(event.target.value)} /></label>
      <p className="rb-note">You can paste rows copied from a sheet. The list stays in this window and is not saved.</p>
      {people.problem ? <p role="alert">{people.problem}</p>
        : <p role="status">{people.count === 1 ? '1 person' : `${people.count} people`}</p>}
      <div className="rb-dialog-end">
        <button type="button" className="button-quiet" onClick={close}>Cancel</button>
        <button type="button" className="button" disabled={!!people.problem || !people.count}
          onClick={() => { save(text); close(); }}>Use this list</button>
      </div>
    </dialog>
  );
}
