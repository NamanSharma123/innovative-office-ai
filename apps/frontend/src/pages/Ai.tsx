import { AssistantTool } from '../components/assistant';
import { ModelPanel } from '../components/offline';
import { useHeading } from '../components/ui';

export default function Ai({ connected }: { connected: boolean }) {
  const heading = useHeading('AI Assistant');
  return (
    <div className="ai-page">
      <h1 ref={heading} tabIndex={-1} className="sr-only">AI Assistant</h1>
      <AssistantTool connected={connected} />
      <details className="ai-packs">
        <summary>Signed model packs</summary>
        <ModelPanel connected={connected} />
      </details>
    </div>
  );
}
