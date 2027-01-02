/** The Mac template gallery: the built-in documents, and the ones the user saved. */
import { useCallback, useEffect, useState, type ReactNode } from 'react';

import { apiPost } from '../lib/api';
import { computer } from '../lib/device';
import { DOCUMENT_TYPES } from '../lib/catalog';
import { create, useDrafts, type Kind } from '../lib/macDrafts';
import { openTemplate, whenFree } from '../lib/macLive';
import { CATEGORIES, OFFICE_TEMPLATES, templatePicture } from '../lib/officeTemplates';
import { savePreferences, usePreferences } from '../lib/preferences';
import { Section } from './ui';

interface OwnTemplate { kind: Kind; template: string; name: string; png: string }
interface Reply { result: string; name?: string; templates?: OwnTemplate[]; blocked?: number }
const valid = (value: unknown): value is Reply => {
  if (!value || typeof value !== 'object' || typeof (value as Reply).result !== 'string') return false;
  const { templates } = value as Reply;
  return !templates || (Array.isArray(templates) && templates.every((item) => DOCUMENT_TYPES.some((type) => type.id === item.kind)
    && /^[0-9a-f]{32}$/.test(item.template) && typeof item.name === 'string' && /^[A-Za-z0-9+/=]*$/.test(item.png)));
};
const call = async (body: { operation: string; kind?: string; template?: string; name?: string }) =>
  (await apiPost('/api/v1/macos/templates/', valid, { body, timeoutMs: 900_000 })).data;

/** Opens a template in its editor and goes there. Returns what to say if it could not. */
export function useStartTemplate() {
  const { current } = useDrafts();
  return (kind: Kind, template: string, name: string): string => {
    if (!whenFree(kind, () => {
      // An unfinished draft keeps its own tab.
      if (current(kind).text) create(kind);
      openTemplate(current(kind), template, name);
      window.location.hash = `#/${kind}`;
    })) {
      const editor = DOCUMENT_TYPES.find((type) => type.id === kind)?.name;
      return `A document is already open in ${editor}. Close it first, then use this template.`;
    }
    return '';
  };
}

const TYPE = { writer: 'Writer', sheets: 'Sheets', slides: 'Slides' };
const FILES: Record<Kind, string> = { writer: 'Word file (.docx)', sheets: 'Excel file (.xlsx)', slides: 'PowerPoint file (.pptx)' };

export function TemplateCard({ name, kind, picture, use, children }: {
  name: string; kind: Kind; picture: string | undefined; use: () => void; children?: ReactNode;
}) {
  return (
    <li className="template-card" data-type={kind}>
      <button type="button" className="template-open" aria-label={`Use ${name}`} onClick={use}>
        <span className="template-picture"><img src={picture} alt="" loading="lazy" draggable={false} /></span>
        <span className="template-name">{name}</span>
        <span className="template-kind">{TYPE[kind]}</span>
      </button>
      {children}
    </li>
  );
}

function OwnTemplates({ start }: { start: (kind: Kind, template: string, name: string) => void }) {
  const [state, setState] = useState<Reply | 'failed' | null>(null);
  const [message, setMessage] = useState('');
  const [renaming, setRenaming] = useState<{ template: string; name: string }>();
  const [removing, setRemoving] = useState('');
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => call({ operation: 'list' }).then(setState, () => setState('failed')), []);
  useEffect(() => { void load(); }, [load]);

  const run = async (body: Parameters<typeof call>[0], done: (reply: Reply) => string) => {
    setMessage('');
    setBusy(true);
    try {
      const reply = await call(body);
      setMessage(reply.result === 'ok' ? done(reply) : reply.result === 'cancelled' ? '' : reply.result === 'unknown'
        ? `Choose a file that the editor on this ${computer} saved and that has not changed since.`
        : 'It could not be done. There may already be 50 templates, or a file with that name.');
    } catch { setMessage('The service did not respond. Nothing was changed.'); }
    setBusy(false);
    setRemoving('');
    setRenaming(undefined);
    await load();
  };
  const items = state && state !== 'failed' ? state.templates ?? [] : [];
  return (
    <Section title="My templates">
      <p className="status-note max-w-prose">Save one from the editor with File, Save as template. They are encrypted on this {computer}.</p>
      <div className="my-3 flex flex-wrap items-center gap-2">
        {DOCUMENT_TYPES.map((type) => (
          <button type="button" key={type.id} className="button-quiet" disabled={busy} title={FILES[type.id]}
            onClick={() => void run({ operation: 'import', kind: type.id }, () => 'The template was added.')}>Import for {type.name}</button>
        ))}
      </div>
      {message && <p role="status" className="mb-3">{message}</p>}
      {state === 'failed' && <p role="alert">Your templates could not be read.</p>}
      {state && state !== 'failed' && !!state.blocked && <p role="alert">{state.blocked} saved templates could not be read.</p>}
      {state && state !== 'failed' && !items.length && <p className="text-muted">You have not saved a template yet.</p>}
      <ul className="template-grid">
        {items.map((item) => (
          <TemplateCard key={item.template} name={item.name} kind={item.kind} picture={`data:image/png;base64,${item.png}`}
            use={() => start(item.kind, item.template, item.name)}>
            {renaming?.template === item.template ? (
              <form className="template-tools" onSubmit={(event) => {
                event.preventDefault();
                void run({ operation: 'rename', kind: item.kind, template: item.template, name: renaming.name.trim() }, () => 'Renamed.');
              }}>
                <input className="field" autoFocus aria-label="New name" maxLength={60} value={renaming.name}
                  onChange={(event) => setRenaming({ ...renaming, name: event.target.value })} />
                <button className="button" disabled={busy || !renaming.name.trim() || /[/\\:]/.test(renaming.name)}>Save name</button>
                <button type="button" className="button-quiet" onClick={() => setRenaming(undefined)}>Cancel</button>
              </form>
            ) : removing === item.template ? (
              <div className="template-tools"><span>Delete this template?</span>
                <button type="button" className="button" disabled={busy}
                  onClick={() => void run({ operation: 'remove', kind: item.kind, template: item.template }, () => 'Deleted.')}>Delete</button>
                <button type="button" className="button-quiet" onClick={() => setRemoving('')}>Keep</button></div>
            ) : (
              <div className="template-tools">
                <button type="button" aria-label={`Rename ${item.name}`}
                  onClick={() => setRenaming({ template: item.template, name: item.name })}>Rename</button>
                <button type="button" aria-label={`Export ${item.name}`} disabled={busy} onClick={() =>
                  void run({ operation: 'export', kind: item.kind, template: item.template }, (reply) => `Saved ${reply.name}.`)}>Export</button>
                <button type="button" aria-label={`Delete ${item.name}`} onClick={() => setRemoving(item.template)}>Delete</button>
              </div>
            )}
          </TemplateCard>
        ))}
      </ul>
    </Section>
  );
}

export function TemplateGallery() {
  const start = useStartTemplate();
  const preferences = usePreferences();
  const [query, setQuery] = useState('');
  const [kind, setKind] = useState('');
  const [category, setCategory] = useState('');
  const [problem, setProblem] = useState('');
  const favorites = preferences?.favorite_templates ?? [];
  const words = query.trim().toLocaleLowerCase();
  const shown = OFFICE_TEMPLATES.filter((item) => (!kind || item.kind === kind)
    && (!category || (category === 'favorites' ? favorites.includes(item.id) : item.category === category))
    && `${item.name} ${item.category}`.toLocaleLowerCase().includes(words));
  const begin = (...choice: Parameters<typeof start>) => {
    const refused = start(...choice);
    setProblem(refused);
    if (refused) document.getElementById('content')?.scrollTo?.({ top: 0 });
  };
  const favorite = async (id: string) => {
    const next = favorites.includes(id) ? favorites.filter((item) => item !== id) : [...favorites, id];
    if (!await savePreferences({ favorite_templates: next })) setProblem('The favourite could not be saved.');
  };
  return <>
    {problem && <p role="alert">{problem}</p>}
    <Section title="Ready-made templates">
      <div className="flex flex-wrap items-center gap-3">
        <input type="search" className="field max-w-sm" aria-label="Search templates" placeholder="Search templates" value={query}
          onChange={(event) => setQuery(event.target.value)} />
        <select className="field max-w-40" aria-label="Template type" value={kind} onChange={(event) => setKind(event.target.value)}>
          <option value="">All types</option>
          {DOCUMENT_TYPES.map((type) => <option key={type.id} value={type.id}>{type.name}</option>)}
        </select>
      </div>
      <div className="template-tabs" role="group" aria-label="Categories">
        {[['', 'All'], ['favorites', 'Favourites'], ...CATEGORIES.map((name) => [name, name])].map(([value = '', label]) => (
          <button type="button" key={value} aria-pressed={category === value} onClick={() => setCategory(value)}>{label}</button>
        ))}
      </div>
      {!shown.length && <p className="text-muted">{category === 'favorites' && !favorites.length
        ? 'Choose the star on a template to keep it here.' : 'No template matches.'}</p>}
      <ul className="template-grid">
        {shown.map((item) => {
          const chosen = favorites.includes(item.id);
          return (
            <TemplateCard key={item.id} name={item.name} kind={item.kind} picture={templatePicture(item.id)}
              use={() => begin(item.kind, item.id, item.name)}>
              <button type="button" className="template-star" aria-pressed={chosen} disabled={!preferences}
                aria-label={`${chosen ? 'Remove' : 'Add'} ${item.name} ${chosen ? 'from' : 'to'} favourites`}
                onClick={() => void favorite(item.id)}>{chosen ? '★' : '☆'}</button>
            </TemplateCard>
          );
        })}
      </ul>
      <p className="status-note mt-3 max-w-prose">Replace the words in square brackets. Tax and loan sheets state their assumptions; check the current rates before you rely on a figure.</p>
    </Section>
    <OwnTemplates start={begin} />
  </>;
}
