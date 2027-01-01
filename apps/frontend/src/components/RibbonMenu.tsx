/** Drop-down parts of the ribbon. A menu is placed against the window, because the ribbon itself scrolls and would cut it off. */
import { useEffect, useRef, useState, type ReactNode } from 'react';

import { RibbonIcon } from './RibbonIcons';

export function RibbonMenu({ op, label, text, mode = 'line', disabled = false, children }: {
  /** `text` replaces the visible label, for a control that shows its current value. */
  op: string; label: string; text?: string; mode?: 'big' | 'line' | 'icon'; disabled?: boolean; children: (close: () => void) => ReactNode;
}) {
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  const holder = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  // Choosing something puts the keyboard back in the document, as closing any other ribbon control does.
  const close = () => {
    setAt(null);
    document.querySelector<HTMLTextAreaElement>('.lok-input')?.focus({ preventScroll: true });
  };
  const open = at !== null;

  useEffect(() => {
    if (!open) return;
    const outside = (event: Event) => {
      if (!holder.current?.contains(event.target as Node)) setAt(null);
    };
    const moved = () => setAt(null);
    document.addEventListener('pointerdown', outside);
    window.addEventListener('resize', moved);
    const box = panel.current;
    if (box) {
      const over = box.getBoundingClientRect().right - window.innerWidth + 8;
      if (over > 0) box.style.left = `${Math.max(8, box.offsetLeft - over)}px`;
      box.querySelector<HTMLElement>('input,button')?.focus({ preventScroll: true });
    }
    return () => {
      document.removeEventListener('pointerdown', outside);
      window.removeEventListener('resize', moved);
    };
  }, [open]);

  return (
    <div ref={holder} className="rb-menu" onKeyDown={(event) => {
      if (event.key !== 'Escape' || !open) return;
      event.stopPropagation();
      setAt(null);
      holder.current?.querySelector('button')?.focus();
    }}>
      <button type="button" className={`rb-button rb-${mode}`} data-op={op} aria-label={label} title={label}
        aria-haspopup="true" aria-expanded={open} disabled={disabled} onClick={(event) => {
          const box = event.currentTarget.getBoundingClientRect();
          setAt(open ? null : { left: box.left, top: box.bottom + 2 });
        }}>
        {text === undefined && <RibbonIcon name={op} />}
        {mode !== 'icon' && <span>{text ?? label}</span>}
        <svg className="rb-chevron" viewBox="0 0 10 6" aria-hidden="true"><path d="M1 1l4 4 4-4" /></svg>
      </button>
      {at && <div ref={panel} className="rb-drop" role="group" aria-label={label} style={at}
        onKeyDown={(event) => {
          if (event.target instanceof HTMLInputElement) return;
          const buttons = Array.from(event.currentTarget.querySelectorAll('button'));
          const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
          const index = buttons.indexOf(event.target as HTMLButtonElement);
          if (!step || index < 0) return;
          event.preventDefault();
          buttons[(index + step + buttons.length) % buttons.length]?.focus();
        }}>{children(close)}</div>}
    </div>
  );
}

export function MenuItems({ items, close }: { items: readonly (readonly [string, () => void])[]; close: () => void }) {
  return <>{items.map(([label, run]) => (
    <button type="button" className="rb-item" key={label} onClick={() => { close(); run(); }}>{label}</button>
  ))}</>;
}

/** Order matters: the service accepts only the position in this list, never a colour. */
export const COLOURS = [
  ['Black', '#000000'], ['Blue', '#2048b0'], ['Red', '#ad2525'], ['Green', '#187954'], ['Purple', '#7437a1'], ['Orange', '#b55508'],
  ['White', '#ffffff'], ['Yellow', '#fff200'], ['Grey', '#d9d9d9'], ['Light blue', '#bfd7f5'], ['Light green', '#c6e7c8'],
  ['Light orange', '#f8cbad'],
] as const;

export function Colours({ none, choose }: { none?: string; choose: (index: number) => void }) {
  return <>
    <div className="rb-swatches">
      {COLOURS.map(([name, value], index) => (
        <button type="button" key={name} aria-label={name} title={name} onClick={() => choose(index)}>
          <svg viewBox="0 0 20 20" aria-hidden="true"><rect width="20" height="20" fill={value} /></svg>
        </button>
      ))}
    </div>
    {none && <button type="button" className="rb-item" onClick={() => choose(COLOURS.length)}>{none}</button>}
  </>;
}

export function TableGrid({ choose }: { choose: (columns: number, rows: number) => void }) {
  const [size, setSize] = useState([0, 0]);
  const [columns = 0, rows = 0] = size;
  return <>
    <p className="rb-drop-title">{columns ? `${columns} × ${rows} table` : 'Insert table'}</p>
    <div className="rb-grid" onMouseLeave={() => setSize([0, 0])}>
      {Array.from({ length: 48 }, (_, index) => {
        const column = index % 8 + 1;
        const row = Math.floor(index / 8) + 1;
        return <button type="button" key={index} aria-label={`Insert ${column} × ${row}`} data-on={column <= columns && row <= rows}
          onMouseEnter={() => setSize([column, row])} onFocus={() => setSize([column, row])} onClick={() => choose(column, row)} />;
      })}
    </div>
  </>;
}

export function Ask({ label, action, limit, pattern, initial = '', submit }: {
  label: string; action: string; limit: number; pattern?: RegExp; initial?: string; submit: (value: string) => void;
}) {
  const [value, setValue] = useState(initial);
  const valid = value.trim() !== '' && (!pattern || pattern.test(value.trim()));
  return (
    <form className="rb-ask" onSubmit={(event) => {
      event.preventDefault();
      if (valid) submit(value.trim());
    }}>
      <label>{label}<input value={value} maxLength={limit} autoComplete="off" onChange={(event) => setValue(event.target.value)} /></label>
      <button className="button" disabled={!valid}>{action}</button>
      {!valid && value.trim() !== '' && <p role="alert">Use English or Hindi letters, digits, spaces or a dash.</p>}
    </form>
  );
}
