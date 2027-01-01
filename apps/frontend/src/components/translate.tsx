/** Offline translation. Shows only what the local service really produced; says so when the files are missing. */
import { useEffect, useState } from 'react';

import {
  ApiError, apiGet, apiPost, isJob, isOcrRun, isOcrSave, isTranslateState, isTranslation, isTranslateDocument, type Job, type TranslateState,
} from '../lib/api';
import { Notice } from './ui';

const ENGLISH_TO_HINDI = { name: 'English to Hindi', from: 'English', to: 'Hindi', source: 'en', target: 'hi' };
const DIRECTIONS: Record<string, typeof ENGLISH_TO_HINDI> = {
  'en-hi': ENGLISH_TO_HINDI,
  'hi-en': { name: 'Hindi to English', from: 'Hindi', to: 'English', source: 'hi', target: 'en' },
};
const FAILED = 'The text could not be translated.';
export const TRANSLATE_ERRORS: Record<string, string> = {
  translation_unavailable: 'The translation files are missing or have been changed.',
  translation_failed: FAILED,
  content_unavailable: 'The text was no longer waiting. Please try again.',
  result_gone: 'The translation is no longer held. Translate again.',
  input_too_large: 'The document has more than 20,000 characters. Split it and translate each part.',
  no_text: 'The document has no text to translate.',
  unreadable_document: 'The document could not be read. It may be damaged.',
  unsupported_type: 'Choose a text or Word (.docx) file.',
  pdf_unavailable: 'PDF needs the bundled office engine, which is not here.',
  target_exists: 'A file with that name already exists. Nothing was replaced.',
  out_of_memory: 'There was not enough free memory. Close other programs and try again.',
};
const FINISHED = ['succeeded', 'failed', 'cancelled'];

const problemText = (error: unknown) =>
  error instanceof ApiError ? TRANSLATE_ERRORS[error.reason ?? ''] ?? error.message : 'The request failed.';

// Compare amounts after manual edits too, accepting Hindi digits and grouping commas.
function figures(value: string) {
  const plain = value.replace(/[०-९]/g, d => String(d.charCodeAt(0)-0x966)).replace(/(\d),(?=\d)/g, '$1');
  return (plain.match(/\d+(?:\.\d+)?/g) ?? []).sort().join('|');
}

/** Tells English from Hindi by script. Mixed or very short text gives no answer rather than a guess. */
export function writtenIn(value: string): 'en' | 'hi' | null {
  const hindi = (value.match(/\p{Script=Devanagari}/gu) ?? []).length;
  const english = (value.match(/[A-Za-z]/g) ?? []).length;
  if (hindi + english < 4) return null;
  if (hindi >= (hindi + english) * 0.7) return 'hi';
  return english >= (hindi + english) * 0.9 ? 'en' : null;
}

function Workbench({ directions, limit, documents, pdf }: {
  directions: string[]; limit: number; documents: boolean; pdf: boolean;
}) {
  const [direction, setDirection] = useState(directions[0] ?? 'en-hi');
  const [text, setText] = useState('');
  const [original, setOriginal] = useState<{ text: string; warning: boolean } | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [numbersDiffer, setNumbersDiffer] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [message, setMessage] = useState('');
  const [picked, setPicked] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const running = submitting || (jobId !== null && (job === null || !FINISHED.includes(job.state)));
  const chosen = DIRECTIONS[direction] ?? ENGLISH_TO_HINDI;
  const language = writtenIn(text);
  const better = language !== null && language !== chosen.source
    ? directions.find((id) => DIRECTIONS[id]?.source === language) : undefined;

  useEffect(() => {
    if (jobId === null) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const poll = async () => {
      try {
        const { data } = await apiGet(`/api/v1/jobs/${jobId}/`, isJob, { signal: controller.signal });
        if (data.state === 'succeeded') {
          const made = await apiGet(`/api/v1/translate/result/${jobId}/`, isTranslation, { signal: controller.signal });
          setOriginal({text: made.data.text, warning: made.data.numbers_differ});
          setResult(made.data.text);
          setNumbersDiffer(made.data.numbers_differ);
          if (made.data.source !== undefined) setText(made.data.source);
          setMessage('Translated. Read it through before you use it.');
        } else if (data.state === 'failed') {
          setMessage(TRANSLATE_ERRORS[data.error_code] ?? FAILED);
        } else if (data.state === 'cancelled') {
          setMessage('Cancelled.');
        }
        setJob(data);
        if (FINISHED.includes(data.state)) return;
      } catch (error) {
        if (controller.signal.aborted) return;
        setMessage(problemText(error));
        if (error instanceof ApiError && error.reason === 'result_gone') {
          setJobId(null);
          return;
        }
      }
      timer = setTimeout(() => void poll(), 400);
    };
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [jobId]);

  const startOver = () => {
    setText('');
    clear();
  };

  // Turns the direction around and moves the translation into the source box, ready to translate back.
  const swap = () => {
    const other = directions.find((id) => id !== direction);
    if (!other || running) return;
    const carried = result || text;
    if (carried.length > limit) {
      setMessage('Translation exceeds the input limit. Shorten it before swapping languages.');
      return;
    }
    setDirection(other);
    clear();
    setText(carried);
  };

  const save = async (format: 'txt' | 'docx' | 'pdf') => {
    try {
      const { data } = await apiPost('/api/v1/translate/save/', isOcrSave, {
        body: { format, text: result ?? '', ...(picked && jobId ? { job_id: jobId } : {}) }, timeoutMs: 30 * 60 * 1000,
      });
      if (data.saved) setMessage(`Saved ${data.name}.`);
    } catch (error) {
      setMessage(problemText(error));
    }
  };

  const clear = () => {
    setOriginal(null);
    setResult(null);
    setNumbersDiffer(false);
    setJob(null);
    setJobId(null);
    setPicked('');
    setMessage('');
  };

  const run = async () => {
    clear();
    setSubmitting(true);
    try {
      const { data } = await apiPost('/api/v1/translate/run/', isOcrRun, { body: { direction, text } });
      setJobId(data.job_id);
    } catch (error) {
      setMessage(problemText(error));
    } finally {
      setSubmitting(false);
    }
  };

  const runDocument = async () => {
    clear();
    setSubmitting(true);
    try {
      const { data } = await apiPost('/api/v1/translate/document/', isTranslateDocument, {
        body: { direction }, timeoutMs: 30 * 60 * 1000,
      });
      if (data.selected && data.job_id) {
        setText('');
        setPicked(data.name ?? 'document');
        setJobId(data.job_id);
      }
    } catch (error) {
      setMessage(problemText(error));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-3">
      <fieldset className="flex flex-wrap gap-5">
        <legend className="sr-only">Direction</legend>
        {directions.map((id) => (
          <label key={id} className="flex items-center gap-2 font-semibold">
            <input type="radio" name="direction" checked={direction === id} disabled={running}
              onChange={() => { setDirection(id); clear(); }} />
            {DIRECTIONS[id]?.name ?? id}
          </label>
        ))}
      </fieldset>
      <div className="panel studio-split p-4">
        <div className="min-w-0 space-y-2">
          <label className="block">
            <span className="font-semibold">{chosen.from} text</span>
            <textarea className="field mt-1 min-h-72 w-full" lang={chosen.source} readOnly={running} value={text} maxLength={limit}
              onChange={(event) => { setText(event.target.value); clear(); }} />
          </label>
          <p className="status-note">{picked ? `From ${picked}, ${text.length} characters` : `${text.length} of ${limit} characters`}</p>
          {documents && !picked && <p className="status-note">
            Documents: text or Word (.docx), up to 20,000 characters. Headings, lists, alignment and fully bold or italic
            paragraphs are kept. Pictures, tables and page layout are not.
          </p>}
          {better && !running && (
            <p className="status-note">
              This text looks like {DIRECTIONS[better]?.from}.{' '}
              <button type="button" className="button-quiet" onClick={() => { setDirection(better); clear(); }}>
                Change to {DIRECTIONS[better]?.name}
              </button>
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button type="button" className="button" disabled={running || !text.trim() || text.length > limit} onClick={() => void run()}>
              Translate
            </button>
            {documents && (
              <button type="button" className="button-quiet" disabled={running} onClick={() => void runDocument()}>
                Translate a document
              </button>
            )}
            <button type="button" className="button-quiet" disabled={running || directions.length < 2} onClick={swap}>
              Swap languages
            </button>
            <button type="button" className="button-quiet" disabled={running || (!text && !result)} onClick={startOver}>
              Clear
            </button>
            {running && jobId && (
              <button type="button" className="button-quiet"
                onClick={() => void apiPost(`/api/v1/jobs/${jobId}/cancel/`, isJob).catch((error: unknown) => setMessage(problemText(error)))}>
                Cancel
              </button>
            )}
          </div>
        </div>
        <div className="min-w-0 space-y-2">
          <label className="block">
            <span className="font-semibold">{chosen.to} translation</span>
            <textarea className="field mt-1 min-h-72 w-full" lang={chosen.target} value={result ?? ''}
              readOnly={result === null} maxLength={Math.max(limit, 20_000) * 4} onChange={(event) => {
                setResult(event.target.value);
                setNumbersDiffer(figures(text) !== figures(event.target.value));
                setMessage('Edited translation. Save to keep your changes.');
              }} />
          </label>
          {original && result !== original.text && (
            <button className="button-quiet" type="button" onClick={() => {
              setResult(original.text);
              setNumbersDiffer(original.warning);
              setMessage('Original translation restored.');
            }}>Restore translation</button>
          )}
          {numbersDiffer && (
            <div role="alert"><Notice>The numbers do not match the original. Check every figure and date.</Notice></div>
          )}
          <div className="flex flex-wrap gap-2">
          <button type="button" className="button-quiet" disabled={!result}
            onClick={() => void navigator.clipboard.writeText(result ?? '').then(
              () => setMessage('Copied.'), () => setMessage('The text could not be copied.'))}>
            Copy translation
          </button>
          <button type="button" className="button-quiet" disabled={!result?.trim()} onClick={() => void save('txt')}>
            Save as text
          </button>
          <button type="button" className="button-quiet" disabled={!result?.trim()} onClick={() => void save('docx')}>
            Save as Word
          </button>
          {pdf && <button type="button" className="button-quiet" disabled={!result?.trim()} onClick={() => void save('pdf')}>
            Save as PDF
          </button>}
          </div>
          {running && <progress className="job-progress" max={100} value={job?.progress ?? 0} aria-label="Progress" />}
          <p role="status" className="status-note">{running ? 'Translating' : message}</p>
        </div>
      </div>
      <Notice>
        This is a machine draft. It can change the meaning, especially of names, legal and official words and amounts.
        Have someone who reads both languages check anything important.
      </Notice>
      <p className="status-note">Translation models: OPUS-MT by the University of Helsinki (Helsinki-NLP), licence CC BY 4.0.</p>
    </div>
  );
}

export function TranslatorTool() {
  const [state, setState] = useState<TranslateState | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    apiGet('/api/v1/translate/', isTranslateState, { signal: controller.signal, timeoutMs: 60_000 })
      .then(({ data }) => setState(data))
      .catch((error: unknown) => { if (!controller.signal.aborted) setProblem(problemText(error)); });
    return () => controller.abort();
  }, []);

  if (problem) return <p className="status-note">Translation could not be reached. {problem}</p>;
  if (state === null) return <p className="status-note">Checking the translation files</p>;
  if (state.directions.length === 0) {
    return (
      <div className="empty-state">
        <p className="font-semibold">Translation files are not installed</p>
        <p className="mt-1 max-w-prose text-muted">
          English and Hindi translation is an optional add-on. Install the translation pack supplied with the
          application, then open this screen again. Nothing is downloaded.
        </p>
      </div>
    );
  }
  return <Workbench directions={state.directions} limit={state.max_characters}
    documents={state.documents === true} pdf={state.pdf === true} />;
}
