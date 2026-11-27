import { PageArt } from '../components/icons';
import { EmptyState, NOT_AVAILABLE, Page, Section, ToolGrid } from '../components/ui';
import { AI_TOOLS, DOCUMENT_TOOLS, DOCUMENT_TYPES } from '../lib/catalog';

export default function Home() {
  return (
    <Page title="Home" intro="Your documents stay on this computer. No cloud service is used.">
      <Section title="Documents">
        <p className="status-note mb-3">
          The office editor is not connected yet, so documents cannot be created or opened from here.
        </p>
        <ul className="grid gap-4 sm:grid-cols-3">
          {DOCUMENT_TYPES.map((type) => (
            <li key={type.id} className="document-tile" data-type={type.id}>
              <PageArt type={type.id} />
              <div>
                <h3 className="text-lg font-semibold">{type.name}</h3>
                <p className="text-sm text-muted">{type.summary} ({type.formats})</p>
                <p className="status-note mt-2">{NOT_AVAILABLE}</p>
              </div>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Recent files">
        <EmptyState title="No recent files to show">This build does not record recent files yet.</EmptyState>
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
