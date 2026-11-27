import { EmptyState, Page } from '../components/ui';

export default function Jobs() {
  return (
    <Page title="Jobs">
      <EmptyState title="Background jobs are not available in this build">
        No tasks are running. Progress, cancel and retry will appear here when background tasks are added.
      </EmptyState>
    </Page>
  );
}
