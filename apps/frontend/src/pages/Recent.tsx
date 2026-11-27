import { FeedbackMessage, RecentList, useDocumentActions, useRecentDocuments } from '../components/documents';
import { Page } from '../components/ui';

export default function Recent({ connected }: { connected: boolean }) {
  const recent = useRecentDocuments(connected);
  const actions = useDocumentActions(recent.refresh);
  return (
    <Page title="Recent" intro="Documents you created or opened here.">
      <FeedbackMessage feedback={actions.feedback} />
      <RecentList documents={recent.documents} failed={recent.failed} actions={actions} />
    </Page>
  );
}
