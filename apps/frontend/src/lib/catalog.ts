/** Product tools required by the contract (C-UI). None of them is implemented yet. */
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
  { id: 'pdf', name: 'PDF', summary: 'Merge, split, compress and convert PDF files', icon: 'file' },
  { id: 'ocr', name: 'Photo to Word or Excel', summary: 'Read printed pages from a photo or scan', icon: 'scan' },
  { id: 'images', name: 'Image Extractor', summary: 'Save the pictures inside a document', icon: 'image' },
  { id: 'draw', name: 'Draw', summary: 'Diagrams and drawings', icon: 'draw' },
  { id: 'locker', name: 'Locker', summary: 'Keep selected files encrypted', icon: 'lock' },
  { id: 'batch', name: 'Batch', summary: 'Run one task on many files', icon: 'stack' },
];

export const AI_TOOLS: readonly Tool[] = [
  { id: 'translator', name: 'Translator', summary: 'Translate documents on this computer', icon: 'translate' },
  { id: 'voice', name: 'Voice Reader and Typing', summary: 'Listen to a document or dictate text', icon: 'voice' },
  { id: 'generator', name: 'Generator', summary: 'Draft letters, reports and slides for you to review', icon: 'spark' },
  { id: 'assistant', name: 'Assistant', summary: 'Ask questions about your documents', icon: 'chat' },
];
