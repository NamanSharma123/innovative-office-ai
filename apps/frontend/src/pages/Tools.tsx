import { Page, ToolGrid } from '../components/ui';
import { DOCUMENT_TOOLS } from '../lib/catalog';

export default function Tools() {
  return (
    <Page title="Tools" intro="Document tools that will work on this computer.">
      <ToolGrid tools={DOCUMENT_TOOLS} />
    </Page>
  );
}
