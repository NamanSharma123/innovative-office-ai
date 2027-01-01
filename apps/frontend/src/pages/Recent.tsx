import { useState } from 'react';

import {
  FeedbackMessage, OPENING_OFF, fileType as suffix, PROTECTION_NEEDED, RecentList, useDocumentActions, useEngine, useOpeningEnabled,
  useRecentDocuments, useReopen,
} from '../components/documents';
import { Notice, Page, Section } from '../components/ui';
import { MacRecent } from '../components/MacOffice';
import { mac } from '../lib/macDrafts';
import {
  ApiError, apiPost, isFavorite, isForgotten, isLocated, isOcrSave, isPinned, isRevealed, type RecentDocument,
} from '../lib/api';
import { computer } from '../lib/device';

const DIALOG_MS = 30 * 60_000;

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
  const [show, setShow] = useState('');
  const [done, setDone] = useState('');
  const open = useReopen();
  const favorite = async (id: number, value: boolean) => {
    setProblem('');
    try {
      await apiPost('/api/v1/documents/recent/favorite/', isFavorite, { body: { recent_id: id, favorite: value } });
    } catch {
      setProblem('Check that the entry still exists and that you have at most 20 favourites.');
    }
    recent.refresh();
  };
  const duplicate = async (id: number) => {
    setProblem('');
    setDone('');
    try {
      const { data } = await apiPost('/api/v1/documents/recent/duplicate/', isOcrSave, { body: { recent_id: id }, timeoutMs: DIALOG_MS });
      if (data.saved) setDone(`Saved a copy as ${data.name}.`);
    } catch (error) {
      setProblem(error instanceof ApiError && error.status === 409
        ? 'A file with that name already exists. Nothing was replaced.' : 'The copy could not be saved.');
    }
    recent.refresh();
  };
  const reopen = (item: RecentDocument) => setProblem(open(item));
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
  const locate = async (id: number) => {
    setProblem('');
    try {
      await apiPost('/api/v1/documents/recent/locate/', isLocated, { body: { recent_id: id }, timeoutMs: DIALOG_MS });
    } catch {
      setProblem('Choose a file of the same type from a folder on this computer.');
    }
    recent.refresh();
  };
  const reveal = async (id: number) => {
    setProblem('');
    try {
      await apiPost('/api/v1/documents/recent/reveal/', isRevealed, { body: { recent_id: id } });
    } catch {
      setProblem('The file could not be shown. It may have been moved.');
      recent.refresh();
    }
  };
  const wanted = query.trim().toLocaleLowerCase();
  const formats = [...new Set(recent.documents?.map(item => suffix(item.name)))].sort();
  const shown = recent.documents?.filter(item => (!extension || suffix(item.name) === extension)
    && (!show || (show === 'favorite' ? item.favorite : show === 'created' ? item.created_at : item.last_opened_at))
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
          <select className="field max-w-44" aria-label="Show" value={show} onChange={e=>setShow(e.target.value)}>
            <option value="">All recent files</option><option value="created">Created here</option>
            <option value="opened">Opened here</option><option value="favorite">Favourites</option>
          </select>
          <select className="field max-w-40" aria-label="Sort recent files" value={sort} onChange={e=>setSort(e.target.value)}>
            <option value="new">Newest first</option><option value="old">Oldest first</option><option value="name">Name A–Z</option>
          </select>
          <input type="search" className="field mb-3 max-w-sm" value={query} placeholder="Search by file name"
            aria-label="Search recent files" onChange={(event) => setQuery(event.target.value)} />
          </div>
        )}
        {problem && <p role="alert">{problem}</p>}
        {done && <p role="status" className="status-note">{done}</p>}
        {any && shown?.length === 0 ? <p className="text-muted">No recent file matches.</p> : (
          <RecentList documents={shown} failed={recent.failed} actions={actions}
            onPin={(id, pinned) => void pin(id,pinned)} onForget={(id) => void forget({ recent_id: id })}
            onLocate={(id) => void locate(id)} onReveal={mac ? (id) => void reveal(id) : undefined}
            onFavorite={(id, value) => void favorite(id, value)} onDuplicate={(id) => void duplicate(id)} onOpen={mac ? reopen : undefined} />
        )}
        {any && <ClearList onClear={() => void forget({ confirm: true })} />}
      </Section>
      {mac && any && <p className="status-note">
        Open works for files saved by the editor on this {computer} and not changed since. Other files stay closed for safety.
      </p>}
      {mac && <Section title="Draft copies from this session"><MacRecent /></Section>}
      <p className="status-note">
        Unsaved work and documents still open in the editor are on the <a className="underline" href="#/recovery">Recovery</a> screen.
      </p>
    </Page>
  );
}
