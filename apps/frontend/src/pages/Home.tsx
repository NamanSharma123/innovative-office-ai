import {
  DocumentTiles, FeedbackMessage, RecentList, engineDescription, useDocumentActions, useEngine, useRecentDocuments,
} from '../components/documents';
import { Page, Section, ToolGrid } from '../components/ui';
import { AI_TOOLS, DOCUMENT_TOOLS, DOCUMENT_TYPES } from '../lib/catalog';

export default function Home({ connected }: { connected: boolean }) {
  const engine = useEngine();
  const recent = useRecentDocuments(connected);
  const actions = useDocumentActions(recent.refresh);
  return (
    <Page title="Home" intro="Your documents stay on this computer. No cloud service is used.">
      <Section title="Documents">
        <p className="status-note mb-3">{engineDescription(engine)}</p>
        <FeedbackMessage feedback={actions.feedback} />
        {engine.state === 'available' && (
          <button type="button" className="button mb-4" disabled={actions.busy} onClick={() => void actions.open()}>
            Open a file
          </button>
        )}
        <DocumentTiles types={DOCUMENT_TYPES} actions={actions} />
      </Section>
      <Section title="Recent files">
        <RecentList documents={recent.documents} failed={recent.failed} actions={actions} limit={5} />
      </Section>
      <Section title="Document tools">
        <ToolGrid tools={DOCUMENT_TOOLS} />
      </Section>
      <Section title="AI tools">
        <ToolGrid tools={AI_TOOLS} />
      </Section>
    </Page>
  );
}
