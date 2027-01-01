/**
 * The only network access in the UI: same-origin calls to the local API. The UI holds no credential. The
 * desktop shell adds it to these requests inside WebView2 (threat model SR-24), so a page opened any other
 * way is refused by the server.
 */
import type { NetworkTiming } from './timing';

export type ApiPath = `/api/v1/${string}`;

export const NOT_LICENSED = 'Your licence does not include this. See Settings, Licensing and updates.';

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number | null = null,
    readonly requestId: string | null = null,
    readonly network: NetworkTiming | null = null,
    /** A fixed code that says why a request was refused, for example `original_changed`. Never a path or a name. */
    readonly reason: string | null = null,
    /** Plain-language reasons a document was refused (422). */
    readonly reasons: string[] = [],
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export interface Health {
  status: 'ok';
  version: string;
  api_version: string;
  build?: string;
}

export interface Latency {
  route: string;
  method: string;
  count: number;
  p50_ms: number;
  p95_ms: number;
  p99_ms: number;
}

export interface Resources {
  backend_rss_bytes: number | null;
  children_rss_bytes: number | null;
  child_processes: number | null;
  cpu_utilization_ratio: number | null;
  disk_free_bytes: number | null;
  dropped_log_records: number;
  latency: Latency[];
}

type Guard<T> = (value: unknown) => value is T;

export interface Preferences {
  theme: 'system' | 'light' | 'dark';
  retention_hours: number;
  low_disk_gb: number;
  /** 0 = autosave is off. */
  autosave_minutes?: number;
  /** macOS editor: how long a change may wait for its recovery copy. 0 = off. */
  live_autosave_seconds?: number;
  /** macOS editor: when recovery copies are deleted. 0 = only by hand. */
  recovery_days?: number;
  /** The editor's ribbon and the favourites, as the user arranged them. */
  ribbon_compact?: boolean;
  quick_access?: string[];
  ribbon_hidden?: string[];
  favorite_actions?: string[];
  favorite_templates?: string[];
}

export interface StorageCategory {
  id: string;
  bytes: number;
  removable_bytes: number;
  removable_items: number;
}

export interface StorageReport {
  custom_location: boolean;
  free_bytes: number | null;
  low_space: boolean;
  jobs_active: boolean;
  categories: StorageCategory[];
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

export const isHealth: Guard<Health> = (value): value is Health =>
  isObject(value) && value.status === 'ok' && typeof value.version === 'string' && typeof value.api_version === 'string';

const isCount = (value: unknown) => value === null || typeof value === 'number';

export const isPreferences: Guard<Preferences> = (value): value is Preferences =>
  isObject(value) && ['system', 'light', 'dark'].includes(value.theme as string) &&
  typeof value.retention_hours === 'number' && typeof value.low_disk_gb === 'number';

export const isStorageReport: Guard<StorageReport> = (value): value is StorageReport =>
  isObject(value) && typeof value.custom_location === 'boolean' && isCount(value.free_bytes) &&
  typeof value.low_space === 'boolean' && typeof value.jobs_active === 'boolean' &&
  Array.isArray(value.categories) && value.categories.every((item: unknown) =>
    isObject(item) && typeof item.id === 'string' && typeof item.bytes === 'number' &&
    typeof item.removable_bytes === 'number' && typeof item.removable_items === 'number');

export const isCleanResult: Guard<{ freed_bytes: number }> = (value): value is { freed_bytes: number } =>
  isObject(value) && typeof value.freed_bytes === 'number';

export const isResources: Guard<Resources> = (value): value is Resources =>
  isObject(value) &&
  ['backend_rss_bytes', 'children_rss_bytes', 'child_processes', 'cpu_utilization_ratio', 'disk_free_bytes'].every(
    (key) => isCount(value[key]),
  ) &&
  typeof value.dropped_log_records === 'number' &&
  Array.isArray(value.latency);

export interface Job {
  id: string;
  kind: string;
  state: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  cancel_requested: boolean;
  progress: number;
  error_code: string;
  notice?: string;
  /** Counts and sizes of a finished PDF task. */
  measures?: Partial<Record<'pages' | 'files' | 'input_bytes' | 'output_bytes', number>>;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

const JOB_STATES = ['queued', 'running', 'succeeded', 'failed', 'cancelled'];

export const isJob: Guard<Job> = (value): value is Job =>
  isObject(value) &&
  typeof value.id === 'string' && /^[0-9a-f]{32}$/.test(value.id) &&
  typeof value.kind === 'string' &&
  JOB_STATES.includes(value.state as string) &&
  typeof value.cancel_requested === 'boolean' &&
  typeof value.progress === 'number' &&
  typeof value.error_code === 'string' &&
  typeof value.created_at === 'string';

export interface PdfLook {
  pages: number;
  page?: number;
  bytes?: number;
  metadata?: Record<string, string>;
  png?: string;
  /** Pages that hold the searched words, and how many times each. */
  matches?: { page: number; count: number }[];
  total?: number;
}

export interface VaultState {
  exists: boolean;
  unlocked: boolean;
  count: number;
  idle_minutes: number;
  seconds_left: number;
  retry_after: number;
  /** Opening with the Mac's Keychain. "unavailable" on other systems. */
  keychain?: 'unavailable' | 'off' | 'on';
}

export interface VaultItem { id: string; name: string; size: number; added: number }

export const isVaultState: Guard<VaultState> = (value): value is VaultState =>
  isObject(value) && typeof value.exists === 'boolean' && typeof value.unlocked === 'boolean' &&
  typeof value.count === 'number' && typeof value.idle_minutes === 'number' &&
  typeof value.seconds_left === 'number' && typeof value.retry_after === 'number';

export const isVaultItems: Guard<{ items: VaultItem[] }> = (value): value is { items: VaultItem[] } =>
  isObject(value) && Array.isArray(value.items) && value.items.every((item) =>
    isObject(item) && typeof item.id === 'string' && typeof item.name === 'string' &&
    typeof item.size === 'number' && typeof item.added === 'number');

export const isVaultDone: Guard<Record<string, unknown>> = (value): value is Record<string, unknown> => isObject(value);

export const isPdfState: Guard<{ enabled: boolean; test_only?: boolean }> = (
  value,
): value is { enabled: boolean; test_only?: boolean } =>
  isObject(value) && typeof value.enabled === 'boolean';

export const isPdfPick: Guard<{ selected: boolean; document: { id: string; name: string } | null }> = (
  value,
): value is { selected: boolean; document: { id: string; name: string } | null } =>
  isObject(value) && typeof value.selected === 'boolean' && (value.document === null ||
    (isObject(value.document) && typeof value.document.id === 'string' &&
      typeof value.document.name === 'string'));

export const isPdfLook: Guard<PdfLook> = (value): value is PdfLook =>
  isObject(value) && typeof value.pages === 'number' &&
  (value.png === undefined || (typeof value.png === 'string' && /^[A-Za-z0-9+/=]*$/.test(value.png))) &&
  (value.total === undefined || typeof value.total === 'number') &&
  (value.matches === undefined || (Array.isArray(value.matches) && value.matches.every((hit) =>
    isObject(hit) && typeof hit.page === 'number' && typeof hit.count === 'number')));

export interface OcrState {
  enabled: boolean;
  test_only: boolean;
  languages: string[];
}

export const isOcrState: Guard<OcrState> = (value): value is OcrState =>
  isObject(value) && typeof value.enabled === 'boolean' && typeof value.test_only === 'boolean' &&
  Array.isArray(value.languages) && value.languages.every((item) => typeof item === 'string');

export interface TranslateState { directions: string[]; max_characters: number; documents?: boolean; pdf?: boolean }

export const isTranslateState: Guard<TranslateState> = (value): value is TranslateState =>
  isObject(value) && typeof value.max_characters === 'number' && Array.isArray(value.directions) &&
  value.directions.every((item) => typeof item === 'string');

export interface Translation { text: string; numbers_differ: boolean; source?: string }

export const isTranslation: Guard<Translation> = (value): value is Translation =>
  isObject(value) && typeof value.text === 'string' && typeof value.numbers_differ === 'boolean' &&
  (value.source === undefined || typeof value.source === 'string');

export const isTranslateDocument: Guard<{ selected: boolean; job_id: string | null; name: string | null }> = (
  value,
): value is { selected: boolean; job_id: string | null; name: string | null } =>
  isObject(value) && typeof value.selected === 'boolean' &&
  (value.job_id === null || (typeof value.job_id === 'string' && /^[0-9a-f]{32}$/.test(value.job_id))) &&
  (value.name === null || typeof value.name === 'string');

export interface ModelStatus {
  id: string;
  name: string;
  short_name: string;
  licence: string;
  status: 'ready' | 'missing' | 'changed';
  tasks: string[];
  limits: string;
  need_bytes: number;
  manifest: 'verified' | 'unsigned' | 'untrusted' | 'invalid';
}

export interface AssistantState {
  problem: string | null;
  model: string;
  model_licence: string;
  runtime: string;
  available_memory_bytes: number;
  total_memory_bytes: number;
  recommended_memory_bytes: number;
  threads: number;
  busy: boolean;
  max_characters: number;
  mode: string | null;
  models: ModelStatus[];
}

export const isAssistantState: Guard<AssistantState> = (value): value is AssistantState =>
  isObject(value) && (value.problem === null || typeof value.problem === 'string') && typeof value.model === 'string' &&
  ['available_memory_bytes', 'total_memory_bytes', 'recommended_memory_bytes', 'max_characters'].every(
    (key) => typeof value[key] === 'number') &&
  Array.isArray(value.models) && value.models.every((model: unknown) =>
    isObject(model) && typeof model.id === 'string' && typeof model.name === 'string' &&
    typeof model.short_name === 'string' && typeof model.status === 'string' && isStringArray(model.tasks) &&
    typeof model.limits === 'string');

export interface AssistantOutput {
  state: 'loading' | 'writing' | 'done' | 'stopped' | 'failed';
  text: string;
  conversation: string;
  document_shortened: boolean;
  first_text_ms: number | null;
  total_ms: number | null;
  saved: boolean;
  mode?: string;
  model?: string;
  model_name?: string;
  routing?: string;
  substituted?: boolean;
}

export const isAssistantOutput: Guard<AssistantOutput> = (value): value is AssistantOutput =>
  isObject(value) && ['loading', 'writing', 'done', 'stopped', 'failed'].includes(value.state as string) &&
  typeof value.text === 'string' && typeof value.document_shortened === 'boolean';

export const isAssistantRun: Guard<{ job_id: string; conversation: string }> = (
  value,
): value is { job_id: string; conversation: string } =>
  isObject(value) && typeof value.job_id === 'string' && /^[0-9a-f]{32}$/.test(value.job_id) &&
  typeof value.conversation === 'string' && /^[0-9a-f]{32}$/.test(value.conversation);

export interface Attachment { id: string; name: string; characters: number; truncated: boolean }

export const isAttachResult: Guard<{ selected: boolean; attachment: Attachment | null }> = (
  value,
): value is { selected: boolean; attachment: Attachment | null } =>
  isObject(value) && typeof value.selected === 'boolean' && (value.attachment === null ||
    (isObject(value.attachment) && typeof value.attachment.id === 'string' && typeof value.attachment.name === 'string' &&
      typeof value.attachment.characters === 'number' && typeof value.attachment.truncated === 'boolean'));

export interface ConversationSummary { id: string; title: string; updated: number }

export const isConversationList: Guard<ConversationSummary[]> = (value): value is ConversationSummary[] =>
  Array.isArray(value) && value.every((item: unknown) =>
    isObject(item) && typeof item.id === 'string' && /^[0-9a-f]{32}$/.test(item.id) && typeof item.title === 'string');

export interface ConversationTurn { task: string; user: string; assistant: string; attachment: string; stopped: boolean }

export const isConversation: Guard<{ id: string; turns: ConversationTurn[] }> = (
  value,
): value is { id: string; turns: ConversationTurn[] } =>
  isObject(value) && Array.isArray(value.turns) && value.turns.every((turn: unknown) =>
    isObject(turn) && typeof turn.user === 'string' && typeof turn.assistant === 'string' &&
    typeof turn.task === 'string' && typeof turn.attachment === 'string' && typeof turn.stopped === 'boolean');

export const isCleanup: Guard<{ removed: number }> = (value): value is { removed: number } =>
  isObject(value) && typeof value.removed === 'number';

/** No job if the person cancelled the save window. */
export const isOcrRun: Guard<{ job_id: string | null }> = (value): value is { job_id: string | null } =>
  isObject(value) && (typeof value.job_id === 'string' || value.job_id === null);

/** A part of a page, as fractions of its width and height. */
export interface PageRegion {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface OcrText {
  text: string;
  truncated: boolean;
  pages: number;
  /** How sure the reader was, 0 to 100, and the words it was least sure of. */
  confidence?: number | null;
  doubtful?: string[];
}

export const isOcrText: Guard<OcrText> = (value): value is OcrText =>
  isObject(value) && typeof value.text === 'string' && typeof value.truncated === 'boolean' &&
  typeof value.pages === 'number' &&
  (value.confidence === undefined || value.confidence === null || typeof value.confidence === 'number') &&
  (value.doubtful === undefined || (Array.isArray(value.doubtful) && value.doubtful.every((word) => typeof word === 'string')));

export const isPrinting: Guard<{ printing: boolean }> = (value): value is { printing: boolean } =>
  isObject(value) && typeof value.printing === 'boolean';

export const isOcrSave: Guard<{ saved: boolean; name: string | null }> = (
  value,
): value is { saved: boolean; name: string | null } =>
  isObject(value) && typeof value.saved === 'boolean' && (value.name === null || typeof value.name === 'string');

export const isPdfRun: Guard<{ selected: boolean; job_id: string | null }> = (
  value,
): value is { selected: boolean; job_id: string | null } =>
  isObject(value) && typeof value.selected === 'boolean' &&
  (value.job_id === null || (typeof value.job_id === 'string' && /^[0-9a-f]{32}$/.test(value.job_id)));

export const isJobList: Guard<Job[]> = (value): value is Job[] => Array.isArray(value) && value.every(isJob);

export const isJobAccepted: Guard<{ job_id: string }> = (value): value is { job_id: string } =>
  isObject(value) && typeof value.job_id === 'string';

export type NetworkProtection = 'protected' | 'missing' | 'ineffective' | 'unknown' | 'unsupported';
const NETWORK_PROTECTION: readonly string[] = ['protected', 'missing', 'ineffective', 'unknown', 'unsupported'];

export interface Engine {
  state: 'available' | 'missing' | 'unsupported' | 'untrusted';
  version: string | null;
  opening_enabled: boolean;
  network_protection: NetworkProtection;
}

export const isEngine: Guard<Engine> = (value): value is Engine =>
  isObject(value) && ['available', 'missing', 'unsupported', 'untrusted'].includes(value.state as string) &&
  (value.version === null || typeof value.version === 'string') && typeof value.opening_enabled === 'boolean' &&
  NETWORK_PROTECTION.includes(value.network_protection as string);

export interface Protection {
  network_protection: NetworkProtection;
  problems: string[];
  programs: number;
  rule_group: string;
  setup_available: boolean;
}

export const isProtection: Guard<Protection> = (value): value is Protection =>
  isObject(value) && NETWORK_PROTECTION.includes(value.network_protection as string) &&
  Array.isArray(value.problems) && value.problems.every((item) => typeof item === 'string') &&
  typeof value.programs === 'number' && typeof value.rule_group === 'string' &&
  typeof value.setup_available === 'boolean';

export interface RecentDocument {
  pinned?: boolean;
  id: number;
  name: string;
  opened_at: string;
  /** Absent when the file was not checked, for example on another drive. */
  size?: number;
  modified_at?: string;
  missing?: boolean;
  favorite?: boolean;
  /** The name of the folder the file is in, never its path. */
  folder?: string;
  created_at?: string;
  last_opened_at?: string;
}

export const isRevealed: Guard<{ shown: boolean }> = (value): value is { shown: boolean } =>
  isObject(value) && typeof value.shown === 'boolean';

export const isLocated: Guard<{ located: boolean }> = (value): value is { located: boolean } =>
  isObject(value) && typeof value.located === 'boolean';

export const isRecentList: Guard<RecentDocument[]> = (value): value is RecentDocument[] =>
  Array.isArray(value) && value.every((item) =>
    isObject(item) && typeof item.id === 'number' && typeof item.name === 'string' && typeof item.opened_at === 'string' &&
    (item.pinned === undefined || typeof item.pinned === 'boolean') &&
    (item.size === undefined || typeof item.size === 'number') &&
    (item.modified_at === undefined || typeof item.modified_at === 'string') &&
    (item.missing === undefined || typeof item.missing === 'boolean') &&
    (item.favorite === undefined || typeof item.favorite === 'boolean') &&
    [item.folder, item.created_at, item.last_opened_at].every((text) => text === undefined || typeof text === 'string'));

export const isFavorite: Guard<{ recent_id: number; favorite: boolean }> = (value): value is { recent_id: number; favorite: boolean } =>
  isObject(value) && typeof value.recent_id === 'number' && typeof value.favorite === 'boolean';

export const isPinned: Guard<{ recent_id: number; pinned: boolean }> = (value): value is {recent_id:number;pinned:boolean} =>
  isObject(value) && typeof value.recent_id === 'number' && typeof value.pinned === 'boolean';

export const isForgotten: Guard<{ removed: number }> = (value): value is { removed: number } =>
  isObject(value) && typeof value.removed === 'number';

export const isCreateResult: Guard<{ selected: boolean; job_id: string | null }> = (
  value,
): value is { selected: boolean; job_id: string | null } =>
  isObject(value) && typeof value.selected === 'boolean' &&
  (value.job_id === null || (typeof value.job_id === 'string' && /^[0-9a-f]{32}$/.test(value.job_id)));

/** One open document, as the tab bar shows it. */
export interface EditorTab {
  id: string;
  kind: string;
  title: string;
  state: 'starting' | 'ready' | 'failed' | 'none';
  modified: boolean | null;
  /** When the last recovery copy was made (empty if none). */
  autosaved_at?: string;
}

export interface EditorStatus {
  state: 'none' | 'starting' | 'ready' | 'unresponsive' | 'failed';
  reason: string;
  kind: string;
  title: string;
  modified: boolean | null;
  timings: Record<string, number>;
  /** The document that is shown (its identifier), or an empty string when none is open. */
  active: string;
  /** Every open document, in tab order. */
  documents: EditorTab[];
  /** A file command the person gave inside the editor (Ctrl+S, File > Save As…), delivered once. */
  request?: EditorRequest;
}

export type EditorRequest = 'save' | 'save_as' | 'export_pdf' | 'close';

const isEditorTab = (value: unknown): value is EditorTab =>
  isObject(value) && typeof value.id === 'string' && typeof value.kind === 'string' &&
  typeof value.title === 'string' && ['starting', 'ready', 'failed', 'none'].includes(value.state as string) &&
  (value.modified === null || typeof value.modified === 'boolean');

export const isEditorStatus: Guard<EditorStatus> = (value): value is EditorStatus =>
  isObject(value) && ['none', 'starting', 'ready', 'unresponsive', 'failed'].includes(value.state as string) &&
  typeof value.reason === 'string' && typeof value.kind === 'string' && typeof value.title === 'string' &&
  (value.modified === null || typeof value.modified === 'boolean') && isObject(value.timings) &&
  typeof value.active === 'string' && Array.isArray(value.documents) && value.documents.every(isEditorTab) &&
  (value.request === undefined || ['save', 'save_as', 'export_pdf', 'close'].includes(value.request as string));

export const isEditorStarted: Guard<{ document_id: string }> = (value): value is { document_id: string } =>
  isObject(value) && typeof value.document_id === 'string';

export const isEditorOpened: Guard<{ opened: boolean; document_id: string }> = (
  value,
): value is { opened: boolean; document_id: string } =>
  isObject(value) && typeof value.opened === 'boolean' && typeof value.document_id === 'string';

export const isEditorSaved: Guard<{ result: 'saved' | 'cancelled' }> = (
  value,
): value is { result: 'saved' | 'cancelled' } =>
  isObject(value) && (value.result === 'saved' || value.result === 'cancelled');

export const isNothing: Guard<Record<string, never>> = (value): value is Record<string, never> =>
  isObject(value) && Object.keys(value).length === 0;

export const isOpenResult: Guard<{ opened: boolean; name: string | null }> = (
  value,
): value is { opened: boolean; name: string | null } =>
  isObject(value) && typeof value.opened === 'boolean' && (value.name === null || typeof value.name === 'string');

export type SessionState = 'clean' | 'edited' | 'conflict' | 'original_changed' | 'original_missing';

/** A working copy of a document: private to this application, and kept until you save it back or discard it. */
export interface DocumentSession {
  id: string;
  name: string;
  suffix: string;
  state: SessionState;
  copy_modified: boolean;
  original: 'unchanged' | 'modified' | 'missing';
  editor_open: boolean;
  macros_bearing: boolean;
  macro_parts: number;
  macro_events: number;
  macros_signed: boolean;
  opened_at: string;
  saved_back_at: string | null;
}

const SESSION_STATES: readonly string[] = ['clean', 'edited', 'conflict', 'original_changed', 'original_missing'];

const isSession = (value: unknown): value is DocumentSession =>
  isObject(value) && typeof value.id === 'string' && /^session-[0-9a-f]{32}$/.test(value.id) &&
  typeof value.name === 'string' && typeof value.suffix === 'string' && SESSION_STATES.includes(value.state as string) &&
  typeof value.copy_modified === 'boolean' && ['unchanged', 'modified', 'missing'].includes(value.original as string) &&
  typeof value.editor_open === 'boolean' && typeof value.macros_bearing === 'boolean' &&
  typeof value.macro_parts === 'number' && typeof value.macro_events === 'number' &&
  typeof value.macros_signed === 'boolean' && typeof value.opened_at === 'string' &&
  (value.saved_back_at === null || typeof value.saved_back_at === 'string');

export const isSessionList: Guard<DocumentSession[]> = (value): value is DocumentSession[] =>
  Array.isArray(value) && value.every(isSession);

export const isSessionResult: Guard<{ done: boolean; result: string | null; name?: string | null }> = (
  value,
): value is { done: boolean; result: string | null; name?: string | null } =>
  isObject(value) && typeof value.done === 'boolean' && (value.result === null || typeof value.result === 'string');

export interface MacroMode {
  id: string;
  title: string;
  description: string;
  available: boolean;
  reasons: string[];
}

export interface MacroPolicy {
  mode: string;
  execution_enabled: boolean;
  modes: MacroMode[];
  gate: Record<string, string>;
}

const isStringArray = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every((item) => typeof item === 'string');

export const isMacroPolicy: Guard<MacroPolicy> = (value): value is MacroPolicy =>
  isObject(value) && typeof value.mode === 'string' && typeof value.execution_enabled === 'boolean' &&
  Array.isArray(value.modes) && value.modes.every((mode: unknown) =>
    isObject(mode) && typeof mode.id === 'string' && typeof mode.title === 'string' &&
    typeof mode.description === 'string' && typeof mode.available === 'boolean' && isStringArray(mode.reasons)) &&
  isObject(value.gate) && Object.values(value.gate).every((item) => typeof item === 'string');

export interface MacroPart {
  name: string;
  kind: string;
  size: number;
  sha256: string;
}

export interface MacroInventory {
  bearing: boolean;
  events: number;
  signed: boolean;
  parts: MacroPart[];
}

export const isMacroInventory: Guard<MacroInventory> = (value): value is MacroInventory =>
  isObject(value) && typeof value.bearing === 'boolean' && typeof value.events === 'number' &&
  typeof value.signed === 'boolean' && Array.isArray(value.parts) && value.parts.every((part: unknown) =>
    isObject(part) && typeof part.name === 'string' && typeof part.kind === 'string' &&
    typeof part.size === 'number' && typeof part.sha256 === 'string');

export interface RecoveryItem {
  set_id: string;
  name: string;
  suffix: string;
  size: number;
  preserved_at: string;
}

/** A document that had unsaved work when an earlier session ended. Metadata only: no path, no content. */
export interface AutosaveItem {
  id: string;
  kind: 'writer' | 'sheets' | 'slides';
  title: string;
  saved_at: string;
  size: number;
  origin: 'new' | 'opened';
  source_name: string;
}

export const isAutosaveList: Guard<AutosaveItem[]> = (value): value is AutosaveItem[] =>
  Array.isArray(value) && value.every((item: unknown) =>
    isObject(item) && typeof item.id === 'string' && ['writer', 'sheets', 'slides'].includes(item.kind as string) &&
    typeof item.title === 'string' && typeof item.saved_at === 'string' && typeof item.size === 'number' &&
    ['new', 'opened'].includes(item.origin as string) && typeof item.source_name === 'string');

export const isRecoveryList: Guard<RecoveryItem[]> = (value): value is RecoveryItem[] =>
  Array.isArray(value) && value.every((item: unknown) =>
    isObject(item) && typeof item.set_id === 'string' && typeof item.name === 'string' &&
    typeof item.suffix === 'string' && typeof item.size === 'number' && typeof item.preserved_at === 'string');

export interface MacroModule {
  library: string;
  module: string;
}

export const isMacroModules: Guard<MacroModule[]> = (value): value is MacroModule[] =>
  Array.isArray(value) && value.every((item: unknown) =>
    isObject(item) && typeof item.library === 'string' && typeof item.module === 'string');

export const isMacroSource: Guard<MacroModule & { source: string }> = (
  value,
): value is MacroModule & { source: string } =>
  isObject(value) && typeof value.library === 'string' && typeof value.module === 'string' &&
  typeof value.source === 'string';

function serverTiming(header: string | null, name: string): number | null {
  const match = header?.match(new RegExp(`(?:^|,)\\s*${name};dur=([0-9]+(?:\\.[0-9]+)?)`));
  return match ? Number(match[1]) : null;
}

export interface Exchange<T> {
  data: T;
  network: NetworkTiming;
}

export interface RequestOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
  /** Small choices and document text only. The client never sends paths. */
  body?: {
    /** PDF viewer: a picture size, words to find, or the job whose saved file is to be shown. */
    side?: number; query?: string; job_id?: string;
    type?: string; document_id?: string; favorite?: boolean; enabled?: boolean; recent_id?: number; pinned?: boolean; replace_modified_original?: boolean; confirm?: boolean;
    /** The document edited in this window: where the editing area is, a named command, an overlay, a close choice. */
    region?: { x: number; y: number; width: number; height: number; viewport_width: number } | PageRegion;
    x?: number; y?: number; width?: number; height?: number; viewport_width?: number;
    open?: boolean; arguments?: Record<string, number | string>; discard?: boolean;
    /** Text for a new document. */
    title?: string; body?: string;
    theme?: string; retention_hours?: number; low_disk_gb?: number; autosave_minutes?: number;
    live_autosave_seconds?: number; recovery_days?: number;
    /** How the ribbon is arranged, and the favourites: names from fixed lists. */
    ribbon_compact?: boolean; quick_access?: string[]; ribbon_hidden?: string[]; favorite_actions?: string[]; favorite_templates?: string[];
    /** A built-in template's name, or the opaque number of one of the user's own. */
    template?: string;
    /** An earlier version of a recovery copy. */
    version?: number;
    /** Text recognition of a marked part of the page, or into a searchable PDF. */
    searchable?: boolean;
    /** PDF tools: the first page number to print. */
    start?: number;
    /** PDF tools: opaque file IDs and small choices. */
    kind?: string; document?: string; documents?: string[]; page?: number; pages?: string;
    operation?: string; angle?: number; every?: number; quality?: number;
    /** Text recognition: choices, and the recognised text being saved. */
    language?: string; columns?: boolean; format?: string; text?: string;
    /** Translation. */
    direction?: string;
    /** Secure Locker vault: the time without use before it locks itself. */
    idle_minutes?: number;
    /** Writing assistant: choices and opaque identifiers. */
    task?: string; conversation?: string; attachment?: string; regenerate?: boolean;
    /** Exact formula builder. */
    function?: string; separator?: string; column?: string; first_row?: number; last_row?: number; sample?: string;
    conditions?: { column: string; operator: string; value: string }[];
    /** Editor protection setup. */
    action?: 'install' | 'remove';
    /** Locker: used once for one file, never stored. */
    password?: string;
    /** An installed model pack. */
    id?: string;
    /** Recovered work: an opaque set and a file name from the service's own list. */
    set_id?: string; name?: string;
    /** Basic macro text in a private working copy. Stored, never run. */
    library?: string; module?: string; source?: string; create?: boolean;
  };
}

const SAFE_PATH = /^\/api\/v1\/(?:[a-z0-9-]+\/)+$/;

export function apiGet<T>(path: ApiPath, guard: Guard<T>, options?: RequestOptions): Promise<Exchange<T>> {
  return request('GET', path, guard, options);
}

/** Without a body, an empty JSON object is sent. */
export function apiPost<T>(path: ApiPath, guard: Guard<T>, options?: RequestOptions): Promise<Exchange<T>> {
  return request('POST', path, guard, options);
}

async function request<T>(
  method: 'GET' | 'POST',
  path: ApiPath,
  guard: Guard<T>,
  { signal, timeoutMs = 5000, body: input }: RequestOptions = {},
): Promise<Exchange<T>> {
  // The shell attaches the credential to local API requests only; the UI also refuses anything else.
  if (!SAFE_PATH.test(path)) throw new ApiError('invalid_path', 'The request was not sent.');
  const controller = new AbortController();
  const cancel = () => controller.abort();
  signal?.addEventListener('abort', cancel);
  if (signal?.aborted) cancel();
  const timer = setTimeout(cancel, timeoutMs);
  const started = performance.now();
  try {
    const response = await fetch(path, {
      method,
      // X-IOAI-Request: a cross-site page cannot send a custom header, so a cookie session (platforms whose web view
      // cannot add the credential natively, ADR 0010) is accepted only with it. The cookie is HttpOnly: this code never sees it.
      headers: method === 'POST'
        ? { Accept: 'application/json', 'Content-Type': 'application/json', 'X-IOAI-Request': '1' }
        : { Accept: 'application/json', 'X-IOAI-Request': '1' },
      body: method === 'POST' ? JSON.stringify(input ?? {}) : undefined,
      cache: 'no-store',
      credentials: 'same-origin',
      redirect: 'error',
      referrerPolicy: 'no-referrer',
      signal: controller.signal,
    });
    const text = await response.text();
    const received = performance.now();
    let body: unknown = null;
    try {
      body = JSON.parse(text);
    } catch {
      // Handled below: a non-JSON body is never treated as data.
    }
    const header = response.headers.get('Server-Timing');
    const network: NetworkTiming = {
      requestId: response.headers.get('X-Request-ID'),
      fetchMs: received - started,
      parseMs: performance.now() - received,
      bytes: new TextEncoder().encode(text).length,
      serverMs: serverTiming(header, 'app'),
      dbMs: serverTiming(header, 'db'),
    };
    if (!response.ok) {
      const code = isObject(body) && typeof body.code === 'string' ? body.code : 'http_error';
      const reason = isObject(body) && typeof body.reason === 'string' ? body.reason : null;
      const message = reason === 'not_licensed' ? NOT_LICENSED
        : isObject(body) && typeof body.message === 'string' ? body.message : 'The request failed.';
      const reasons = isObject(body) && isStringArray(body.reasons) ? body.reasons : [];
      throw new ApiError(code, message, response.status, network.requestId, network, reason, reasons);
    }
    if (!guard(body)) {
      throw new ApiError('invalid_response', 'The local service sent an unexpected reply.', response.status, network.requestId, network);
    }
    return { data: body, network };
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (signal?.aborted) throw new ApiError('cancelled', 'The request was cancelled.');
    if (controller.signal.aborted) throw new ApiError('timeout', 'The local service did not answer in time.');
    throw new ApiError('unreachable', 'The local service could not be reached.');
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', cancel);
  }
}

export interface FormulaResult { formula: string; explanation: string; result: string | null; sample_rows: number }

export const isFormulaResult: Guard<FormulaResult> = (value): value is FormulaResult =>
  isObject(value) && typeof value.formula === 'string' && typeof value.explanation === 'string' &&
  (value.result === null || typeof value.result === 'string') && typeof value.sample_rows === 'number';
