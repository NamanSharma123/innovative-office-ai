import { mac } from '../lib/macDrafts';
import { MacRecovery } from '../components/MacOffice';
import { AutosavePanel, RecoveryPanel } from '../components/recovery';
import { SessionsPanel } from '../components/sessions';
import { Page, Section } from '../components/ui';

export default function Recovery({ connected }: { connected: boolean }) {
  if (mac) return <MacRecovery />;
  return (
    <Page title="Recovery" icon="recovery" intro="Work in progress, and work that can be brought back after a crash.">
      <Section title="Unsaved work from earlier sessions">
        <AutosavePanel connected={connected} />
      </Section>
      <Section title="Documents in progress">
        <SessionsPanel connected={connected} />
      </Section>
      <Section title="Recovered work">
        <RecoveryPanel connected={connected} />
      </Section>
    </Page>
  );
}
