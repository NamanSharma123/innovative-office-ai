/** What the assistant can be asked to do, and the task another screen asked it to start with. */
export type TaskId = 'chat' | 'write' | 'improve' | 'summarize' | 'ask' | 'formula' | 'outline';

export interface Task {
  id: TaskId;
  name: string;
  /** What goes in the box. */
  prompt: string;
  /** A starting line offered on an empty screen. */
  example: string;
  /** "needed": cannot run without a document. "useful": offered. */
  document?: 'needed' | 'useful';
}

export const TASKS: readonly Task[] = [
  { id: 'write', name: 'Draft', prompt: 'What should be written, for whom, and with which details?', example: 'A notice to all staff that the office will be closed on 26 January for Republic Day.' },
  { id: 'improve', name: 'Improve', prompt: 'Paste the text to improve', example: 'kindly find attach the report which we have talk about last week, pls revert asap' },
  { id: 'summarize', name: 'Summarize', prompt: 'Attach a document, or paste text to summarize', example: 'Summarize the attached document.', document: 'useful' },
  { id: 'ask', name: 'Ask a document', prompt: 'Your question about the attached document', example: 'What is the last date mentioned, and what is due then?', document: 'needed' },
  { id: 'formula', name: 'Formula', prompt: 'What should the spreadsheet work out? Say which columns hold what.', example: 'Column B has amounts and column C has "Paid" or "Pending". Total the pending amounts.' },
  { id: 'outline', name: 'Slide outline', prompt: 'What is the presentation about, and for whom?', example: 'A five-slide presentation for new staff on keeping office files safe.' },
  { id: 'chat', name: 'Question', prompt: 'Ask a question', example: 'How should I address a letter to a government department?' },
];

export const task = (id: string): Task => TASKS.find((item) => item.id === id) ?? (TASKS[0] as Task);

let requested: TaskId | null = null;

/** Called by a link on another screen, before it navigates to the assistant. */
export const requestTask = (id: TaskId) => {
  requested = id;
};

export const takeRequestedTask = (): TaskId | null => {
  const found = requested;
  requested = null;
  return found;
};
