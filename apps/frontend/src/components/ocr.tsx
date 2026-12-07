/** Text from pictures and scanned PDFs. Files are chosen in operating system dialogs; the page never sees paths. */
import { useEffect, useState } from 'react';

import {
  ApiError, apiGet, apiPost, isJob, isOcrRun, isOcrSave, isOcrState, isOcrText, isPdfLook, isPdfPick, type Job,
  type OcrState, type PdfLook,
} from '../lib/api';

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
  target_exists: 'A file with that name already exists. Nothing was replaced.',
  file_changed: 'The file changed after you chose it. Choose it again.',
  save_failed: 'The file could not be saved.',
};

const LANGUAGE_NAMES: Record<string, string> = { eng: 'English', hin: 'Hindi', 'hin+eng': 'Hindi and English' };
const DIALOG_MS = 30 * 60 * 1000;
const FINISHED = ['succeeded', 'failed', 'cancelled'];

function problemText(error: unknown): string {
  if (error instanceof ApiError) return OCR_ERRORS[error.reason ?? ''] ?? error.message;
  return 'The request failed.';
}

interface Chosen {
  id: string;
  name: string;
}

function Preview({ document }: { document: Chosen }) {
  const [page, setPage] = useState(1);
  const [look, setLook] = useState<PdfLook | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiPost('/api/v1/ocr/look/', isPdfLook, { body: { document: document.id, page }, signal: controller.signal,
      timeoutMs: 60_000 })
      .then(({ data }) => setLook(data))
      .catch((error: unknown) => { if (!controller.signal.aborted) setProblem(problemText(error)); });
    return () => controller.abort();
  }, [document.id, page]);

  if (problem) return <p role="alert" className="status-note">{problem}</p>;
  if (!look?.png) return <p className="status-note">Preparing the preview</p>;
  return (
    <div className="space-y-2">
      <img className="max-h-96 max-w-full border border-(--line) bg-white" src={`data:image/png;base64,${look.png}`}
        alt={`Preview of ${document.name}, page ${look.page ?? 1}`} />
      {look.pages > 1 && (
        <div className="flex items-center gap-2">
          <button type="button" className="button-quiet" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous page
          </button>
          <span className="status-note">Page {page} of {look.pages}</span>
          <button type="button" className="button-quiet" disabled={page >= look.pages} onClick={() => setPage(page + 1)}>
            Next page
          </button>
        </div>
      )}
    </div>
  );
}

function Reader({ languages }: { languages: string[] }) {
  const [language, setLanguage] = useState(languages[languages.length - 1] ?? 'eng');
  const [columns, setColumns] = useState(false);
  const [file, setFile] = useState<Chosen | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const running = jobId !== null && (job === null || !FINISHED.includes(job.state));

  useEffect(() => {
    if (jobId === null) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const poll = async () => {
      try {
        const { data } = await apiGet(`/api/v1/jobs/${jobId}/`, isJob, { signal: controller.signal });
        setJob(data);
        if (data.state === 'succeeded') {
          const result = await apiGet(`/api/v1/ocr/result/${jobId}/`, isOcrText, { signal: controller.signal });
          setText(result.data.text);
          setMessage(!result.data.text ? 'No text was found.'
            : `Read ${result.data.pages === 1 ? '1 page' : `${result.data.pages} pages`}. Check the text before using it.${
              result.data.truncated ? ' It was too long and has been cut short.' : ''}`);
        } else if (data.state === 'failed') {
          setMessage(OCR_ERRORS[data.error_code] ?? 'The text could not be read.');
        } else if (data.state === 'cancelled') {
          setMessage('Cancelled.');
        }
        if (FINISHED.includes(data.state)) return;
      } catch (error) {
        if (controller.signal.aborted) return;
        setMessage(problemText(error));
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
    setMessage('');
    try {
      await task();
    } catch (error) {
      setMessage(problemText(error));
    } finally {
      setBusy(false);
    }
  };

  const choose = (kind: 'image' | 'pdf') => act(async () => {
    const { data } = await apiPost('/api/v1/ocr/pick/', isPdfPick, { body: { kind }, timeoutMs: DIALOG_MS });
    if (!data.document) return;
    setFile(data.document);
    setText(null);
    setJob(null);
    setJobId(null);
  });

  const read = () => act(async () => {
    if (!file) return;
    setText(null);
    setJob(null);
    setJobId(null);
    const { data } = await apiPost('/api/v1/ocr/run/', isOcrRun, {
      body: { document: file.id, language, columns },
    });
    setJobId(data.job_id);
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
    <div className="panel max-w-2xl space-y-3 p-4">
      <label className="block">
        <span className="font-semibold">Language of the text</span>
        <select className="field mt-1" value={language} onChange={(event) => setLanguage(event.target.value)}>
          {languages.map((code) => <option key={code} value={code}>{LANGUAGE_NAMES[code] ?? code}</option>)}
        </select>
        <span className="status-note">Printed text only; handwriting is not supported. Small or blurred pictures read badly, Hindi most of all.</span>
      </label>
      <label className="flex gap-2">
        <input type="checkbox" checked={columns} onChange={(event) => setColumns(event.target.checked)} />
        <span>Keep rows and columns apart (for Excel). Columns are guessed from spacing, so check them.</span>
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="button-quiet" disabled={busy || running} onClick={() => void choose('image')}>
          Choose a picture
        </button>
        <button type="button" className="button-quiet" disabled={busy || running} onClick={() => void choose('pdf')}>
          Choose a scanned PDF
        </button>
      </div>
      {file && (
        <>
          <p className="break-all">{file.name}</p>
          <Preview key={file.id} document={file} />
          <div className="flex flex-wrap gap-2">
            <button type="button" className="button" disabled={busy || running} onClick={() => void read()}>
              Read text
            </button>
            {running && (
              <button type="button" className="button-quiet"
                onClick={() => void act(async () => { await apiPost(`/api/v1/jobs/${jobId}/cancel/`, isJob); })}>
                Cancel
              </button>
            )}
          </div>
        </>
      )}
      <p role="status" className="status-note">
        {running ? `Reading${job ? `: ${job.progress}%` : ''}` : message}
      </p>
      {text !== null && (
        <>
          <label className="block">
            <span className="font-semibold">Recognised text</span>
            <textarea className="field mt-1 min-h-48 w-full" value={text} maxLength={200_000}
              onChange={(event) => setText(event.target.value)} />
            {columns && <span className="status-note">A tab starts a new column.</span>}
          </label>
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
