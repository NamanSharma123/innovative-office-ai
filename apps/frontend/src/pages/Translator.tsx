import { ModelPanel } from '../components/offline';
import { Notice, Page, Section } from '../components/ui';

export default function Translator({ connected }: { connected: boolean }) {
  return (
    <Page title="Translator" icon="translate" intro="Hindi and English translation on this computer.">
      <Notice>
        <p className="font-semibold">Translation is not available in this build.</p>
        <p>No translation engine or model is included yet, so no text box is offered: nothing here could translate it.</p>
      </Notice>
      <Section title="Models and languages">
        <ModelPanel connected={connected} />
      </Section>
    </Page>
  );
}
