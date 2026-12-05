import { Locker } from '../components/locker';
import { OcrTool } from '../components/ocr';
import { PdfTools } from '../components/pdf';
import { Page, Section, ToolGrid } from '../components/ui';
import { DOCUMENT_TOOLS } from '../lib/catalog';

export default function Tools() {
  return (
    <Page title="Tools" intro="Document tools that work on this computer.">
      <Section title="PDF">
        <PdfTools />
      </Section>
      <Section title="Photo to Word or Excel">
        <OcrTool />
      </Section>
      <Section title="Locker">
        <Locker />
      </Section>
      <Section title="Planned tools">
        <ToolGrid tools={DOCUMENT_TOOLS} />
      </Section>
    </Page>
  );
}
