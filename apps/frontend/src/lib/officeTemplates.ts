/** The built-in templates of the Mac editor. The service holds the documents; a test compares the identifiers. */
import type { Kind } from './macDrafts';

export interface OfficeTemplate { id: string; name: string; kind: Kind; category: string }

const list = (kind: Kind, category: string, items: Record<string, string>): OfficeTemplate[] =>
  Object.entries(items).map(([id, name]) => ({ id, name, kind, category }));

export const OFFICE_TEMPLATES: readonly OfficeTemplate[] = [
  ...list('writer', 'Career', { resume: 'Resume', 'cover-letter': 'Cover letter' }),
  ...list('writer', 'Letters and notices', {
    application: 'Application', 'business-letter': 'Business letter', 'government-letter': 'Government letter',
    notice: 'Notice', 'notice-hindi': 'सूचना (Hindi notice)', letterhead: 'Letterhead', certificate: 'Certificate',
  }),
  ...list('writer', 'Business', {
    invoice: 'Invoice', quotation: 'Quotation', agreement: 'Agreement', 'meeting-minutes': 'Meeting minutes', report: 'Report',
  }),
  ...list('sheets', 'Registers', {
    'attendance-register': 'Attendance register', 'stock-management': 'Stock management', 'sales-register': 'Sales register',
    'purchase-register': 'Purchase register', 'invoice-register': 'Invoice register', 'student-marksheet': 'Student marksheet',
  }),
  ...list('sheets', 'Money', {
    'salary-sheet': 'Salary sheet', 'expense-tracker': 'Expense tracker', 'monthly-budget': 'Monthly budget',
    'profit-and-loss': 'Profit and loss statement', 'emi-calculator': 'EMI calculator', 'gst-calculator': 'GST calculator',
    'income-tax-calculator': 'Income tax estimate',
  }),
  ...list('slides', 'Presentations', {
    'business-presentation': 'Business presentation', 'educational-presentation': 'Educational presentation',
    'project-report': 'Project report', 'company-introduction': 'Company introduction',
    'sales-presentation': 'Sales presentation', 'training-presentation': 'Training presentation',
  }),
];

export const CATEGORIES = [...new Set(OFFICE_TEMPLATES.map((item) => item.category))];

const pictures = import.meta.glob<string>('../assets/templates/*.png', { eager: true, import: 'default', query: '?url' });
/** The first page, drawn by the office engine when the template was made. */
export const templatePicture = (id: string): string | undefined => pictures[`../assets/templates/${id}.png`];
