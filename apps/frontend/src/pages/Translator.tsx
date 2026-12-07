import { TranslatorTool } from '../components/translate';
import { Page } from '../components/ui';

export default function Translator() {
  return (
    <Page title="Translator" icon="translate" intro="Between English and Hindi, on this computer. Your text is not stored or sent anywhere.">
      <TranslatorTool />
    </Page>
  );
}
