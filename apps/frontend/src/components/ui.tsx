import { useEffect, useRef, type ReactNode } from 'react';

import type { Tool } from '../lib/catalog';
import { usePageReady } from '../lib/router';
import { Icon } from './icons';

export const NOT_AVAILABLE = 'Not available in this build';

/** Page frame. After navigation, focus moves to the heading so keyboard and screen-reader users follow. */
export function Page({ title, intro, children }: { title: string; intro?: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  usePageReady(() => heading.current?.focus());
  useEffect(() => {
    document.title = `${title} - Innovative Office AI`;
  }, [title]);
  return (
    <div className="mx-auto w-full max-w-5xl px-5 py-6 sm:px-8">
      <h1 ref={heading} tabIndex={-1} className="page-title">{title}</h1>
      {intro && <p className="mt-1 max-w-prose text-muted">{intro}</p>}
      <div className="mt-6 space-y-8">{children}</div>
    </div>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = `section-${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`;
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="section-title">{title}</h2>
      <div className="mt-3">{children}</div>
    </section>
  );
}

/** Not interactive on purpose: a feature that does not exist gets no button. */
export function ToolGrid({ tools }: { tools: readonly Tool[] }) {
  return (
    <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {tools.map((tool) => (
        <li key={tool.id} className="panel flex gap-3 p-4">
          <Icon name={tool.icon} className="mt-0.5 size-6 shrink-0 text-accent" />
          <div>
            <h3 className="font-semibold">{tool.name}</h3>
            <p className="text-sm text-muted">{tool.summary}</p>
            <p className="status-note mt-2">{NOT_AVAILABLE}</p>
          </div>
        </li>
      ))}
    </ul>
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
