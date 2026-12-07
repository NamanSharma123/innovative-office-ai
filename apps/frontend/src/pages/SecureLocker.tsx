import { Locker } from '../components/locker';
import { Page } from '../components/ui';

export default function SecureLocker() {
  return (
    <Page title="Secure Locker" icon="lock" intro="Protect a file with a password before you share or store it.">
      <Locker />
    </Page>
  );
}
