/** Product tools required by the contract (C-UI) that are not implemented yet. PDF, text recognition, translation, the writing assistant and Locker have their own screens. */
import type { IconName } from '../components/icons';

export interface Tool {
  id: string;
  name: string;
  summary: string;
  icon: IconName;
}

export interface DocumentType {
  id: 'writer' | 'sheets' | 'slides';
  name: string;
  summary: string;
  formats: string;
}

export const DOCUMENT_TYPES: readonly DocumentType[] = [
  { id: 'writer', name: 'Writer', summary: 'Letters, reports and notices', formats: 'DOCX' },
  { id: 'sheets', name: 'Sheets', summary: 'Tables, budgets and registers', formats: 'XLSX' },
  { id: 'slides', name: 'Slides', summary: 'Presentations', formats: 'PPTX' },
];

export const DOCUMENT_TOOLS: readonly Tool[] = [
  { id: 'images', name: 'Image Extractor', summary: 'Save the pictures inside a document', icon: 'image' },
  { id: 'draw', name: 'Draw', summary: 'Diagrams and drawings', icon: 'draw' },
  { id: 'batch', name: 'Batch', summary: 'Run one task on many files', icon: 'stack' },
];

export const AI_TOOLS: readonly Tool[] = [
  { id: 'voice', name: 'Voice Reader and Typing', summary: 'Listen to a document or dictate text', icon: 'voice' },
];
