import { EmptyState, Page } from '../components/ui';

export default function Recent() {
  return (
    <Page title="Recent">
      <EmptyState title="Recent files are not available in this build">
        Nothing is being recorded. When this feature is added, files you open here will be listed on this computer only.
      </EmptyState>
    </Page>
  );
}
