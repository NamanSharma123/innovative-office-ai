/** PDF tools. Files are chosen in operating system dialogs; the page holds names and opaque IDs only. */
import { useEffect, useState, type ReactNode } from 'react';

import {
  ApiError, apiGet, apiPost, isJob, isPdfLook, isPdfPick, isPdfRun, isPdfState, isPrinting, type Job, type PdfLook,
} from '../lib/api';
import { computer } from '../lib/device';
import { formatSize } from '../lib/format';
import { mac } from '../lib/macDrafts';
import { convertToPdf } from '../lib/macLive';
import { Icon, type IconName } from './icons';
import { handToOcr } from './ocr';

type Operation = 'merge' | 'pages' | 'delete' | 'rotate' | 'split' | 'images' | 'text' | 'from_images' | 'to_images'
  | 'compress' | 'watermark' | 'number' | 'note' | 'highlight' | 'protect' | 'unprotect';

interface Task {
  id: Operation;
  name: string;
  help: string;
  action: string;
  icon: IconName;
}

const OPERATIONS: readonly [Task, ...Task[]] = [
  { id: 'merge', icon: 'merge', name: 'Merge PDF files', help: 'Joins two or more files in the order listed.', action: 'Merge' },
  { id: 'pages', icon: 'pages', name: 'Extract or reorder pages', help: 'Makes a new file with the pages you list, in that order.',
    action: 'Save pages' },
  { id: 'delete', icon: 'close', name: 'Delete pages', help: 'Makes a new file without the pages you list.',
    action: 'Save without them' },
  { id: 'rotate', icon: 'rotate', name: 'Rotate pages', help: 'Turns the listed pages, or every page if the list is empty.',
    action: 'Rotate' },
  { id: 'split', icon: 'split', name: 'Split', help: 'Cuts the file into parts, saved together in one ZIP file.', action: 'Split' },
  { id: 'images', icon: 'image', name: 'Extract pictures', help: 'Saves the pictures inside the file in one ZIP file.',
    action: 'Extract pictures' },
  { id: 'text', icon: 'text', name: 'Extract text', help: 'Saves the text as a text file. Scanned pages hold no text.',
    action: 'Extract text' },
  { id: 'from_images', icon: 'pdf', name: 'Pictures to PDF', help: 'One page for each PNG or JPEG, in the order listed.',
    action: 'Make PDF' },
  { id: 'to_images', icon: 'image', name: 'Pages to pictures', help: 'Saves each page as a PNG picture, in one ZIP file.',
    action: 'Make pictures' },
  { id: 'compress', icon: 'compress', name: 'Compress', help: 'Saves a smaller copy if one can be made. The result is measured.',
    action: 'Compress' },
  { id: 'watermark', icon: 'draw', name: 'Watermark', help: 'Writes pale words across every page.', action: 'Add watermark' },
  { id: 'number', icon: 'pages', name: 'Page numbers', help: 'Prints a number at the bottom of every page.',
    action: 'Add numbers' },
  { id: 'note', icon: 'chat', name: 'Add a note', help: 'Puts a note in the corner of one page. Other PDF readers show it too.',
    action: 'Add note' },
  { id: 'highlight', icon: 'draw', name: 'Highlight words', help: 'Marks every place the words are found.',
    action: 'Highlight' },
  { id: 'protect', icon: 'lock', name: 'Add a password', help: 'Makes a copy that opens only with the password (AES-256).',
    action: 'Protect' },
  { id: 'unprotect', icon: 'lock', name: 'Remove a password',
    help: 'Makes a copy without a password. You need the file\'s password; it is not guessed or bypassed.', action: 'Remove password' },
];

// The same change can be made to several files; their results come in one ZIP file.
const BATCH: Operation[] = ['rotate', 'compress', 'text', 'watermark', 'number', 'protect', 'unprotect'];
const takesMany = (operation: Operation) => ['merge', 'from_images', ...BATCH].includes(operation);
const WORDS: Partial<Record<Operation, { label: string; max: number }>> = {
  watermark: { label: 'Words to write', max: 100 },
  highlight: { label: 'Words to highlight', max: 100 },
  note: { label: 'Note', max: 2000 },
};
const MIN_PASSWORD = 8;

export const PDF_ERRORS: Record<string, string> = {
  pdf_disabled: 'PDF tools cannot take your files in this build.',
  encrypted: 'This file is password protected. Use Remove a password first. It was not changed.',
  wrong_password: 'That is not the password of this file. Nothing was saved.',
  owner_password_needed: 'This password opens the file, but its owner did not allow changes. The owner password is needed.',
  not_protected: 'This file has no password.',
  invalid_password: 'Use a password of at least 8 characters.',
  words_not_found: 'The words were not found. Scanned pages hold a picture, not text.',
  text_unsupported: 'These words cannot be drawn as a watermark. Try fewer words.',
  invalid_text: 'Type some words first.',
  nothing_left: 'That would delete every page. Nothing was saved.',
  content_unavailable: 'The task was interrupted. Start it again.',
  not_a_pdf: 'This file is not a PDF.',
  damaged_pdf: 'This file is damaged and could not be read.',
  invalid_pages: 'The page list does not match this file. Write it like 1-3, 5.',
  too_many_pages: 'The file has more pages than can be processed.',
  input_too_large: 'The file is too large.',
  input_unreadable: 'The file could not be read.',
  output_too_large: 'The result would be too large.',
  image_too_large: 'The picture is too large.',
  unsupported_image: 'Only PNG and JPEG pictures can be used.',
  no_text: 'No text was found. The pages may be scanned pictures.',
  invalid_query: 'Type the words to find (up to 100 characters).',
  no_images: 'No pictures were found in this file.',
  image_not_extractable: 'A picture in this file could not be extracted.',
  not_smaller: 'No smaller copy could be made, so nothing was saved.',
  target_exists: 'A file with that name already exists. Nothing was replaced.',
  unsupported_type: 'This type of file cannot be used here.',
  network_or_device_path: 'Choose a file on this computer, not on a network.',
  file_changed: 'The file changed after you chose it. Choose it again.',
  not_a_test_fixture: 'Development test mode takes only its own test files. Nothing was read or saved.',
};

export function pdfProblem(error: unknown): string {
  if (error instanceof ApiError) return PDF_ERRORS[error.reason ?? ''] ?? error.message;
  return 'The request failed.';
}

interface Chosen {
  id: string;
  name: string;
}

// A dialog stays open for as long as the user needs.
const DIALOG_MS = 30 * 60 * 1000;
const FINISHED = ['succeeded', 'failed', 'cancelled'];
// Tasks that save a PDF: the saved file can be read here without choosing it again.
const PDF_RESULTS: Operation[] = ['merge', 'pages', 'delete', 'rotate', 'from_images', 'compress', 'watermark',
  'number', 'note', 'highlight', 'unprotect'];

/** Office files can be converted when this Mac's own editor saved them; files from elsewhere are not opened. */
function OfficeToPdf() {
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const convert = async (kind: 'writer' | 'sheets' | 'slides') => {
    setBusy(true);
    setMessage('Converting. The first one takes a few seconds.');
    setMessage(await convertToPdf(kind));
    setBusy(false);
  };
  return (
    <section className="panel mt-3 space-y-2 p-4" aria-label="Office to PDF">
      <p className="section-title">Office to PDF</p>
      <p className="status-note">For files saved by this application's Writer, Sheets or Slides on this {computer} and not changed since.</p>
      <div className="flex flex-wrap gap-2">
        {([['writer', 'Word document'], ['sheets', 'Excel workbook'], ['slides', 'PowerPoint presentation']] as const)
          .map(([kind, name]) => (
            <button key={kind} type="button" className="button-quiet" disabled={busy} onClick={() => void convert(kind)}>
              <Icon name={kind} className="size-4" />{name}
            </button>
          ))}
      </div>
      <p role="status" className="status-note">{message}</p>
    </section>
  );
}

export function resultText(job: Job, operation?: Operation): string {
  if (job.state === 'cancelled') return 'Cancelled. Nothing was saved.';
  if (job.state === 'failed') return PDF_ERRORS[job.error_code] ?? 'It could not be done. Nothing was saved.';
  const { pages, files, input_bytes: before, output_bytes: after } = job.measures ?? {};
  const parts = ['Saved.'];
  if (pages) parts.push(`Pages: ${pages}.`);
  if (files && files > 1) parts.push(`Files in the ZIP: ${files}.`);
  if (before && after) parts.push(`Size: ${formatSize(before)} before, ${formatSize(after)} after.`);
  if (operation === 'compress' && before && after) {
    const saved = Math.round(((before - after) / before) * 100);
    parts.push(saved > 0 ? `Smaller by ${saved}%.` : 'Not smaller: this file cannot be made smaller this way.');
  }
  return parts.join(' ');
}

const ZOOMS = [600, 900, 1300, 1800];   // the longer side of the page picture, in pixels
const THUMBNAILS = 6; // Bound preview work and memory to the current group of pages.

function Thumbnails({ document, pages, current, onPick }: {
  document: Chosen; pages: number; current: number; onPick: (page: number) => void;
}) {
  const first = current - ((current - 1) % THUMBNAILS);
  const last = Math.min(first + THUMBNAILS - 1, pages);
  const [pictures, setPictures] = useState<Record<number, string>>({});
  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      // One at a time: the protected reader answers one request at a time anyway.
      for (let page = first; page <= last && !controller.signal.aborted; page += 1) {
        try {
          const { data } = await apiPost('/api/v1/pdf/look/', isPdfLook, {
            body: { document: document.id, page, side: 140 }, signal: controller.signal, timeoutMs: 60_000,
          });
          if (data.png && !controller.signal.aborted) setPictures((now) => ({ ...now, [page]: data.png as string }));
        } catch {
          return;
        }
      }
    };
    void load();
    return () => controller.abort();
  }, [document.id, first, last]);
  return (
    <ol className="flex max-h-[34rem] w-28 shrink-0 flex-col gap-2 overflow-y-auto" aria-label="Pages">
      {Array.from({ length: last - first + 1 }, (_, index) => index + first).map((page) => (
        <li key={page}>
          <button type="button" className="button-quiet w-full flex-col gap-1 p-1" aria-current={page === current ? 'page' : undefined}
            aria-label={`Go to page ${page}`} data-selected={page === current} onClick={() => onPick(page)}>
            {pictures[page]
              ? <img src={`data:image/png;base64,${pictures[page]}`} alt="" className="mx-auto max-h-32 max-w-full" />
              : <span className="status-note">…</span>}
            <span className="status-note block">{page}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

function Preview({ document, onPage, actions }: {
  document: Chosen; onPage?: (page: number) => void; actions?: ReactNode;
}) {
  const [attempt, retry] = useState(0);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [look, setLook] = useState<PdfLook | null>(null);
  const [info, setInfo] = useState<PdfLook | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [found, setFound] = useState<PdfLook | null>(null);
  const [searchProblem, setSearchProblem] = useState('');
  const [searching, setSearching] = useState(false);

  useEffect(() => { onPage?.(page); }, [onPage, page]);

  useEffect(() => {
    const controller = new AbortController();
    apiPost('/api/v1/pdf/look/', isPdfLook, { body: { document: document.id }, signal: controller.signal,
      timeoutMs: 60_000 })
      .then(({ data }) => setInfo(data))
      .catch((error: unknown) => { if (!controller.signal.aborted) setProblem(pdfProblem(error)); });
    return () => controller.abort();
  }, [document.id, attempt]);

  useEffect(() => {
    const controller = new AbortController();
    apiPost('/api/v1/pdf/look/', isPdfLook, { body: { document: document.id, page, side: ZOOMS[zoom] ?? 900 },
      signal: controller.signal, timeoutMs: 60_000 })
      .then(({ data }) => { if (!controller.signal.aborted) setLook(data); })
      .catch((error: unknown) => { if (!controller.signal.aborted) setProblem(pdfProblem(error)); });
    return () => controller.abort();
  }, [document.id, page, zoom, attempt]);

  const search = async () => {
    if (!query.trim() || searching) return;
    setSearchProblem('');
    setSearching(true);
    try {
      const { data } = await apiPost('/api/v1/pdf/look/', isPdfLook, {
        body: { document: document.id, query: query.trim() }, timeoutMs: 120_000,
      });
      setFound(data);
      if (data.matches?.[0]) setPage(data.matches[0].page);
    } catch (error) {
      setSearchProblem(pdfProblem(error));
    } finally {
      setSearching(false);
    }
  };

  if (problem) return <div className="space-y-2">
    <p role="alert" className="status-note">{problem}</p>
    <button type="button" className="button-quiet" onClick={()=>{
      setProblem(null); setLook(null); retry(n=>n+1);
    }}>Retry preview</button>
  </div>;
  const pages = info?.pages ?? look?.pages;
  return (
    <div className="space-y-2">
      <p className="status-note">
        {pages ? `${pages} ${pages === 1 ? 'page' : 'pages'}` : 'Reading the file'}
        {info?.bytes !== undefined && `, ${formatSize(info.bytes)}`}
        {Object.entries(info?.metadata ?? {}).map(([key, value]) => `. ${key}: ${value}`)}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="button-quiet" disabled={zoom <= 0} onClick={() => setZoom(zoom - 1)}>
          Zoom out
        </button>
        <span className="status-note">{`Zoom ${Math.round(((ZOOMS[zoom] ?? 900) / 900) * 100)}%`}</span>
        <button type="button" className="button-quiet" disabled={zoom >= ZOOMS.length - 1}
          onClick={() => setZoom(zoom + 1)}>Zoom in</button>
        {actions}
        <form className="flex items-center gap-2" onSubmit={(event) => { event.preventDefault(); void search(); }}>
          <input type="search" className="field" value={query} readOnly={searching} maxLength={100} aria-label="Find words in this file"
            placeholder="Find words" onChange={(event) => {setQuery(event.target.value); setFound(null); setSearchProblem('');}} />
          <button type="submit" className="button-quiet" disabled={searching || !query.trim()}>Find</button>
        </form>
      </div>
      {searchProblem && <p role="alert">{searchProblem}</p>}
      {found && (
        <p role="status" className="status-note">
          {found.total
            ? `Found ${found.total} ${found.total === 1 ? 'time' : 'times'} on page${(found.matches?.length ?? 0) === 1 ? '' : 's'} `
            : 'Not found. Scanned pages hold a picture, not text; use Document OCR for those.'}
          {found.matches?.map((hit, index) => (
            <span key={hit.page}>
              {index > 0 && ', '}
              <button type="button" className="button-quiet px-1 py-0" onClick={() => setPage(hit.page)}>
                {hit.page}
              </button>
            </span>
          ))}
        </p>
      )}
      <div className="flex gap-3" onKeyDown={e=>{
        if (e.target instanceof HTMLInputElement || !pages || e.altKey || e.metaKey || e.ctrlKey) return;
        const next = e.key==='PageDown' ? Math.min(page+1,pages) : e.key==='PageUp' ? Math.max(1,page-1) :
          e.key==='Home' ? 1 : e.key==='End' ? pages : null;
        if (next!==null) {e.preventDefault();setPage(next);}
      }}>
        {pages !== undefined && pages > 1 && <Thumbnails key={Math.floor((page-1)/THUMBNAILS)} document={document} pages={pages} current={page} onPick={setPage} />}
        <div className="min-w-0 flex-1">
          {look?.page===page && look.png && (
            <div className="canvas overflow-auto" tabIndex={0} role="region" aria-label="PDF preview">
              <img src={`data:image/png;base64,${look.png}`} alt={`Page ${look.page} of ${document.name}`} />
            </div>
          )}
        </div>
      </div>
      {pages !== undefined && pages > 1 && (
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="button-quiet" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous page
          </button>
          <span className="status-note" aria-live="polite">Page {page} of {pages}</span>
          {pages > THUMBNAILS && <form className="flex items-center gap-1" onSubmit={event=>{
            event.preventDefault();
            const target = Number(new FormData(event.currentTarget).get('page'));
            if (Number.isInteger(target) && target >= 1 && target <= pages) setPage(target);
          }}>
            <input key={page} className="field w-20" aria-label="Page number" type="number" name="page"
              min={1} max={pages} defaultValue={page} required />
            <button className="button-quiet" type="submit">Go</button>
          </form>}
          <button type="button" className="button-quiet" disabled={page >= pages} onClick={() => setPage(page + 1)}>
            Next page
          </button>
        </div>
      )}
    </div>
  );
}

function Workbench() {
  const [operation, setOperation] = useState<Operation>('merge');
  const [files, setFiles] = useState<Chosen[]>([]);
  const [pages, setPages] = useState('');
  const [angle, setAngle] = useState(90);
  const [every, setEvery] = useState(1);
  const [smaller, setSmaller] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [dragged, setDragged] = useState<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const [result, setResult] = useState<Chosen | null>(null);
  const [words, setWords] = useState('');
  const [password, setPassword] = useState('');
  const [again, setAgain] = useState('');
  const [start, setStart] = useState(1);
  const [shown, setShown] = useState(1);   // the page in the preview: a note goes there

  const chosen = OPERATIONS.find((item) => item.id === operation) ?? OPERATIONS[0];
  const many = takesMany(operation);
  const wording = WORDS[operation];
  const secret = operation === 'protect' || operation === 'unprotect';
  const secretReady = !secret || (operation === 'protect' ? password.length >= MIN_PASSWORD && password === again : password !== '');
  const kind = operation === 'from_images' ? 'image' : 'pdf';
  const enough = files.length >= (operation === 'merge' ? 2 : 1) && (!['pages', 'delete'].includes(operation) || pages.trim() !== '')
    && (!wording || words.trim() !== '') && secretReady;
  const running = jobId !== null && (job === null || !FINISHED.includes(job.state));

  useEffect(() => {
    if (jobId === null) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const poll = async () => {
      try {
        const { data } = await apiGet(`/api/v1/jobs/${jobId}/`, isJob, { signal: controller.signal });
        setJob(data);
        if (FINISHED.includes(data.state)) return;
      } catch (error) {
        if (controller.signal.aborted) return;
        setMessage(pdfProblem(error));
      }
      timer = setTimeout(() => void poll(), 500);
    };
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [jobId]);

  const act = async (task: () => Promise<void>) => {
    setBusy(true);
    setMessage(null);
    try {
      await task();
    } catch (error) {
      setMessage(pdfProblem(error));
    } finally {
      setBusy(false);
    }
  };

  const add = () => act(async () => {
    const { data } = await apiPost('/api/v1/pdf/pick/', isPdfPick, { body: { kind }, timeoutMs: DIALOG_MS });
    const document = data.document;
    if (document) setFiles((current) => (many ? [...current, document] : [document]));
  });

  const showResult = () => act(async () => {
    const { data } = await apiPost('/api/v1/pdf/result/', isPdfPick, { body: { job_id: jobId ?? undefined } });
    if (data.document) setResult(data.document);
  });

  const run = () => act(async () => {
    setJob(null);
    setJobId(null);
    setResult(null);
    const body = {
      operation,
      documents: files.map((file) => file.id),
      ...((operation === 'pages' || operation === 'delete' || (operation === 'rotate' && pages.trim())) ? { pages: pages.trim() } : {}),
      ...(operation === 'rotate' ? { angle } : {}),
      ...(operation === 'split' ? { every } : {}),
      ...(operation === 'compress' && smaller ? { quality: 60 } : {}),
      ...(wording ? { text: words.trim() } : {}),
      ...(secret ? { password } : {}),
      ...(operation === 'number' ? { start } : {}),
      ...(operation === 'note' ? { page: shown } : {}),
    };
    const { data } = await apiPost('/api/v1/pdf/run/', isPdfRun, { body, timeoutMs: DIALOG_MS });
    setJobId(data.job_id);
    if (data.job_id) {
      setPassword('');
      setAgain('');
    }
  });

  const print = (document: Chosen) => act(async () => {
    await apiPost('/api/v1/pdf/print/', isPrinting, { body: { document: document.id }, timeoutMs: 200_000 });
    setMessage('The print window is open.');
  });

  const recognise = (document: Chosen) => {
    handToOcr(document);
    window.location.hash = '#/ocr';
  };

  const cancel = () => act(async () => {
    await apiPost(`/api/v1/jobs/${jobId}/cancel/`, isJob);
  });

  const move = (from: number, to: number) => setFiles((current) => {
    const next = [...current];
    next.splice(to, 0, ...next.splice(from, 1));
    return next;
  });

  const change = (next: Operation) => {
    // Pictures and PDF files cannot be mixed, and single-file tasks keep only the first file.
    const sameKind = (next === 'from_images') === (operation === 'from_images');
    setFiles((current) => (!sameKind ? [] : takesMany(next) ? current
      : current.slice(0, 1)));
    setOperation(next);
    setWords('');
    setPassword('');
    setAgain('');
    setMessage(null);
    setJob(null);
    setJobId(null);
    setResult(null);
  };

  return (
    <div className="studio">
      <fieldset className="panel tool-list">
        <legend className="sr-only">Task</legend>
        {OPERATIONS.map((item) => (
          <label key={item.id}>
            <input type="radio" name="pdf-task" value={item.id} checked={operation === item.id}
              onChange={() => change(item.id)} />
            <Icon name={item.icon} className="size-4 shrink-0" />
            <span>{item.name}</span>
          </label>
        ))}
      </fieldset>

      <div className="panel min-w-0 space-y-3 p-4">
        {files.length === 0 ? (
          <div className="drop-zone">
            <Icon name={chosen.icon} className="size-8 text-muted" />
            <p className="max-w-prose text-muted">{chosen.help}</p>
          </div>
        ) : (
          <ul className="space-y-1.5" aria-label="Chosen files">
            {files.map((file, index) => (
              // Dragging is a shortcut; the Up button does the same from the keyboard.
              <li key={file.id} className="file-row" draggable={many && files.length > 1} data-over={over === index}
                onDragStart={(event) => { event.dataTransfer.setData('text/plain', String(index)); setDragged(index); }}
                onDragOver={(event) => { if (dragged !== null) { event.preventDefault(); setOver(index); } }}
                onDragEnd={() => { setDragged(null); setOver(null); }}
                onDrop={(event) => {
                  event.preventDefault();
                  if (dragged !== null) move(dragged, index);
                  setDragged(null);
                  setOver(null);
                }}>
                <Icon name="file" className="size-4 shrink-0 text-muted" />
                <span className="min-w-0 grow break-all">{file.name}</span>
                {many && index > 0 && (
                  <button type="button" className="button-quiet" onClick={() => move(index, index - 1)}
                    aria-label={`Move ${file.name} up`}>Up</button>
                )}
                <button type="button" className="button-quiet" aria-label={`Remove ${file.name}`}
                  onClick={() => setFiles((current) => current.filter((item) => item.id !== file.id))}>Remove</button>
              </li>
            ))}
          </ul>
        )}
        <button type="button" className="button-quiet" disabled={busy} onClick={() => void add()}>
          <Icon name="plus" className="size-4" />
          {kind === 'image' ? 'Add a picture' : operation === 'merge' || (many && files.length > 0) ? 'Add a PDF file' : 'Choose a PDF file'}
        </button>
        {kind === 'pdf' && files.length === 1 && files[0] && operation !== 'unprotect' && (
          <Preview key={files[0].id} document={files[0]} onPage={setShown} actions={<>
            <button type="button" className="button-quiet" disabled={busy} onClick={() => { if (files[0]) void print(files[0]); }}>
              Print
            </button>
            <button type="button" className="button-quiet" disabled={busy} onClick={() => { if (files[0]) recognise(files[0]); }}>
              Read text with OCR
            </button>
          </>} />
        )}
      </div>

      <div className="panel space-y-3 p-4">
        <p className="section-title">{chosen.name}</p>
        <p className="status-note">{chosen.help}</p>
        {(operation === 'pages' || operation === 'delete' || operation === 'rotate') && (
          <label className="block">
            <span className="font-semibold">Pages</span>
            <input className="field mt-1" value={pages} placeholder="1-3, 5" maxLength={500}
              onChange={(event) => setPages(event.target.value.replace(/[^0-9, -]/g, ''))} />
          </label>
        )}
        {operation === 'rotate' && (
          <label className="block">
            <span className="font-semibold">Turn clockwise</span>
            <select className="field mt-1" value={angle} onChange={(event) => setAngle(Number(event.target.value))}>
              <option value={90}>90 degrees</option>
              <option value={180}>180 degrees</option>
              <option value={270}>270 degrees</option>
            </select>
          </label>
        )}
        {wording && (
          <label className="block">
            <span className="font-semibold">{wording.label}</span>
            {operation === 'note'
              ? <textarea className="field mt-1 w-full" value={words} maxLength={wording.max} rows={4}
                  onChange={(event) => setWords(event.target.value)} />
              : <input className="field mt-1" value={words} maxLength={wording.max}
                  onChange={(event) => setWords(event.target.value)} />}
            {operation === 'note' && <span className="status-note">Goes on page {shown}, the page shown in the preview.</span>}
          </label>
        )}
        {secret && (
          <label className="block">
            <span className="font-semibold">Password</span>
            <input className="field mt-1" type="password" autoComplete="off" value={password} maxLength={127}
              onChange={(event) => setPassword(event.target.value)} />
          </label>
        )}
        {operation === 'protect' && (
          <>
            <label className="block">
              <span className="font-semibold">Password again</span>
              <input className="field mt-1" type="password" autoComplete="off" value={again} maxLength={127}
                onChange={(event) => setAgain(event.target.value)} />
            </label>
            <p className="status-note">
              {password && password.length < MIN_PASSWORD ? 'Use at least 8 characters.'
                : again && password !== again ? 'The two passwords are not the same.'
                  : 'If this password is lost, the copy cannot be opened. It is not stored here.'}
            </p>
          </>
        )}
        {operation === 'number' && (
          <label className="block">
            <span className="font-semibold">First number</span>
            <input className="field mt-1" type="number" min={1} max={99999} value={start}
              onChange={(event) => setStart(Math.max(1, Math.min(99_999, Number(event.target.value) || 1)))} />
          </label>
        )}
        {BATCH.includes(operation) && files.length > 1 && (
          <p className="status-note">{files.length} files: the results are saved together in one ZIP file, in this order.</p>
        )}
        {operation === 'split' && (
          <label className="block">
            <span className="font-semibold">Pages in each part</span>
            <input className="field mt-1" type="number" min={1} max={2000} value={every}
              onChange={(event) => setEvery(Math.max(1, Math.min(2000, Number(event.target.value) || 1)))} />
          </label>
        )}
        {operation === 'compress' && (
          <label className="flex gap-2">
            <input type="checkbox" checked={smaller} onChange={(event) => setSmaller(event.target.checked)} />
            <span>Also reduce picture quality (smaller, but pictures lose detail)</span>
          </label>
        )}
        <div className="flex flex-wrap gap-2">
          <button type="button" className="button" disabled={busy || running || !enough} onClick={() => void run()}>
            {chosen.action}
          </button>
          {running && (
            <button type="button" className="button-quiet" onClick={() => void cancel()}>Cancel</button>
          )}
        </div>
        {running && <progress className="job-progress" max={100} value={job?.progress ?? 0} aria-label="Progress" />}
        <p role="status" className="status-note">
          {message ?? (running ? `Working${job ? `: ${job.progress}%` : ''}` : job ? resultText(job, operation) : '')}
        </p>
        {job?.state === 'succeeded' && PDF_RESULTS.includes(operation) && !result && (
          <button type="button" className="button-quiet" disabled={busy} onClick={() => void showResult()}>
            View the result here
          </button>
        )}
        {result && (
          <section aria-label="Result" className="space-y-2">
            <h3 className="font-semibold">Result: {result.name}</h3>
            <Preview key={result.id} document={result} />
          </section>
        )}
      </div>
    </div>
  );
}

export function PdfTools() {
  const [state, setState] = useState<{ enabled: boolean; test_only?: boolean } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    apiGet('/api/v1/pdf/', isPdfState, { signal: controller.signal, timeoutMs: 90_000 })
      .then(({ data }) => setState(data))
      .catch((error: unknown) => { if (!controller.signal.aborted) setProblem(pdfProblem(error)); });
    return () => controller.abort();
  }, []);

  if (problem) return <p className="status-note">PDF tools could not be reached. {problem}</p>;
  if (state === null) return <p className="status-note">Checking the protected area for PDF tools</p>;
  if (!state.enabled) {
    return (
      <div className="empty-state">
        <p className="font-semibold">PDF tools are switched off</p>
        <p className="mt-1 max-w-prose text-muted">
          A PDF or picture from someone else could attack the program that reads it, so it is only read inside a
          protected area. That area did not pass its check on this computer, so your files are not accepted. Restart the
          application; if this message stays, install it again.
        </p>
      </div>
    );
  }
  return (
    <>
      {state.test_only && (
        <p role="note" className="status-note mb-2 font-semibold">
          Development test mode: only the generated test files are accepted. This is not a released feature.
        </p>
      )}
      <Workbench />
      {mac && <OfficeToPdf />}
    </>
  );
}
