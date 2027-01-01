import { useEffect, useRef, type CSSProperties, type ReactNode } from 'react';

import type { Tool } from '../lib/catalog';
import { usePageReady } from '../lib/router';
import { Icon, type IconName } from './icons';

export const NOT_AVAILABLE = 'Not available in this build';

/**
 * The screen's heading and window title. After navigation, focus moves to the heading so keyboard and screen-reader
 * users follow.
 */
export function useHeading(title: string) {
  const heading = useRef<HTMLHeadingElement>(null);
  usePageReady(() => heading.current?.focus());
  useEffect(() => {
    document.title = `${title} - Innovative Office AI`;
  }, [title]);
  return heading;
}

export function Page({ title, intro, icon, tone, children }: {
  title: string; intro?: string; icon?: IconName; tone?: string; children: ReactNode;
}) {
  const heading = useHeading(title);
  return (
    <div style={tone ? ({ '--tone': tone } as CSSProperties) : undefined}>
      <header className="page-band">
        <div className="page-head">
          {icon && (
            <span className="page-mark">
              <Icon name={icon} className="size-6" />
            </span>
          )}
          <div className="min-w-0">
            <h1 ref={heading} tabIndex={-1} className="page-title">{title}</h1>
            {intro && <p className="max-w-prose text-muted">{intro}</p>}
          </div>
        </div>
      </header>
      <div className="page page-body space-y-5">{children}</div>
    </div>
  );
}

export const sectionId = (title: string) => `section-${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`;

export function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = sectionId(title);
  return (
    <section aria-labelledby={id}>
      <h2 id={id} tabIndex={-1} className="section-title">{title}</h2>
      <div className="mt-2.5">{children}</div>
    </section>
  );
}

/** A restriction or caution, stated where it applies. */
export function Notice({ children }: { children: ReactNode }) {
  return (
    <div className="notice">
      <Icon name="warning" className="size-5" />
      <div className="min-w-0">{children}</div>
    </div>
  );
}

export const PLANNED_NOTE = 'These are planned. None of them can be used in this build yet.';

/**
 * Not interactive on purpose: a feature that does not exist gets no button. The limitation is stated once
 * above the group, shown by the dashed outline, and repeated for screen readers on each item.
 */
export function ToolGrid({ tools }: { tools: readonly Tool[] }) {
  // Four items sit in two even rows; other counts use up to three columns.
  const columns = tools.length === 4 ? 'sm:grid-cols-2' : 'sm:grid-cols-2 lg:grid-cols-3';
  return (
    <>
      <p className="status-note mb-3">{PLANNED_NOTE}</p>
      <ul className={`grid gap-3 ${columns}`}>
        {tools.map((tool) => (
          <li key={tool.id} className="planned-tool">
            <Icon name={tool.icon} className="mt-0.5 size-6 shrink-0 text-muted" />
            <div>
              <h3 className="font-semibold">{tool.name}</h3>
              <p className="text-sm text-muted">{tool.summary}</p>
              <span className="sr-only">{NOT_AVAILABLE}</span>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="empty-state">
      <p className="font-semibold">{title}</p>
      <p className="mt-1 max-w-prose text-muted">{children}</p>
    </div>
  );
}
