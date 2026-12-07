import { OcrTool } from '../components/ocr';
import { Page } from '../components/ui';

export default function OcrStudio() {
  return (
    <Page title="Document OCR" icon="scan" intro="Turn a picture or scanned page into text you can correct and save.">
      <OcrTool />
    </Page>
  );
}
