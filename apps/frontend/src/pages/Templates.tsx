import { create, mac, useDrafts } from '../lib/macDrafts';
import { useState } from 'react';

import {
  FeedbackMessage, PROTECTION_NEEDED, engineDescription, useDocumentActions, useEditorReady, useEngine,
} from '../components/documents';
import { Page, Section } from '../components/ui';
import { STARTERS } from '../lib/starters';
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

function StarterGallery() {
  const {full}=useDrafts();
  const [query,setQuery]=useState('');
  const [kind,setKind]=useState('all');
  const options=STARTERS.filter(item=>(kind==='all'||kind===item.kind)&&item.name.toLowerCase().includes(query.trim().toLowerCase()));
  return <Section title="Sheets and Slides">
    <div className="flex flex-wrap gap-3 mb-3">
      <input type="search" aria-label="Find a sheet or deck" placeholder="Find a sheet or deck" className="field max-w-sm" value={query} onChange={e=>setQuery(e.target.value)}/>
      <select aria-label="Template type" className="field max-w-40" value={kind} onChange={e=>setKind(e.target.value)}>
        <option value="all">All types</option><option value="sheets">Sheets</option><option value="slides">Slides</option>
      </select>
    </div>
    {full && <p role="status">Close a draft before creating another.</p>}
    {!options.length && <p role="status">No matching templates.</p>}
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {options.map(item=><article key={item.name} className="panel p-4 flex flex-col gap-2">
        <p className="status-note">{item.kind==='sheets'?'Sheets · XLSX':'Slides · PPTX'}</p>
        <h3 className="font-semibold">{item.name}</h3>
        <p className="status-note grow">{item.kind==='sheets'?item.text.split('\n')[0]?.replaceAll('\t',' · '):item.text.split('\f').map(page=>page.split('\n')[0]).join(' · ')}</p>
        <button className="button-quiet self-start" disabled={full} aria-label={'Use '+item.name}
          onClick={()=>create(item.kind,item.text)}>Create draft</button>
      </article>)}
    </div>
    <p className="status-note mt-3">Replace the sample labels and zeros with your data. Only formula cells calculate automatically.</p>
  </Section>;
}

export default function Templates() {
  const engine = useEngine();
  const ready = useEditorReady() || mac;
  const restriction = engine.state === 'available' ? PROTECTION_NEEDED : engineDescription(engine);
  return (
    <Page title="Templates" icon="templates" intro={mac ? "Start with an editable local draft." : "Fill in the fields and save a Word document."}>
      <Section title="Ready-made templates">
        <FromTemplate ready={ready} restriction={restriction} />
      </Section>
      {mac && <StarterGallery />}
      <Section title="New document from text">
        {ready ? <NewFromText /> : <p className="status-note max-w-prose">Saving free text has the same restriction as above.</p>}
      </Section>
    </Page>
  );
}
