/**
 * Writer, Sheets and Slides. A new document opens at once inside this window (ADR 0009): the editing surface is the
 * real, restricted LibreOffice window, placed below this screen's own toolbar. This screen does not pretend to be an
 * editor of its own; it creates, saves and lists documents and sends named commands.
 */
import { useEffect, useState } from 'react';

import { EditorStage } from '../components/editor';
import {
  DocumentTiles, FeedbackMessage, OPENING_OFF, RecentList, engineDescription, useDocumentActions, useEngine,
  useOpeningEnabled, useRecentDocuments,
} from '../components/documents';
import { Icon } from '../components/icons';
import { Page, Section } from '../components/ui';
import { apiGet, isEditorStatus, apiPost, isNothing } from '../lib/api';
import { requestTask, type TaskId } from '../lib/assistantTasks';
import { DOCUMENT_TYPES, type DocumentType } from '../lib/catalog';

export const EXTENSIONS: Record<DocumentType['id'], readonly string[]> = {
  writer: ['.docx', '.docm', '.doc', '.odt', '.rtf', '.txt'],
  sheets: ['.xlsx', '.xlsm', '.xls', '.ods', '.csv'],
  slides: ['.pptx', '.pptm', '.ppt', '.odp'],
};

const ASSIST: Record<DocumentType['id'], { task: TaskId; label: string }> = {
  writer: { task: 'write', label: 'Draft with the assistant' },
  sheets: { task: 'formula', label: 'Get a formula from the assistant' },
  slides: { task: 'outline', label: 'Outline slides with the assistant' },
};

export const isKind = (type: DocumentType['id'], name: string) =>
  EXTENSIONS[type].some((extension) => name.toLowerCase().endsWith(extension));

export default function Office({ type, connected }: { type: DocumentType['id']; connected: boolean }) {
  const document = DOCUMENT_TYPES.find((item) => item.id === type) as DocumentType;
  const engine = useEngine();
  const canOpen = useOpeningEnabled();
  const protectedEditor = engine.state === 'available' && engine.network_protection === 'protected';
  const recent = useRecentDocuments(connected);
  const actions = useDocumentActions(recent.refresh);
  const own = recent.documents?.filter((item) => isKind(type, item.name)) ?? null;
  const [editing, setEditing] = useState(false);
  const [elsewhere, setElsewhere] = useState('');
  // A document that is already open (the person went to another screen and came back) is picked up again.
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    apiGet('/api/v1/editor/status/', isEditorStatus, { signal: controller.signal }).then(
      ({ data }) => {
        if (data.state === 'none') return;
        if (data.kind === type) setEditing(true);
        else setElsewhere(data.kind);
      },
      () => undefined,
    );
    return () => controller.abort();
  }, [connected, type]);
  // While a new document can be started here, the application may get an editor ready ahead of the click. It decides
  // by itself whether this computer has the memory for that.
  useEffect(() => {
    if (!connected || editing || elsewhere || !protectedEditor) return;
    void apiPost('/api/v1/editor/warm/', isNothing, { timeoutMs: 60_000 }).catch(() => undefined);
  }, [connected, editing, elsewhere, protectedEditor]);
  if (editing) {
    return (
      <div className="editor-page">
        {/* The document is the page: the heading stays for screen readers and gives its space to the editor. */}
        <h1 className="sr-only">{document.name}</h1>
        <EditorStage type={document} onClosed={() => setEditing(false)} />
      </div>
    );
  }
  return (
    <Page title={document.name} intro={document.summary} icon={type} tone={`var(--${type})`}>
      <Section title="New">
        {!(engine.state === 'available' && !protectedEditor) && <p className="status-note mb-3">{engineDescription(engine)}</p>}
        <FeedbackMessage feedback={actions.feedback} />
        {elsewhere && (
          <p role="status" className="status-note mb-3">
            A {elsewhere} document is open. Go back to it and close it before starting another.
          </p>
        )}
        <DocumentTiles types={[document]} actions={actions} onNew={elsewhere ? undefined : () => setEditing(true)} />
        <div className="mt-3 flex flex-wrap gap-2">
          {canOpen && (
            <button type="button" className="button-quiet" disabled={actions.busy} onClick={() => void actions.open()}>
              <Icon name="open" className="size-4" />
              Open a file
            </button>
          )}
          {type === 'writer' && <a className="button-quiet" href="#/templates">Start from a template</a>}
          <a className="button-quiet" href="#/ai" onClick={() => requestTask(ASSIST[type].task)}>
            <Icon name="ai" className="size-4" />
            {ASSIST[type].label}
          </a>
        </div>
        {protectedEditor && !canOpen && <p className="status-note mt-3">{OPENING_OFF}</p>}
      </Section>
      <Section title={`Recent ${document.name} files`}>
        <RecentList documents={own} failed={recent.failed} actions={actions} limit={10} />
      </Section>
    </Page>
  );
}
