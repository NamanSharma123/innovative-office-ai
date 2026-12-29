/** Plain-language text for states and refusals reported by the local service. Codes in, sentences out. */
import { ApiError, type SessionState } from './api';

export const STATE_TEXT: Record<SessionState, string> = {
  clean: 'No changes yet.',
  edited: 'Has changes that are not saved to the original file.',
  conflict: 'Someone else changed the original file, and this copy has changes too.',
  original_changed: 'Someone else changed the original file after you opened it.',
  original_missing: 'The original file is no longer there.',
};

/** Why a request was refused, in the words a person needs. Codes come from the local service. */
export const REASON_TEXT: Record<string, string> = {
  original_changed: 'The original file was changed by someone else. Nothing was written. Save a copy under a new name, or choose to replace their version.',
  original_missing: 'The original file is no longer there. Save a copy under a new name.',
  macros_would_change: 'Saving would change or remove the macros in this document. Macros are never changed silently. Save a copy under a new name instead.',
  copy_changed: 'The working copy changed while it was being saved. Nothing was written. Try again.',
  original_locked: 'Another program has the original file open, so it cannot be replaced. Close it there, or save a copy under a new name.',
  editor_busy: 'A document is already open. Close it before starting another.',
  opening_disabled: 'Opening existing files is turned off in this build while its security checks are finished.',
  macros_refused: 'This file contains macros or other active content, so it is not opened. Macros stay switched off.',
  save_refused: 'The edited document did not pass the safety check, so nothing was written. Your original file is unchanged.',
  unsupported_type: 'This kind of file cannot be opened here yet. Word, Excel and PowerPoint files can.',
  too_many_documents: 'Four documents are already open. Close one before opening another.',
  not_enough_memory: 'This computer does not have enough free memory for another document. Save and close one first.',
  no_such_document: 'That document is no longer open.',
  no_document: 'There is no open document.',
  unsaved_changes: 'This document has changes that are not saved.',
  editor_ended: 'The editor stopped.',
  editor_not_isolated: 'The editor could not be isolated from other programs, so it was not started.',
  save_in_progress: 'This document is already being saved.',
  read_only: 'That file is read-only. Use Save as to keep your changes in a new file.',
  destination_changed: 'The saved file was changed or removed by someone else. Nothing was written. Save a copy under a new name.',
  editor_not_answering: 'The editor is not answering right now. Your document is kept; try again in a moment.',
  dialog_unavailable: 'The save dialog is not available.',
  write_failed: 'The file could not be written. Check free space and access to the folder.',
  engine_unavailable: 'LibreOffice was not found on this computer.',
  target_exists: 'A file with that name already exists. Existing files are never replaced here. Choose a new name.',
  editor_open: 'The document is still open in LibreOffice. Close it there first.',
  confirmation_required: 'Confirm first.',
  pdf_would_lose_charts: 'This file has charts, which this export would leave out. Open it and use File, Export as PDF in LibreOffice.',
  save_location_refused: 'That location cannot be used. Choose a folder on this computer and keep the same file type.',
  save_failed: 'The file could not be written. Check free space and access to the folder.',
  unknown_session: 'That working copy no longer exists.',
  network_protection_missing: 'Network protection for the editor is not verified on this computer, so documents cannot be opened.',
  too_many_sessions: 'Too many documents are in progress. Save back or discard some first.',
  unknown_recovery: 'That recovered document is no longer there.',
  recovery_untrusted: 'This recovered document could not be verified as made by this application on this account, so it was not opened.',
  recovery_damaged: 'This recovered document has changed since it was saved, so it was not opened.',
  discard_failed: 'The recovered data could not be removed. Close LibreOffice and try again.',
  macro_module_unknown: 'That module is no longer in the document.',
  macro_module_exists: 'A module with that name already exists. Choose another name.',
  macro_name_invalid: 'Use a name of up to 31 letters, digits or underscores that does not start with a digit.',
  macro_source_unsupported: 'Macro text can be shown and edited only in OpenDocument files (ODT, ODS, ODP).',
  macro_source_unreadable: 'The macro text could not be read.',
  macro_source_too_large: 'The macro text is too large.',
  macro_source_invalid: 'The text contains characters that cannot be stored.',
};

export function describeFailure(error: unknown): string {
  if (!(error instanceof ApiError)) return 'The request failed.';
  const known = error.reason ? REASON_TEXT[error.reason] : undefined;
  if (known) return known;
  if (error.reasons.length > 0) return `The edited document cannot be saved: ${error.reasons.join(' ')}`;
  return error.message;
}

