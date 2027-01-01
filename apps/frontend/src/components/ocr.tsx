/** Text from pictures and scanned PDFs. Files are chosen in operating system dialogs; the page never sees paths. */
import { useEffect, useRef, useState, type PointerEvent } from 'react';

import {
  ApiError, apiGet, apiPost, isJob, isOcrRun, isOcrSave, isOcrState, isOcrText, isPdfLook, isPdfPick, type Job,
  type OcrState, type PageRegion, type PdfLook,
} from '../lib/api';
import { Icon } from './icons';

export const OCR_ERRORS: Record<string, string> = {
  ocr_disabled: 'Reading text cannot take your files in this build.',
  ocr_unavailable: 'The text recognition program is not installed in a protected folder on this computer.',
  language_unavailable: 'The data for that language is missing or has been changed.',
  ocr_failed: 'The text could not be read from this file.',
  unsupported_image: 'Only PNG and JPEG pictures and PDF files can be read.',
  image_too_large: 'The picture or file is too large.',
  input_too_large: 'The picture or file is too large.',
  input_unreadable: 'The file could not be read.',
  result_gone: 'The text is no longer held. Read the file again.',
  not_a_test_fixture: 'Development test mode takes only its own test files. Nothing was read or saved.',
  damaged_pdf: 'This file is damaged and could not be read.',
  encrypted: 'This file is password protected. It was not changed.',
  too_many_pages: 'The file has more pages than can be read at once.',
  invalid_pages: 'The page list does not match this file. Write it like 1-3, 5.',
  invalid_region: 'The marked part is too small. Mark a larger part.',
  target_exists: 'A file with that name already exists. Nothing was replaced.',
  file_changed: 'The file changed after you chose it. Choose it again.',
  save_failed: 'The file could not be saved.',
};

const LANGUAGE_NAMES: Record<string, string> = { eng: 'English', hin: 'Hindi', 'hin+eng': 'Hindi and English' };
const DIALOG_MS = 30 * 60 * 1000;
const isPdfName = (name: string) => name.toLowerCase().endsWith('.pdf');

function problemText(error: unknown): string {
  if (error instanceof ApiError) return OCR_ERRORS[error.reason ?? ''] ?? error.message;
  return 'The request failed.';
}

interface Chosen {
  id: string;
  name: string;
}

// A PDF handed over from PDF Studio, taken once by the page that opens next.
let handed: Chosen | null = null;
export function handToOcr(document: Chosen) { handed = document; }

const MAX_FILES = 20;
const percent = (part: number) => Math.round(part * 100);

/** The picture of the page, on which a part can be marked by dragging. The number fields do the same by keyboard. */
function Marker({ picture, alt, region, onRegion }: {
  picture: string; alt: string; region: PageRegion | null; onRegion: (region: PageRegion | null) => void;
}) {
  const [from, setFrom] = useState<{ x: number; y: number } | null>(null);
  const at = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const inside = (value: number) => Math.min(1, Math.max(0, value));
    return { x: inside((event.clientX - box.left) / box.width), y: inside((event.clientY - box.top) / box.height) };
  };
  const drag = (event: PointerEvent<HTMLDivElement>) => {
    if (!from) return;
    const to = at(event);
    const next = { left: Math.min(from.x, to.x), top: Math.min(from.y, to.y), width: Math.abs(to.x - from.x),
      height: Math.abs(to.y - from.y) };
    // A click without a drag clears the mark.
    onRegion(next.width >= 0.01 && next.height >= 0.01 ? next : null);
  };
  return (
    <div className="canvas">
      <div className="relative inline-block touch-none select-none" onPointerDown={(event) => setFrom(at(event))}
        onPointerMove={drag} onPointerUp={(event) => { drag(event); setFrom(null); }} onPointerLeave={() => setFrom(null)}>
        <img src={`data:image/png;base64,${picture}`} alt={alt} draggable={false} />
        {region && <div aria-hidden="true" className="absolute border-2 border-accent bg-accent/15" style={{
          left: `${region.left * 100}%`, top: `${region.top * 100}%`,
          width: `${region.width * 100}%`, height: `${region.height * 100}%`,
        }} />}
      </div>
    </div>
  );
}

const WHOLE: PageRegion = { left: 0, top: 0, width: 1, height: 1 };

function RegionFields({ region, disabled, onRegion }: {
  region: PageRegion | null; disabled: boolean; onRegion: (region: PageRegion | null) => void;
}) {
  const fields = [['left', 'From left'], ['top', 'From top'], ['width', 'Width'], ['height', 'Height']] as const;
  const change = (name: keyof PageRegion, value: number) => {
    const next = { ...(region ?? WHOLE), [name]: Math.min(100, Math.max(0, value || 0)) / 100 };
    next.left = Math.min(next.left, 0.99);
    next.top = Math.min(next.top, 0.99);
    next.width = Math.min(Math.max(next.width, 0.01), 1 - next.left);
    next.height = Math.min(Math.max(next.height, 0.01), 1 - next.top);
    onRegion(next);
  };
  return (
    <fieldset className="space-y-1" disabled={disabled}>
      <legend className="font-semibold">Part of the page to read</legend>
      <p className="status-note">Drag over the picture, or write percentages. Leave it unmarked to read the whole page.</p>
      <div className="flex flex-wrap items-end gap-2">
        {fields.map(([name, label]) => (
          <label key={name} className="status-note block">
            <span className="block">{label} %</span>
            <input className="field w-20" type="number" min={0} max={100} value={percent((region ?? WHOLE)[name])}
              onChange={(event) => change(name, Number(event.target.value))} />
          </label>
        ))}
        {region && <button type="button" className="button-quiet" onClick={() => onRegion(null)}>Read the whole page</button>}
      </div>
    </fieldset>
  );
}

function Preview({ document, region, onRegion }: {
  document: Chosen; region: PageRegion | null; onRegion: (region: PageRegion | null) => void;
}) {
  const [attempt, retry] = useState(0);
  const [page, setPage] = useState(1);
  const [look, setLook] = useState<PdfLook | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiPost('/api/v1/ocr/look/', isPdfLook, { body: { document: document.id, page }, signal: controller.signal,
      timeoutMs: 60_000 })
      .then(({ data }) => { if (!controller.signal.aborted) setLook(data); })
      .catch((error: unknown) => { if (!controller.signal.aborted) setProblem(problemText(error)); });
    return () => controller.abort();
  }, [document.id, page, attempt]);

  if (problem) return <div className="space-y-2">
    <p role="alert" className="status-note">{problem}</p>
    <button type="button" className="button-quiet" onClick={()=>{
      setProblem(null); setLook(null); retry(n=>n+1);
    }}>Retry preview</button>
  </div>;
  if (!look?.png || (look.page ?? 1) !== page) return <p className="status-note">Preparing the preview</p>;
  return (
    <div className="space-y-2">
      <Marker picture={look.png} alt={`Preview of ${document.name}, page ${look.page ?? 1}`} region={region} onRegion={onRegion} />
      {look.pages > 1 && (
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="button-quiet" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous page
          </button>
          <span className="status-note">Page {page} of {look.pages}</span>
          <form className="flex gap-1" onSubmit={e=>{
            e.preventDefault();
            const target = Number(new FormData(e.currentTarget).get('page'));
            if (Number.isInteger(target) && target>=1 && target<=look.pages) setPage(target);
          }}>
            <input type="number" name="page" aria-label="Scan page" min={1} max={look.pages}
              defaultValue={page} required className="field w-20"/>
            <button className="button-quiet" type="submit">Go</button>
          </form>
          <button type="button" className="button-quiet" disabled={page >= look.pages} onClick={() => setPage(page + 1)}>
            Next page
          </button>
        </div>
      )}
    </div>
  );
}

export const PREVIEW_ROWS = 50;

/** The rows and columns as an Excel export would receive them. */
function TablePreview({ text }: { text: string }) {
  const rows = text.split('\n').filter(Boolean).map((line) => line.split('\t'));
  return (
    <div className="panel max-h-56 overflow-auto" tabIndex={0} role="region" aria-label="Table preview">
      <table className="data-table">
        <caption>Table preview{rows.length > PREVIEW_ROWS && `: first ${PREVIEW_ROWS} of ${rows.length} rows`}</caption>
        <tbody>
          {rows.slice(0, PREVIEW_ROWS).map((cells, row) => (
            <tr key={row}>{cells.map((cell, column) => <td key={column}>{cell}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface Outcome {
  text: string;
  pages: number;
  truncated: boolean;
  confidence: number | null;
  doubtful: string[];
}

const pause = (milliseconds: number) => new Promise((resolve) => { setTimeout(resolve, milliseconds); });

/** What is said after reading: how much, how surely, and what could not be read. */
export function summary(done: Outcome[], failed: string[], searchable: boolean): string {
  const text = done.map((item) => item.text).join('');
  const pages = done.reduce((sum, item) => sum + item.pages, 0);
  const parts = [];
  if (done.length && !text) parts.push('No text was found.');
  else if (done.length) {
    const letters = done.reduce((sum, item) => sum + (item.confidence === null ? 0 : item.text.length), 0);
    const sure = letters ? Math.round(done.reduce((sum, item) => sum + (item.confidence ?? 0) * item.text.length, 0) / letters) : null;
    const files = done.length > 1 ? ` from ${done.length} files` : '';
    parts.push(`Read ${pages === 1 ? '1 page' : `${pages} pages`}${files}.`);
    if (sure !== null) parts.push(`Certainty: ${sure}%.`);
    parts.push('Check the text before using it.');
    if (done.some((item) => item.truncated)) parts.push('It was too long and has been cut short.');
  }
  if (searchable && done.length) parts.push('The searchable PDF was saved.');
  return [...parts, ...failed].join(' ');
}

function Reader({ languages }: { languages: string[] }) {
  const [language, setLanguage] = useState(languages[languages.length - 1] ?? 'eng');
  const [columns, setColumns] = useState(false);
  const [original, setOriginal] = useState('');
  const [pages, setPages] = useState('');
  const [files, setFiles] = useState<Chosen[]>(() => (handed ? [handed] : []));
  const [region, setRegion] = useState<PageRegion | null>(null);
  const [doubtful, setDoubtful] = useState<string[]>([]);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [at, setAt] = useState(0);
  const [text, setText] = useState<string | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [running, setRunning] = useState(false);
  const gone = useRef<AbortController | null>(null);
  const stopped = useRef(false);
  const file = files.length === 1 ? files[0] : undefined;

  useEffect(() => {
    handed = null;
    const controller = new AbortController();
    gone.current = controller;
    return () => controller.abort();
  }, []);

  /** Waits for one job. A failed request is tried again; a failed job is an answer. */
  const finish = async (id: string, signal: AbortSignal): Promise<Outcome | string> => {
    for (;;) {
      try {
        const { data } = await apiGet(`/api/v1/jobs/${id}/`, isJob, { signal });
        setJob(data);
        if (data.state === 'succeeded') {
          const { data: result } = await apiGet(`/api/v1/ocr/result/${id}/`, isOcrText, { signal });
          return { ...result, confidence: result.confidence ?? null, doubtful: result.doubtful ?? [] };
        }
        if (data.state === 'failed') return OCR_ERRORS[data.error_code] ?? 'The text could not be read.';
        if (data.state === 'cancelled') { stopped.current = true; return 'Cancelled.'; }
      } catch (error) {
        if (signal.aborted) return 'Cancelled.';
        if (error instanceof ApiError && error.reason === 'result_gone') return problemText(error);
        setMessage(problemText(error));
      }
      await pause(500);
    }
  };

  const act = async (task: () => Promise<void>) => {
    setBusy(true);
    setMessage('');
    try {
      await task();
    } catch (error) {
      setMessage(problemText(error));
    } finally {
      setBusy(false);
    }
  };

  const choose = (kind: 'image' | 'pdf', more = false) => act(async () => {
    const { data } = await apiPost('/api/v1/ocr/pick/', isPdfPick, { body: { kind }, timeoutMs: DIALOG_MS });
    const document = data.document;
    if (!document) return;
    setFiles((current) => (more ? [...current, document].slice(0, MAX_FILES) : [document]));
    setPages('');
    setRegion(null);
    setText(null);
    setJob(null);
  });

  const read = (searchable = false) => act(async () => {
    const signal = gone.current?.signal;
    if (!signal || !files.length) return;
    setText(null);
    setDoubtful([]);
    stopped.current = false;
    const done: Outcome[] = [];
    const names: string[] = [];
    const failed: string[] = [];
    setRunning(true);
    try {
      for (const [index, item] of files.entries()) {
        setAt(index);
        setJob(null);
        const { data } = await apiPost('/api/v1/ocr/run/', isOcrRun, {
          body: { document: item.id, language, columns,
            ...(pages.trim() && file && isPdfName(file.name) ? { pages: pages.trim() } : {}),
            ...(region && file ? { region } : {}), ...(searchable ? { searchable } : {}) },
          ...(searchable ? { timeoutMs: DIALOG_MS } : {}),
        });
        if (data.job_id === null) return;
        setJobId(data.job_id);
        const outcome = await finish(data.job_id, signal);
        if (signal.aborted) return;
        if (typeof outcome === 'string') failed.push(files.length > 1 ? `${item.name}: ${outcome}` : outcome);
        else { done.push(outcome); names.push(item.name); }
        if (stopped.current) break;
      }
    } finally {
      setJobId(null);
      setRunning(false);
    }
    if (done.length) {
      const joined = files.length > 1
        ? done.map((item, index) => `--- ${names[index] ?? ''} ---\n${item.text}`).join('\n\n').slice(0, 200_000)
        : done[0]?.text ?? '';
      setText(joined);
      setOriginal(joined);
      setDoubtful([...new Set(done.flatMap((item) => item.doubtful))].slice(0, 30));
    }
    setMessage(summary(done, failed, searchable));
  });

  const save = (format: 'docx' | 'xlsx' | 'txt') => act(async () => {
    const { data } = await apiPost('/api/v1/ocr/save/', isOcrSave, {
      body: { format, text: text ?? '' }, timeoutMs: DIALOG_MS,
    });
    if (data.saved) setMessage(`Saved ${data.name}.`);
  });

  const copy = () => act(async () => {
    await navigator.clipboard.writeText(text ?? '');
    setMessage('Copied.');
  });

  return (
    <div className="panel studio-split p-4">
      <div className="min-w-0 space-y-3">
        <label className="block">
          <span className="font-semibold">Language of the text</span>
          <select className="field mt-1" value={language} disabled={running || busy} onChange={(event) => setLanguage(event.target.value)}>
            {languages.map((code) => <option key={code} value={code}>{LANGUAGE_NAMES[code] ?? code}</option>)}
          </select>
          <span className="status-note">Printed text only; handwriting is not supported. Small or blurred pictures read badly, Hindi most of all.</span>
        </label>
        <label className="flex gap-2">
          <input type="checkbox" disabled={running || busy} checked={columns} onChange={(event) => setColumns(event.target.checked)} />
          <span>Keep rows and columns apart (for Excel). Columns are guessed from spacing, so check them.</span>
        </label>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="button-quiet" disabled={busy || running} onClick={() => void choose('image')}>
            Choose a picture
          </button>
          <button type="button" className="button-quiet" disabled={busy || running} onClick={() => void choose('pdf')}>
            Choose a scanned PDF
          </button>
          {files.length > 0 && files.length < MAX_FILES && (
            <>
              <button type="button" className="button-quiet" disabled={busy || running} onClick={() => void choose('image', true)}>
                Add another picture
              </button>
              <button type="button" className="button-quiet" disabled={busy || running} onClick={() => void choose('pdf', true)}>
                Add another PDF
              </button>
            </>
          )}
        </div>
        {files.length > 1 && (
          <ul className="space-y-1.5" aria-label="Files to read">
            {files.map((item, index) => (
              <li key={item.id} className="file-row">
                <Icon name="file" className="size-4 shrink-0 text-muted" />
                <span className="min-w-0 grow break-all">{item.name}</span>
                <button type="button" className="button-quiet" disabled={busy || running} aria-label={`Remove ${item.name}`}
                  onClick={() => setFiles((current) => current.filter((_, place) => place !== index))}>Remove</button>
              </li>
            ))}
          </ul>
        )}
        {files.length > 0 && (
          <>
            {file && <>
              <p className="font-semibold break-all">{file.name}</p>
              <Preview key={file.id} document={file} region={region} onRegion={(next) => { if (!running) setRegion(next); }} />
              <RegionFields region={region} disabled={busy || running} onRegion={setRegion} />
            </>}
            {file && isPdfName(file.name) && (
              <label className="block">
                <span className="font-semibold">Pages to read</span>
                <input className="field mt-1" value={pages} disabled={running || busy} maxLength={500} placeholder="All pages. Or write 1-3, 5"
                  onChange={(event) => setPages(event.target.value)} />
              </label>
            )}
            <div className="flex flex-wrap gap-2">
              <button type="button" className="button" disabled={busy || running} onClick={() => void read()}>
                Read text
              </button>
              {file && (
                <button type="button" className="button-quiet" disabled={busy || running} onClick={() => void read(true)}
                  title="Keeps the pages as they look and adds text that can be searched and copied">
                  Save as searchable PDF
                </button>
              )}
              {running && jobId && (
                <button type="button" className="button-quiet"
                  onClick={() => {
                    stopped.current = true;
                    apiPost(`/api/v1/jobs/${jobId}/cancel/`, isJob).catch((error: unknown) => setMessage(problemText(error)));
                  }}>
                  Cancel
                </button>
              )}
            </div>
          </>
        )}
      </div>

      <div className="min-w-0 space-y-3">
        {text === null ? (
          <div className="drop-zone min-h-64 justify-center">
            <Icon name="text" className="size-8 text-muted" />
            <p className="max-w-prose text-muted">The text appears here, ready to correct before you save it.</p>
          </div>
        ) : (
          <>
            <label className="block">
              <span className="font-semibold">Recognised text</span>
              <textarea className="field mt-1 min-h-64 w-full" value={text} readOnly={busy} maxLength={200_000}
                onChange={(event) => { setText(event.target.value); setMessage('Edited text. Save to keep your changes.'); }} />
              {columns && <span className="status-note">A tab starts a new column.</span>}
            </label>
            {doubtful.length > 0 && (
              <p className="status-note"><strong>Check these words first:</strong> {doubtful.join(', ')}</p>
            )}
            {text !== original && (
              <button type="button" className="button-quiet" disabled={busy} onClick={() => {
                setText(original);
                setMessage('Original recognised text restored.');
              }}>Restore recognised text</button>
            )}
            {columns && text && <TablePreview text={text} />}
            <div className="flex flex-wrap gap-2">
              <button type="button" className="button-quiet" disabled={busy || !text} onClick={() => void copy()}>
                Copy text
              </button>
              <button type="button" className="button-quiet" disabled={busy || !text} onClick={() => void save('docx')}>
                Save as Word
              </button>
              <button type="button" className="button-quiet" disabled={busy || !text} onClick={() => void save('xlsx')}>
                Save as Excel
              </button>
              <button type="button" className="button-quiet" disabled={busy || !text} onClick={() => void save('txt')}>
                Save as text file
              </button>
            </div>
          </>
        )}
        {running && <progress className="job-progress" max={100} value={job?.progress ?? 0} aria-label="Progress" />}
        <p role="status" className="status-note">
          {running ? `Reading${files.length > 1 ? ` file ${at + 1} of ${files.length}` : ''}${job ? `: ${job.progress}%` : ''}` : message}
        </p>
      </div>
    </div>
  );
}

export function OcrTool() {
  const [state, setState] = useState<OcrState | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    apiGet('/api/v1/ocr/', isOcrState, { signal: controller.signal, timeoutMs: 90_000 })
      .then(({ data }) => setState(data))
      .catch((error: unknown) => { if (!controller.signal.aborted) setProblem(problemText(error)); });
    return () => controller.abort();
  }, []);

  if (problem) return <p className="status-note">Text recognition could not be reached. {problem}</p>;
  if (state === null) return <p className="status-note">Checking the protected area for text recognition</p>;
  if (!state.enabled) {
    return (
      <div className="empty-state">
        <p className="font-semibold">Reading text from pictures is switched off</p>
        <p className="mt-1 max-w-prose text-muted">
          A picture or PDF from someone else could attack the program that reads it, so it is only read inside a
          protected area. That area did not pass its check on this computer, so your files are not accepted. Restart the
          application; if this message stays, install it again.
        </p>
      </div>
    );
  }
  if (state.languages.length === 0) {
    return <p className="status-note">{OCR_ERRORS.ocr_unavailable}</p>;
  }
  return (
    <>
      {state.test_only && (
        <p role="note" className="status-note mb-2 font-semibold">
          Development test mode: only the generated test files are accepted. This is not a released feature.
        </p>
      )}
      <Reader languages={state.languages} />
    </>
  );
}
