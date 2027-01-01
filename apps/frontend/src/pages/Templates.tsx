import { create, mac, useDrafts } from '../lib/macDrafts';
import { useState } from 'react';

import {
  FeedbackMessage, PROTECTION_NEEDED, engineDescription, useDocumentActions, useEditorReady, useEngine,
} from '../components/documents';
import { Page, Section } from '../components/ui';
import { TemplateGallery } from '../components/templateGallery';
import { TEMPLATES, fill, pickTemplate, pickedTemplate } from '../lib/templates';

// The service enforces the same limits.
export const MAX_TITLE = 200;
export const MAX_BODY = 20_000;

const nothingToRefresh = () => {};

function NewFromText() {
  const { full } = useDrafts();
  const actions = useDocumentActions(nothingToRefresh);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  return (
    <form className="panel max-w-2xl space-y-3 p-4" onSubmit={(event) => {
      event.preventDefault();
      if (mac) create('writer', [title, body].join('\n\n'), 0, 'heading');
      else void actions.generate(title, body);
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
      <button type="submit" className="button" disabled={(mac && full) || actions.busy || title.trim() === ''}>
        {mac ? 'Edit in Writer' : 'Save as Word document'}
      </button>
    </form>
  );
}

function FromTemplate({ ready, restriction }: { ready: boolean; restriction: string }) {
  const { full } = useDrafts();
  const actions = useDocumentActions(nothingToRefresh);
  const [id, setId] = useState(pickedTemplate);
  const [values, setValues] = useState<Record<string, string>>({});
  const template = TEMPLATES.find((item) => item.id === id) ?? TEMPLATES[0];
  const filled = fill(template, values);
  const complete = template.fields.every((field) => !field.required || (values[field.key] ?? '').trim() !== '');
  const tooLong = filled.title.length > MAX_TITLE || filled.body.length > MAX_BODY;
  return (
    <form className="grid gap-4 lg:grid-cols-2" onSubmit={(event) => {
      event.preventDefault();
      if (mac) create('writer', [filled.title, filled.body].join('\n\n'), 0, 'heading');
      else void actions.generate(filled.title, filled.body);
    }}>
      <div className="panel space-y-3 p-4">
        <label className="block">
          <span className="font-semibold">Template</span>
          <select className="field mt-1" value={id} onChange={(event) => { setId(event.target.value); pickTemplate(event.target.value); setValues({}); }}>
            {TEMPLATES.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
        {template.fields.map((field) => {
          const props = {
            className: 'field mt-1', value: values[field.key] ?? '', required: field.required,
            onChange: (event: { target: { value: string } }) => setValues({ ...values, [field.key]: event.target.value }),
          };
          return (
            <label className="block" key={`${template.id}-${field.key}`}>
              <span className="font-semibold">{field.label}</span>
              {field.multiline ? <textarea rows={3} {...props} /> : <input maxLength={MAX_TITLE - 20} {...props} />}
            </label>
          );
        })}
      </div>
      <div className="space-y-3">
        <div className="panel p-4" aria-label="Preview" role="region">
          <p className="status-note">Preview of the text. The document uses plain paragraphs, without tables.</p>
          <p className="mt-2 font-semibold break-words">{complete ? filled.title : 'Fill the first field to name the document'}</p>
          <p className="mt-2 break-words whitespace-pre-wrap">{filled.body}</p>
        </div>
        {tooLong && <p role="alert">The text is too long for one document. Shorten it.</p>}
        {!ready && <p role="status" className="status-note">{restriction}</p>}
        <FeedbackMessage feedback={actions.feedback} />
        {ready && (
          <button type="submit" className="button" disabled={(mac && full) || actions.busy || !complete || tooLong}>
            {mac ? 'Edit template in Writer' : 'Save template as Word document'}
          </button>
        )}
      </div>
    </form>
  );
}

export default function Templates() {
  const engine = useEngine();
  const ready = useEditorReady() || mac;
  const restriction = engine.state === 'available' ? PROTECTION_NEEDED : engineDescription(engine);
  return (
    <Page title="Templates" icon="templates" intro={mac ? "Open one in the editor, then replace the sample words." : "Fill in the fields and save a Word document."}>
      {mac && <TemplateGallery />}
      <Section title={mac ? 'Fill in a form' : 'Ready-made templates'}>
        <FromTemplate ready={ready} restriction={restriction} />
      </Section>
      <Section title="New document from text">
        {ready ? <NewFromText /> : <p className="status-note max-w-prose">Saving free text has the same restriction as above.</p>}
      </Section>
    </Page>
  );
}
