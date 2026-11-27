import { EmptyState, Page, Section, ToolGrid } from '../components/ui';
import { AI_TOOLS } from '../lib/catalog';

export default function Ai() {
  return (
    <Page title="AI" intro="AI features are designed to run on this computer, with results you review before using.">
      <Section title="AI tools">
        <ToolGrid tools={AI_TOOLS} />
      </Section>
      <Section title="Models and languages">
        <EmptyState title="No model or language support yet">
          This build cannot install or use AI models, voices or translation language packs.
        </EmptyState>
      </Section>
    </Page>
  );
}
