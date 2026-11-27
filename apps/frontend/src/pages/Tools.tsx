import { Page, ToolGrid } from '../components/ui';
import { DOCUMENT_TOOLS } from '../lib/catalog';

export default function Tools() {
  return (
    <Page title="Tools" intro="Document tools that work on this computer. They are planned and cannot be used yet.">
      <ToolGrid tools={DOCUMENT_TOOLS} />
    </Page>
  );
}
