import {
  FeedbackMessage, OPENING_OFF, PROTECTION_NEEDED, RecentList, useDocumentActions, useEngine, useOpeningEnabled,
  useRecentDocuments,
} from '../components/documents';
import { SessionsPanel } from '../components/sessions';
import { Page, Section } from '../components/ui';

export default function Recent({ connected }: { connected: boolean }) {
  const recent = useRecentDocuments(connected);
  const actions = useDocumentActions(recent.refresh);
  const engine = useEngine();
  const canOpen = useOpeningEnabled();
  const protectedEditor = engine.state === 'available' && engine.network_protection === 'protected';
  return (
    <Page title="Recent" intro="Documents you created or opened here.">
      {engine.state === 'available' && !protectedEditor && <p role="status" className="status-note">{PROTECTION_NEEDED}</p>}
      {engine.state === 'available' && protectedEditor && !canOpen && <p className="status-note">{OPENING_OFF}</p>}
      <FeedbackMessage feedback={actions.feedback} />
      <Section title="Documents in progress">
        <SessionsPanel connected={connected} onChanged={recent.refresh} />
      </Section>
      <Section title="Recent files">
        <RecentList documents={recent.documents} failed={recent.failed} actions={actions} />
      </Section>
    </Page>
  );
}
