import { useState } from 'react';

import {
  FeedbackMessage, OPENING_OFF, PROTECTION_NEEDED, RecentList, useDocumentActions, useEngine, useOpeningEnabled,
  useRecentDocuments,
} from '../components/documents';
import { RecoveryPanel } from '../components/recovery';
import { SessionsPanel } from '../components/sessions';
import { ApiError, apiPost, isForgotten } from '../lib/api';
import { Page, Section } from '../components/ui';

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
  const forget = async (choice: { recent_id: number } | { confirm: true }) => {
    setProblem('');
    try {
      await apiPost('/api/v1/documents/recent/forget/', isForgotten, { body: choice });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : 'The request failed.');
    }
    recent.refresh();
  };
  return (
    <Page title="Recent" intro="Documents you created or opened here.">
      {engine.state === 'available' && !protectedEditor && <p role="status" className="status-note">{PROTECTION_NEEDED}</p>}
      {engine.state === 'available' && protectedEditor && !canOpen && <p className="status-note">{OPENING_OFF}</p>}
      <FeedbackMessage feedback={actions.feedback} />
      <Section title="Documents in progress">
        <SessionsPanel connected={connected} onChanged={recent.refresh} />
      </Section>
      <Section title="Recovered work">
        <RecoveryPanel connected={connected} />
      </Section>
      <Section title="Recent files">
        {problem && <p role="alert">The list was not changed. {problem}</p>}
        <RecentList documents={recent.documents} failed={recent.failed} actions={actions}
          onForget={(id) => void forget({ recent_id: id })} />
        {recent.documents && recent.documents.length > 0 && <ClearList onClear={() => void forget({ confirm: true })} />}
      </Section>
    </Page>
  );
}
