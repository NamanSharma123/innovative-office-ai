import type { Connection } from '../lib/useConnection';

const LABELS: Record<Connection['state'], string> = {
  connecting: 'Connecting to the local service',
  connected: 'Local service ready',
  no_session: 'Not connected',
  refused: 'Connection refused',
  unreachable: 'Local service not responding',
};

export function StatusBadge({ connection }: { connection: Connection }) {
  return (
    <p role="status" className="status-badge" data-state={connection.state}>
      <span className="status-dot" aria-hidden="true" />
      {LABELS[connection.state]}
    </p>
  );
}

function explain(connection: Connection): string | null {
  switch (connection.state) {
    case 'no_session':
      return 'This screen has no secure session. Open Innovative Office AI from its desktop application.';
    case 'refused':
      return `The local service did not accept this session. Close Innovative Office AI and open it again.${
        connection.requestId ? ` Reference: ${connection.requestId}` : ''
      }`;
    case 'unreachable':
      return `The local service on this computer is not responding (${connection.code}). It is checked again automatically. If this continues, close the application and open it again.`;
    default:
      return null;
  }
}

export function ConnectionAlert({ connection, retry }: { connection: Connection; retry: () => void }) {
  const message = explain(connection);
  if (!message) return null;
  return (
    <div role="alert" className="alert">
      <p>{message}</p>
      <button type="button" className="button" onClick={retry}>Try again</button>
    </div>
  );
}
