import {
  DocumentTiles, FeedbackMessage, OPENING_OFF, RecentList, engineDescription, useDocumentActions, useEngine,
  useOpeningEnabled, useRecentDocuments,
} from '../components/documents';
import { RecoveryNotice } from '../components/sessions';
import { Page, Section, ToolGrid } from '../components/ui';
import { AI_TOOLS, DOCUMENT_TOOLS, DOCUMENT_TYPES } from '../lib/catalog';

export default function Home({ connected }: { connected: boolean }) {
  const engine = useEngine();
  const canOpen = useOpeningEnabled();
  const protectedEditor = engine.state === 'available' && engine.network_protection === 'protected';
  const recent = useRecentDocuments(connected);
  const actions = useDocumentActions(recent.refresh);
  return (
    <Page title="Home" intro="Your documents stay on this computer. No cloud service is used.">
      <Section title="Documents">
        <p className="status-note mb-3">{engineDescription(engine)}</p>
        <RecoveryNotice connected={connected} />
        <FeedbackMessage feedback={actions.feedback} />
        {canOpen && (
          <button type="button" className="button mb-4" disabled={actions.busy} onClick={() => void actions.open()}>
            Open a file
          </button>
        )}
        {protectedEditor && !canOpen && <p className="status-note mb-3">{OPENING_OFF}</p>}
        <DocumentTiles types={DOCUMENT_TYPES} actions={actions} />
      </Section>
      <Section title="Recent files">
        <RecentList documents={recent.documents} failed={recent.failed} actions={actions} limit={5} />
      </Section>
      <Section title="PDF">
        <p className="status-note">
          <a className="underline" href="#/tools">PDF tools</a>: merge, split, pages, pictures, text and
          compression. The Tools screen says whether they can take your files.
        </p>
      </Section>
      <Section title="Photo to Word or Excel">
        <p className="status-note">
          <a className="underline" href="#/tools">Read text from a picture or scan</a> in English or Hindi. The Tools
          screen says whether it can take your files.
        </p>
      </Section>
      <Section title="Locker">
        <p className="status-note">
          <a className="underline" href="#/tools">Lock a file with a password</a> so that others cannot read the copy.
        </p>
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
