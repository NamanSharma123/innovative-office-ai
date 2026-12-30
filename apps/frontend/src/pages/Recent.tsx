import { useState } from 'react';

import {
  FeedbackMessage, OPENING_OFF, PROTECTION_NEEDED, RecentList, useDocumentActions, useEngine, useOpeningEnabled,
  useRecentDocuments,
} from '../components/documents';
import { Notice, Page, Section } from '../components/ui';
import { MacRecent } from '../components/MacOffice';
import { mac } from '../lib/macDrafts';
import { ApiError, apiPost, isForgotten, isPinned } from '../lib/api';

function ClearList({ onClear }: { onClear: () => void }) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return <button type="button" className="button-quiet mt-3" onClick={() => setAsking(true)}>Clear the list</button>;
  }
  return (
    <div className="mt-3 flex flex-wrap items-center gap-3">
      <span>Clear every entry? Your files stay where they are.</span>
      <button type="button" className="button" onClick={() => { setAsking(false); onClear(); }}>Clear now</button>
      <button type="button" className="button-quiet" onClick={() => setAsking(false)}>Keep the list</button>
    </div>
  );
}

export default function Recent({ connected }: { connected: boolean }) {
  const recent = useRecentDocuments(connected);
  const actions = useDocumentActions(recent.refresh);
  const engine = useEngine();
  const canOpen = useOpeningEnabled();
  const protectedEditor = engine.state === 'available' && engine.network_protection === 'protected';
  const [problem, setProblem] = useState('');
  const [extension, setExtension] = useState('');
  const [sort, setSort] = useState('new');
  const [query, setQuery] = useState('');
  const pin = async (id:number, pinned:boolean) => {
    setProblem('');
    try {
      await apiPost('/api/v1/documents/recent/pin/', isPinned, {body:{recent_id:id,pinned}});
    } catch {
      setProblem('Check that the entry still exists and that you have at most ten pins.');
    }
    recent.refresh();
  };
  const forget = async (choice: { recent_id: number } | { confirm: true }) => {
    setProblem('');
    try {
      await apiPost('/api/v1/documents/recent/forget/', isForgotten, { body: choice });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : 'The request failed.');
    }
    recent.refresh();
  };
  const wanted = query.trim().toLocaleLowerCase();
  const suffix = (name: string) => name.match(/\.([a-z0-9]{1,10})$/i)?.[1]?.toUpperCase() ?? 'Other';
  const formats = [...new Set(recent.documents?.map(item => suffix(item.name)))].sort();
  const shown = recent.documents?.filter(item => (!extension || suffix(item.name) === extension)
    && item.name.toLocaleLowerCase().includes(wanted)).sort((a,b) => Number(!!b.pinned)-Number(!!a.pinned) || (sort === 'name'
      ? a.name.localeCompare(b.name, undefined, { numeric: true })
      : (Date.parse(a.opened_at) - Date.parse(b.opened_at)) * (sort === 'old' ? 1 : -1))) ?? null;
  const any = recent.documents !== null && recent.documents.length > 0;
  return (
    <Page title="Recent" intro="Documents you created or opened here." icon="recent">
      {engine.state === 'available' && !protectedEditor && <div role="status"><Notice>{PROTECTION_NEEDED}</Notice></div>}
      {engine.state === 'available' && protectedEditor && !canOpen && <Notice>{OPENING_OFF}</Notice>}
      <FeedbackMessage feedback={actions.feedback} />
      <Section title="Recent files">
        {any && (
          <div className="flex flex-wrap items-start gap-3">
          <select className="field max-w-40" aria-label="File type" value={extension} onChange={e=>setExtension(e.target.value)}>
            <option value="">All file types</option>
            {formats.map(ext => <option key={ext}>{ext}</option>)}
          </select>
          <select className="field max-w-40" aria-label="Sort recent files" value={sort} onChange={e=>setSort(e.target.value)}>
            <option value="new">Newest first</option><option value="old">Oldest first</option><option value="name">Name A–Z</option>
          </select>
          <input type="search" className="field mb-3 max-w-sm" value={query} placeholder="Search by file name"
            aria-label="Search recent files" onChange={(event) => setQuery(event.target.value)} />
          </div>
        )}
        {problem && <p role="alert">The list was not changed. {problem}</p>}
        {any && shown?.length === 0 ? <p className="text-muted">No recent file has that name.</p> : (
          <RecentList documents={shown} failed={recent.failed} actions={actions}
            onPin={(id, pinned) => void pin(id,pinned)} onForget={(id) => void forget({ recent_id: id })} />
        )}
        {any && <ClearList onClear={() => void forget({ confirm: true })} />}
      </Section>
      {mac && <Section title="Draft copies from this session"><MacRecent /></Section>}
      <p className="status-note">
        Unsaved work and documents still open in the editor are on the <a className="underline" href="#/recovery">Recovery</a> screen.
      </p>
    </Page>
  );
}
