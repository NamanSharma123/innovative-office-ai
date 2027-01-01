/** Which window shows the page. The Mac window has its own address scheme; the others name themselves. Windows does so
 * only when the live editor is part of the installation. Otherwise it keeps the LibreOffice editor it has. */
const agent = window.navigator.userAgent;
export const pc = agent.startsWith('InnovativeOfficeAI-GTK/') || agent.startsWith('InnovativeOfficeAI-WebView2/');
/** The live Writer, Sheets and Slides editor runs in all of them. The name is history: the Mac was first. */
export const mac = window.location.protocol === 'ioaiapp:' || pc;
export const computer = pc ? 'computer' : 'Mac';
export const FILES = pc ? 'folder' : 'Finder';
/** Shortcuts are written the Mac way in the code: ⌘S, ⇧⌘B, ⌘ K. */
export const shortcut = (text: string) => pc ? text.replace(/⇧⌘ ?/g, 'Ctrl+Shift+').replace(/⌘ ?/g, 'Ctrl+') : text;
