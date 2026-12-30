/**
 * Plain-text templates for the text-to-Word generator. They arrange the user's own words into paragraphs; there are no
 * tables or styling beyond the title, and nothing is calculated or invented for the user.
 */
export interface TemplateField {
  key: string;
  label: string;
  multiline?: boolean;
  required?: boolean;
}

export interface Template {
  id: string;
  name: string;
  fields: TemplateField[];
  build: (value: (key: string) => string) => { title: string; lines: string[] };
}

/** "Label: value", or nothing when the field is empty, so that no empty headings are written. */
const labelled = (label: string, value: string) => (value ? [`${label}: ${value}`] : []);
/** A block of lines followed by one empty line, or nothing. */
const block = (...lines: string[]) => {
  const used = lines.filter(Boolean);
  return used.length ? [...used, ''] : [];
};

function outline(id:string, name:string, title:string, sections:string[]):Template {
  return {
    id, name, fields: [{key:'title',label:title,required:true},
      ...sections.map((label,i)=>({key:'section'+i,label,multiline:true}))],
    build: v=>({title:v('title'),lines:sections.flatMap((label,i)=>block(...labelled(label,v('section'+i))))}),
  };
}

export const TEMPLATES: [Template, ...Template[]] = [
  {
    id: 'letter',
    name: 'Letter',
    fields: [
      { key: 'subject', label: 'Subject', required: true },
      { key: 'date', label: 'Date' },
      { key: 'to', label: 'Recipient name and address', multiline: true },
      { key: 'greeting', label: 'Greeting' },
      { key: 'message', label: 'Message', multiline: true },
      { key: 'from', label: 'Your name and designation', multiline: true },
    ],
    build: (v) => ({
      title: v('subject'),
      lines: [
        ...block(v('date')), ...block(v('to')), ...block(v('greeting')), ...block(v('message')),
        ...(v('from') ? ['Yours sincerely,', '', v('from')] : []),
      ],
    }),
  },
  {
    id: 'report',
    name: 'Report',
    fields: [
      { key: 'title', label: 'Report title', required: true },
      { key: 'author', label: 'Prepared by' },
      { key: 'date', label: 'Date' },
      { key: 'summary', label: 'Summary', multiline: true },
      { key: 'details', label: 'Details', multiline: true },
      { key: 'actions', label: 'Recommendations', multiline: true },
    ],
    build: (v) => ({
      title: v('title'),
      lines: [
        ...block(...labelled('Prepared by', v('author')), ...labelled('Date', v('date'))),
        ...(v('summary') ? block('Summary', v('summary')) : []),
        ...(v('details') ? block('Details', v('details')) : []),
        ...(v('actions') ? block('Recommendations', v('actions')) : []),
      ],
    }),
  },
  {
    id: 'invoice',
    name: 'Invoice',
    fields: [
      { key: 'number', label: 'Invoice number', required: true },
      { key: 'date', label: 'Date' },
      { key: 'seller', label: 'Your business name, address and tax number', multiline: true },
      { key: 'buyer', label: 'Customer name and address', multiline: true },
      { key: 'items', label: 'Items, one per line with quantity and amount', multiline: true },
      { key: 'total', label: 'Total (you calculate it)' },
      { key: 'terms', label: 'Payment terms', multiline: true },
    ],
    build: (v) => ({
      title: `Invoice ${v('number')}`,
      lines: [
        ...block(...labelled('Date', v('date'))),
        ...(v('seller') ? block('From', v('seller')) : []),
        ...(v('buyer') ? block('Bill to', v('buyer')) : []),
        ...(v('items') ? block('Items', v('items')) : []),
        ...block(...labelled('Total', v('total'))),
        ...(v('terms') ? block('Payment terms', v('terms')) : []),
      ],
    }),
  },
  {
    id: 'quotation',
    name: 'Quotation',
    fields: [
      { key: 'number', label: 'Quotation number', required: true },
      { key: 'date', label: 'Date' },
      { key: 'customer', label: 'Customer name and address', multiline: true },
      { key: 'items', label: 'Items or services, one per line with price', multiline: true },
      { key: 'validity', label: 'Valid until' },
      { key: 'terms', label: 'Terms', multiline: true },
      { key: 'from', label: 'Your name and business', multiline: true },
    ],
    build: (v) => ({
      title: `Quotation ${v('number')}`,
      lines: [
        ...block(...labelled('Date', v('date')), ...labelled('Valid until', v('validity'))),
        ...(v('customer') ? block('To', v('customer')) : []),
        ...(v('items') ? block('Items', v('items')) : []),
        ...(v('terms') ? block('Terms', v('terms')) : []),
        ...block(v('from')),
      ],
    }),
  },
  {
    id: 'minutes', name: 'Meeting minutes',
    fields: [
      { key: 'subject', label: 'Meeting title', required: true },
      { key: 'date', label: 'Meeting date' },
      { key: 'people', label: 'Attendees', multiline: true },
      { key: 'decisions', label: 'Decisions', multiline: true },
      { key: 'actions', label: 'Actions, owners and deadlines', multiline: true },
    ],
    build: v => ({title: v('subject'), lines: [
      ...block(...labelled('Date', v('date')), ...labelled('Attendees', v('people'))),
      ...(v('decisions') ? block('Decisions', v('decisions')) : []),
      ...(v('actions') ? block('Action items', v('actions')) : []),
    ]}),
  },
  {
    id: 'notice-hi', name: 'सूचना पत्र',
    fields: [
      { key: 'subject', label: 'विषय', required: true },
      { key: 'date', label: 'दिनांक' },
      { key: 'to', label: 'प्राप्तकर्ता', multiline: true },
      { key: 'body', label: 'सूचना', multiline: true },
      { key: 'from', label: 'नाम और पद', multiline: true },
    ],
    build: v => ({title: v('subject'), lines: [
      ...block(...labelled('दिनांक', v('date'))), ...block(v('to')), ...block(v('body')), ...block(v('from')),
    ]}),
  },
  outline('resume','Resume','Full name',['Contact','Professional summary','Experience','Education','Skills']),
  outline('cover-letter','Cover letter','Position',['Hiring manager','Introduction','Relevant experience','Closing','Contact']),
  outline('application','Application','Subject',['Date','To','Request','Reason','Applicant']),
  outline('official','Government letter','Subject',['Reference number','Date','Department','Recipient','Message','Enclosures','Signatory']),
  outline('agreement','Agreement','Agreement title',['Parties','Effective date','Scope','Terms','Signatures']),
  outline('certificate','Certificate','Certificate title',['Presented to','Achievement','Issued by','Date','Signature']),
  outline('notice','Notice','Subject',['Date','Audience','Announcement','Contact']),
  outline('letterhead','Letterhead','Organisation',['Address','Contact information','Reference','Date','Message']),
];

/** The template picked on the Home screen, so that the Templates screen opens on it. */
let picked = 'letter';
export const pickTemplate = (id: string) => { picked = id; };
export const pickedTemplate = () => picked;

export function fill(template: Template, values: Record<string, string>): { title: string; body: string } {
  const { title, lines } = template.build((key) => (values[key] ?? '').trim());
  return { title, body: lines.join('\n').replace(/\n+$/, '') };
}
