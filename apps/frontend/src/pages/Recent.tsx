import { useState } from 'react';

import {
  FeedbackMessage, OPENING_OFF, PROTECTION_NEEDED, RecentList, useDocumentActions, useEngine, useOpeningEnabled,
  useRecentDocuments,
} from '../components/documents';
import { Notice, Page, Section } from '../components/ui';
import { ApiError, apiPost, isForgotten } from '../lib/api';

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
  const [query, setQuery] = useState('');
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
  const shown = recent.documents?.filter((item) => item.name.toLocaleLowerCase().includes(wanted)) ?? null;
  const any = recent.documents !== null && recent.documents.length > 0;
  return (
    <Page title="Recent" intro="Documents you created or opened here." icon="recent">
      {engine.state === 'available' && !protectedEditor && <div role="status"><Notice>{PROTECTION_NEEDED}</Notice></div>}
      {engine.state === 'available' && protectedEditor && !canOpen && <Notice>{OPENING_OFF}</Notice>}
      <FeedbackMessage feedback={actions.feedback} />
      <Section title="Recent files">
        {any && (
          <input type="search" className="field mb-3 max-w-sm" value={query} placeholder="Search by file name"
            aria-label="Search recent files" onChange={(event) => setQuery(event.target.value)} />
        )}
        {problem && <p role="alert">The list was not changed. {problem}</p>}
        {any && shown?.length === 0 ? <p className="text-muted">No recent file has that name.</p> : (
          <RecentList documents={shown} failed={recent.failed} actions={actions}
            onForget={(id) => void forget({ recent_id: id })} />
        )}
        {any && <ClearList onClear={() => void forget({ confirm: true })} />}
      </Section>
      <p className="status-note">
        Unsaved work and documents still open in the editor are on the <a className="underline" href="#/recovery">Recovery</a> screen.
      </p>
    </Page>
  );
}
