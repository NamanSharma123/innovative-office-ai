/** Which window shows the page. The Mac window has its own address scheme; the Ubuntu window names itself. */
export const linux = window.navigator.userAgent.startsWith('InnovativeOfficeAI-GTK/');
/** The live Writer, Sheets and Slides editor runs in both. The name is history: the Mac was first. */
export const mac = window.location.protocol === 'ioaiapp:' || linux;
export const computer = linux ? 'computer' : 'Mac';
export const FILES = linux ? 'folder' : 'Finder';
/** Shortcuts are written the Mac way in the code: ⌘S, ⇧⌘B, ⌘ K. */
export const shortcut = (text: string) => linux ? text.replace(/⇧⌘ ?/g, 'Ctrl+Shift+').replace(/⌘ ?/g, 'Ctrl+') : text;
