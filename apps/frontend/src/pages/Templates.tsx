import { useState } from 'react';

import {
  FeedbackMessage, PROTECTION_NEEDED, engineDescription, useDocumentActions, useEditorReady, useEngine,
} from '../components/documents';
import { EmptyState, Page, Section } from '../components/ui';

// The service enforces the same limits.
export const MAX_TITLE = 200;
export const MAX_BODY = 20_000;

const nothingToRefresh = () => {};

function NewFromText() {
  const actions = useDocumentActions(nothingToRefresh);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  return (
    <form className="panel max-w-2xl space-y-3 p-4" onSubmit={(event) => {
      event.preventDefault();
      void actions.generate(title, body);
    }}>
      <label className="block">
        <span className="font-semibold">Title</span>
        <input className="field mt-1" value={title} maxLength={MAX_TITLE} required
          onChange={(event) => setTitle(event.target.value)} />
      </label>
      <label className="block">
        <span className="font-semibold">Text</span>
        <textarea className="field mt-1" rows={10} value={body} maxLength={MAX_BODY}
          onChange={(event) => setBody(event.target.value)} />
        <span className="status-note">Each line becomes a paragraph. {body.length} of {MAX_BODY} characters.</span>
      </label>
      <FeedbackMessage feedback={actions.feedback} />
      <button type="submit" className="button" disabled={actions.busy || title.trim() === ''}>
        Save as Word document
      </button>
    </form>
  );
}

export default function Templates() {
  const engine = useEngine();
  const ready = useEditorReady();
  return (
    <Page title="Templates">
      <Section title="New document from text">
        {ready ? (
          <NewFromText />
        ) : (
          <p role="status" className="status-note max-w-prose">
            {engine.state === 'available' ? PROTECTION_NEEDED : engineDescription(engine)}
          </p>
        )}
      </Section>
      <Section title="Ready-made templates">
        <EmptyState title="Templates are not available in this build">
          No templates are installed. Letter, report, invoice and quotation templates are planned.
        </EmptyState>
      </Section>
    </Page>
  );
}
