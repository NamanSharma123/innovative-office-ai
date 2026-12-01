import {
  FeedbackMessage, OPENING_OFF, RecentList, useDocumentActions, useEngine, useOpeningEnabled, useRecentDocuments,
} from '../components/documents';
import { Page } from '../components/ui';

export default function Recent({ connected }: { connected: boolean }) {
  const recent = useRecentDocuments(connected);
  const actions = useDocumentActions(recent.refresh);
  const engine = useEngine();
  const canOpen = useOpeningEnabled();
  return (
    <Page title="Recent" intro="Documents you created or opened here.">
      {engine.state === 'available' && !canOpen && <p className="status-note">{OPENING_OFF}</p>}
      <FeedbackMessage feedback={actions.feedback} />
      <RecentList documents={recent.documents} failed={recent.failed} actions={actions} />
    </Page>
  );
}
