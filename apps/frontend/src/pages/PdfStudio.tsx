import { PdfTools } from '../components/pdf';
import { Page } from '../components/ui';

export default function PdfStudio() {
  return (
    <Page title="PDF Studio" icon="pdf" intro="Results are saved as new files. Your own files are never changed.">
      <PdfTools />
    </Page>
  );
}
