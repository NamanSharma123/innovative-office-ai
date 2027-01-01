import { useState } from 'react';

import { apiPost, isPinned } from '../lib/api';
import { computer } from '../lib/device';
import { mac } from '../lib/macDrafts';
import { OFFICE_TEMPLATES, templatePicture } from '../lib/officeTemplates';
import { savePreferences, usePreferences } from '../lib/preferences';
import { TemplateCard, useStartTemplate } from '../components/templateGallery';
import {
  DocumentTiles, FeedbackMessage, OPENING_OFF, RecentList, engineDescription, useDocumentActions, useEditorReady,
  useEngine, useOpenSaved, useOpeningEnabled, useRecentDocuments, useReopen,
} from '../components/documents';
import { Icon, type IconName } from '../components/icons';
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

/** The names kept in the settings for the actions above, in the same order. */
const ACTIONS = ['draft', 'ask', 'pdf', 'ocr', 'translate', 'lock'];
const SHOWN_FIRST = ['resume', 'invoice', 'application', 'monthly-budget', 'attendance-register', 'business-presentation', 'meeting-minutes', 'notice-hindi'];

function MacTemplates({ report }: { report: (problem: string) => void }) {
  const start = useStartTemplate();
  const favorites = usePreferences()?.favorite_templates ?? [];
  const ids = [...new Set([...favorites, ...SHOWN_FIRST])].slice(0, 8);
  const items = ids.flatMap((id) => OFFICE_TEMPLATES.filter((item) => item.id === id));
  return (
    <Section title="Start from a template">
      <ul className="template-row">
        {items.map((item) => <TemplateCard key={item.id} name={item.name} kind={item.kind} picture={templatePicture(item.id)}
          use={() => report(start(item.kind, item.id, item.name))} />)}
      </ul>
      <a className="link" href="#/templates">All {OFFICE_TEMPLATES.length} templates</a>
    </Section>
  );
}

export default function Home({ connected }: { connected: boolean }) {
  const heading = useHeading('Home');
  const engine = useEngine();
  const canOpen = useOpeningEnabled();
  const protectedEditor = engine.state === 'available' && engine.network_protection === 'protected';
  const recent = useRecentDocuments(connected);
  const actions = useDocumentActions(recent.refresh);
  const editorAvailable = useEditorReady();
  const startNew = (kind: 'writer' | 'sheets' | 'slides') => { requestNew(kind); window.location.hash = `#/${kind}`; };
  const preferences = usePreferences();
  const favorites = preferences?.favorite_actions ?? [];
  const [problem, setProblem] = useState('');
  const reopen = useReopen();
  const openSaved = useOpenSaved();
  const pinned = recent.documents?.filter((item) => item.pinned) ?? [];
  const pin = async (id: number, value: boolean) => {
    setProblem('');
    try { await apiPost('/api/v1/documents/recent/pin/', isPinned, { body: { recent_id: id, pinned: value } }); }
    catch { setProblem('Check that the entry still exists and that you have at most ten pins.'); }
    recent.refresh();
  };
  const favorite = async (name: string) => {
    const next = favorites.includes(name) ? favorites.filter((item) => item !== name) : [...favorites, name];
    if (!await savePreferences({ favorite_actions: next })) setProblem('The favourite could not be saved.');
  };
  const quick = QUICK.map((item, index) => ({ ...item, key: ACTIONS[index] ?? '' }))
    .sort((a, b) => Number(favorites.includes(b.key)) - Number(favorites.includes(a.key)));
  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
  return (
    <div className="page space-y-7">
      <div className="start-head">
        <h1 ref={heading} tabIndex={-1} className="sr-only">Home</h1>
        <p className="start-greeting">{greeting}</p>
        <div className="start-actions">
          {canOpen && (
            <button type="button" className="button-quiet" disabled={actions.busy} onClick={() => void actions.open()}>
              <Icon name="open" className="size-4" />
              Open file
            </button>
          )}
          {editorAvailable && (
            <button type="button" className="button" disabled={actions.busy} onClick={() => startNew('writer')}>
              <Icon name="plus" className="size-4" />
              New document
            </button>
          )}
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
        {mac && <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="status-note">Open a file you saved with this {computer}'s editor:</span>
          {DOCUMENT_TYPES.map((type) => <button type="button" key={type.id} className="button-quiet"
            onClick={() => setProblem(openSaved(type.id))}>{type.name} file…</button>)}
        </div>}
        {problem && <p role="alert" className="mt-3">{problem}</p>}
      </Section>

      {mac && pinned.length > 0 && <Section title="Pinned documents">
        <RecentList documents={pinned} failed={false} actions={actions} onPin={(id, value) => void pin(id, value)}
          onOpen={(item) => setProblem(reopen(item))} />
      </Section>}
      {mac ? <MacTemplates report={setProblem} /> : <Section title="Start from a template">
        <ul className="template-row">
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
      </Section>}

      <div className="grid items-start gap-6 xl:grid-cols-2">
        <Section title="Quick actions">
          <div className="panel overflow-hidden">
            {quick.map((item) => (
              <div className="action-line" key={item.name}>
              <a href={item.href} className="action-row"
                onClick={() => { if (item.task) requestTask(item.task); }}>
                <span className="page-mark"><Icon name={item.icon} className="size-5" /></span>
                <span>
                  <span className="block font-semibold">{item.name}</span>
                  <span className="status-note">{item.summary}</span>
                </span>
              </a>
              {mac && <button type="button" className="action-star" disabled={!preferences} aria-pressed={favorites.includes(item.key)}
                aria-label={`${favorites.includes(item.key) ? 'Remove' : 'Add'} ${item.name} ${favorites.includes(item.key) ? 'from' : 'to'} favourites`}
                onClick={() => void favorite(item.key)}>{favorites.includes(item.key) ? '★' : '☆'}</button>}
              </div>
            ))}
          </div>
        </Section>
        <Section title="Recent files">
          <RecentList documents={recent.documents} failed={recent.failed} actions={actions} limit={4} onPin={mac ? (id, value) => void pin(id, value) : undefined}
            onOpen={mac ? (item) => setProblem(reopen(item)) : undefined} />
        </Section>
      </div>

      {!mac && <div className="grid items-start gap-6 xl:grid-cols-2">
        <Section title="Planned document tools">
          <ToolGrid tools={DOCUMENT_TOOLS} />
        </Section>
        <Section title="Planned AI tools">
          <ToolGrid tools={AI_TOOLS} />
        </Section>
      </div>}
    </div>
  );
}
