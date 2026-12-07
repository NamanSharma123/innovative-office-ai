import { ModelPanel } from '../components/offline';
import { Page, Section, ToolGrid } from '../components/ui';
import { AI_TOOLS } from '../lib/catalog';

export default function Ai({ connected }: { connected: boolean }) {
  return (
    <Page title="AI Assistant" icon="ai" intro="AI features are designed to run on this computer, with results you review before using.">
      <Section title="Models and languages">
        <ModelPanel connected={connected} />
      </Section>
      <Section title="What is planned">
        <ToolGrid tools={AI_TOOLS.filter((tool) => tool.id !== 'translator')} />
      </Section>
    </Page>
  );
}
