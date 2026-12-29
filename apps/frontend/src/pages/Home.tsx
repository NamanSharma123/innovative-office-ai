import { mac } from '../lib/macDrafts';
import {
  DocumentTiles, FeedbackMessage, OPENING_OFF, RecentList, engineDescription, useDocumentActions, useEditorReady,
  useEngine, useOpeningEnabled, useRecentDocuments,
} from '../components/documents';
import { AuroraArcs, Icon, type IconName } from '../components/icons';
import { useOpenPalette } from '../components/palette';
import { AutosaveNotice } from '../components/recovery';
import { RecoveryNotice } from '../components/sessions';
import { Section, ToolGrid, useHeading } from '../components/ui';
import { requestTask, type TaskId } from '../lib/assistantTasks';
import { requestNew } from '../lib/pendingOpen';
import { AI_TOOLS, DOCUMENT_TOOLS, DOCUMENT_TYPES } from '../lib/catalog';
import { TEMPLATES, pickTemplate } from '../lib/templates';

const QUICK: readonly { href: string; icon: IconName; name: string; summary: string; task?: TaskId }[] = [
  { href: '#/ai', task: 'write', icon: 'spark', name: 'Draft a letter or notice', summary: 'The assistant writes a draft for you to check' },
  { href: '#/ai', task: 'ask', icon: 'chat', name: 'Ask about a document', summary: 'Answers come from the file you attach; check them' },
  { href: '#/pdf', icon: 'pdf', name: 'Work with PDF files', summary: 'Merge, split, rotate, extract and compress' },
  { href: '#/ocr', icon: 'scan', name: 'Read text from a picture or scan', summary: 'English and Hindi, saved to Word or Excel' },
  { href: '#/translator', icon: 'translate', name: 'Translate English and Hindi', summary: 'On this computer; check the result' },
  { href: '#/locker', icon: 'lock', name: 'Lock a file with a password', summary: 'An encrypted copy that others cannot read' },
];

export default function Home({ connected }: { connected: boolean }) {
  const heading = useHeading('Home');
  const openPalette = useOpenPalette();
  const engine = useEngine();
  const canOpen = useOpeningEnabled();
  const protectedEditor = engine.state === 'available' && engine.network_protection === 'protected';
  const recent = useRecentDocuments(connected);
  const actions = useDocumentActions(recent.refresh);
  const editorAvailable = useEditorReady();
  const startNew = (kind: 'writer' | 'sheets' | 'slides') => { requestNew(kind); window.location.hash = `#/${kind}`; };
  return (
    <div className="page space-y-6">
      <div className="hero">
        <AuroraArcs />
        <h1 ref={heading} tabIndex={-1} className="sr-only">Home</h1>
        <p className="hero-line">Create something great.</p>
        <p className="hero-sub">Your private workspace. Everything you need to do your best work.</p>
        <div className="hero-actions">
          {editorAvailable && (
            <button type="button" className="hero-button" disabled={actions.busy} onClick={() => startNew('writer')}>
              <Icon name="plus" className="size-4" />
              New document
            </button>
          )}
          {canOpen && (
            <button type="button" className="hero-button hero-button-quiet" disabled={actions.busy} onClick={() => void actions.open()}>
              <Icon name="open" className="size-4" />
              Open file
            </button>
          )}
          <button type="button" className="command-open" onClick={openPalette}>
            <Icon name="search" className="size-5" />
            <span>What do you want to do?</span>
            <kbd>{mac ? '⌘ K' : 'Ctrl K'}</kbd>
          </button>
        </div>
      </div>

      <AutosaveNotice connected={connected} />
      <RecoveryNotice connected={connected} />
      <Section title="Create">
        {!(engine.state === 'available' && !protectedEditor) && <p className="status-note mb-3">{mac ? 'Create local drafts. Opening external Office files is restricted.' : engineDescription(engine)}</p>}
        <FeedbackMessage feedback={actions.feedback} />
        {canOpen && (
          <button type="button" className="button mb-3" disabled={actions.busy} onClick={() => void actions.open()}>
            <Icon name="open" className="size-4" />
            Open a file
          </button>
        )}
        {protectedEditor && !canOpen && <p className="status-note mb-3">{OPENING_OFF}</p>}
        <DocumentTiles types={DOCUMENT_TYPES} actions={actions}
          onNew={(type) => startNew(type.id)} />
      </Section>

      <div className="grid items-start gap-6 xl:grid-cols-2">
        <Section title="Quick actions">
          <div className="panel overflow-hidden">
            {QUICK.filter(item => !mac || !item.task).map((item) => (
              <a key={item.name} href={item.href} className="action-row"
                onClick={() => { if (item.task) requestTask(item.task); }}>
                <span className="page-mark"><Icon name={item.icon} className="size-5" /></span>
                <span>
                  <span className="block font-semibold">{item.name}</span>
                  <span className="status-note">{item.summary}</span>
                </span>
              </a>
            ))}
          </div>
        </Section>
        <Section title="Recent files">
          <RecentList documents={recent.documents} failed={recent.failed} actions={actions} limit={4} />
        </Section>
      </div>

      <Section title="Start from a template">
        <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {TEMPLATES.map((template) => (
            <li key={template.id}>
              <a href="#/templates" className="sheet-preview" onClick={() => pickTemplate(template.id)}>
                {/* The fields the template asks for, drawn as the page it makes. No made-up content. */}
                <span className="sheet-paper block" aria-hidden="true">
                  {template.fields.map((field) => field.label).join('\n')}
                </span>
                <span className="block py-2 font-semibold">{template.name}</span>
              </a>
            </li>
          ))}
        </ul>
      </Section>

      <div className="grid items-start gap-6 xl:grid-cols-2">
        <Section title="Planned document tools">
          <ToolGrid tools={DOCUMENT_TOOLS} />
        </Section>
        <Section title="Planned AI tools">
          <ToolGrid tools={AI_TOOLS} />
        </Section>
      </div>
    </div>
  );
}
