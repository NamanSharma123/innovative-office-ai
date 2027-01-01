import { AssistantTool } from '../components/assistant';
import { Icon } from '../components/icons';
import { ModelPanel } from '../components/offline';
import { useHeading } from '../components/ui';

export default function Ai({ connected }: { connected: boolean }) {
  const heading = useHeading('AI Assistant');
  return (
    <div className="ai-page">
      <header className="page-band">
        <div className="page-head">
          <span className="page-mark"><Icon name="ai" className="size-6" /></span>
          <h1 ref={heading} tabIndex={-1} className="page-title">AI Assistant</h1>
        </div>
      </header>
      <AssistantTool connected={connected} />
      <details className="ai-packs">
        <summary>Signed model packs</summary>
        <ModelPanel connected={connected} />
      </details>
    </div>
  );
}
