/**
 * Command palette (Ctrl+K): goes to a screen, changes the theme or finds a recent file by name. It searches only what
 * the application already knows on this computer. It is not an assistant and does not pretend to be one.
 */
import { createContext, useContext, useEffect, useRef, useState } from 'react';

import { apiGet, isRecentList, type RecentDocument } from '../lib/api';
import { DOCUMENT_TYPES } from '../lib/catalog';
import { mac } from '../lib/macDrafts';
import { tellLive, useLive } from '../lib/macLive';
import { OFFICE_TEMPLATES } from '../lib/officeTemplates';
import { useReopen } from './documents';
import { useStartTemplate } from './templateGallery';
import { useEditorOverlay } from '../lib/editorOverlay';
import { savePreferences } from '../lib/preferences';
import { ROUTES, type RouteId } from '../lib/router';
import { setTheme, type Theme } from '../lib/theme';
import { Icon, type IconName } from './icons';

export const OpenPalette = createContext<() => void>(() => {});
export const useOpenPalette = () => useContext(OpenPalette);

export interface Command {
  id: string;
  name: string;
  hint: string;
  icon: IconName;
  run: () => void;
}

const go = (route: RouteId) => () => {
  window.location.hash = `#/${route}`;
};

const SHORTCUTS: readonly [string, string, IconName, RouteId][] = [
  ['Merge, split or compress a PDF', 'PDF Studio', 'merge', 'pdf'],
  ['Read text from a picture or scan', 'Document OCR', 'scan', 'ocr'],
  ['Translate English and Hindi', 'Translator', 'translate', 'translator'],
  ['Lock a file with a password', 'Secure Locker', 'lock', 'locker'],
  ['Write from a template', 'Templates', 'templates', 'templates'],
];

const ROUTE_ICONS: Record<RouteId, IconName> = {
  home: 'home', recent: 'recent', writer: 'writer', sheets: 'sheets', slides: 'slides', templates: 'templates',
  pdf: 'pdf', ocr: 'scan', locker: 'lock', ai: 'ai', translator: 'translate', formula: 'formula', recovery: 'recovery', macros: 'macros',
  jobs: 'jobs', settings: 'settings',
};
export const routeIcon = (route: RouteId) => ROUTE_ICONS[route];

/** `extra` holds what only this window can do: on the Mac, new documents, templates and opening a recent file. */
export function buildCommands(recent: readonly RecentDocument[], extra: readonly Command[] = [], open?: (item: RecentDocument) => void): Command[] {
  const theme = (value: Theme) => () => {
    setTheme(value);
    void savePreferences({ theme: value });
  };
  return [
    ...extra,
    ...ROUTES.map((route) => ({
      id: `go-${route.id}`, name: `Go to ${route.label}`, hint: 'Screen', icon: ROUTE_ICONS[route.id], run: go(route.id),
    })),
    ...SHORTCUTS.map(([name, hint, icon, route]) => ({ id: `do-${route}`, name, hint, icon, run: go(route) })),
    { id: 'theme-light', name: 'Use the light theme', hint: 'Appearance', icon: 'settings' as const, run: theme('light') },
    { id: 'theme-dark', name: 'Use the dark theme', hint: 'Appearance', icon: 'settings' as const, run: theme('dark') },
    ...recent.map((item) => ({
      id: `recent-${item.id}`, name: item.name, hint: 'Recent file', icon: 'file' as const, run: open && /\.(docx|xlsx|pptx)$/i.test(item.name) && !item.missing ? () => open(item) : go('recent'),
    })),
  ];
}

export function matches(command: Command, query: string): boolean {
  const text = `${command.name} ${command.hint}`.toLocaleLowerCase();
  return query.toLocaleLowerCase().split(/\s+/).every((word) => text.includes(word));
}

export function Palette({ connected, onClose }: { connected: boolean; onClose: () => void }) {
  // The palette is only mounted while it is open; an open document's editor window must not cover it.
  useEditorOverlay(true);
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const [recent, setRecent] = useState<RecentDocument[]>([]);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    input.current?.focus();
    return () => before?.focus();
  }, []);
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    // Without the list the palette still offers its commands.
    apiGet('/api/v1/documents/recent/', isRecentList, { signal: controller.signal })
      .then(({ data }) => setRecent(data), () => {});
    return () => controller.abort();
  }, [connected]);

  const { documents } = useLive('writer');
  const start = useStartTemplate();
  const reopen = useReopen();
  const kindOf = (name: string) => ({ docx: 'writer', xlsx: 'sheets', pptx: 'slides' } as const)[name.slice(-4).toLowerCase() as 'docx'];
  const extra: Command[] = mac ? [
    ...DOCUMENT_TYPES.map((type) => ({
      id: `new-${type.id}`, name: documents.some((doc) => doc.kind === type.id) ? `Return to the open ${type.name} document` : `New ${type.name} document`,
      hint: 'Create', icon: type.id, run: go(type.id),
    })),
    ...OFFICE_TEMPLATES.map((item) => ({
      id: `template-${item.id}`, name: `${item.name} template`, hint: 'Template', icon: 'templates' as const, run: () => {
        const refused = start(item.kind, item.id, item.name);
        if (refused) { tellLive(item.kind, refused); go(item.kind)(); }
      },
    })),
  ] : [];
  const open = mac ? (item: RecentDocument) => {
    const refused = reopen(item);
    if (refused) { tellLive(kindOf(item.name), refused); go(kindOf(item.name))(); }
  } : undefined;
  const found = buildCommands(recent, query ? extra : extra.slice(0, 3), open).filter((c) => matches(c, query));
  const selected = Math.min(index, Math.max(found.length - 1, 0));
  const choose = (command: Command | undefined) => {
    if (!command) return;
    onClose();
    command.run();
  };

  return (
    <div className="palette-back" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <input ref={input} value={query} placeholder="Type a command or a file name" aria-label="Search commands"
          role="combobox" aria-expanded="true" aria-controls="palette-list"
          aria-activedescendant={found[selected] ? `palette-${found[selected].id}` : undefined}
          onChange={(event) => { setQuery(event.target.value); setIndex(0); }}
          onKeyDown={(event) => {
            if (event.key === 'Escape') onClose();
            else if (event.key === 'Enter') choose(found[selected]);
            else if (event.key === 'ArrowDown') setIndex(Math.min(selected + 1, found.length - 1));
            else if (event.key === 'ArrowUp') setIndex(Math.max(selected - 1, 0));
            // The field is the only control: Tab stays inside the dialog.
            else if (event.key !== 'Tab') return;
            event.preventDefault();
          }} />
        <ul id="palette-list" role="listbox" aria-label="Results">
          {found.map((command, position) => (
            <li key={command.id} id={`palette-${command.id}`} role="option" aria-selected={position === selected}
              ref={(node) => { if (position === selected) node?.scrollIntoView?.({ block: 'nearest' }); }}
              onMouseMove={() => setIndex(position)} onClick={() => choose(command)}>
              <Icon name={command.icon} className="size-4 shrink-0 text-muted" />
              <span className="min-w-0 break-all">{command.name}</span>
              <span className="palette-hint">{command.hint}</span>
            </li>
          ))}
          {found.length === 0 && <li role="option" aria-selected="false">Nothing matches.</li>}
        </ul>
      </div>
    </div>
  );
}
