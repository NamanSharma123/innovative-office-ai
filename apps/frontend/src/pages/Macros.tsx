import { MacroManager, MacroSecurityCenter } from '../components/macros';
import { Page, Section } from '../components/ui';

export default function Macros({ connected }: { connected: boolean }) {
  return (
    <Page title="Macro Manager" icon="macros" intro="Macros in your documents are switched off and are never run here.">
      <Section title="Macro security">
        <MacroSecurityCenter connected={connected} />
      </Section>
      <Section title="Macro manager">
        <MacroManager connected={connected} />
      </Section>
    </Page>
  );
}
