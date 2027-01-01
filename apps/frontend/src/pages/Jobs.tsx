import { useCallback, useEffect, useState } from 'react';

import { OCR_ERRORS } from '../components/ocr';
import { PDF_ERRORS } from '../components/pdf';
import { EmptyState, Page } from '../components/ui';
import { ApiError, apiGet, apiPost, isJob, isJobAccepted, isJobList, type Job } from '../lib/api';
import { retryDelay } from '../lib/useConnection';

export const ACTIVE_POLL_MS = 1_000;
export const IDLE_POLL_MS = 5_000;

const KIND_LABELS: Record<string, string> = {
  database_backup: 'Back up application data',
  document_create: 'Create a document',
  document_generate: 'Create a document from text',
  pdf_task: 'PDF task',
  ocr_task: 'Read text from a picture',
  translate_task: 'Translation',
  protection_setup: 'Editor protection setup',
};
const STATE_LABELS: Record<Job['state'], string> = {
  queued: 'Waiting', running: 'Running', succeeded: 'Completed', failed: 'Failed', cancelled: 'Cancelled',
};
const ERROR_LABELS: Record<string, string> = {
  ...OCR_ERRORS,
  ...PDF_ERRORS,
  interrupted: 'The application closed before this finished.',
  timeout: 'It took too long and was stopped.',
  backup_failed: 'The copy could not be written. Check free disk space.',
  target_exists: 'A file with that name already existed. Nothing was replaced.',
  save_failed: 'The file could not be saved. Check free space and access to the folder.',
};

export const isActive = (job: Job) => job.state === 'queued' || job.state === 'running';

const PAGE_SIZE = 50;

function useJobs(page: number) {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    const poll = async () => {
      let delay = IDLE_POLL_MS;
      // A hidden window does not request the list.
      if (!document.hidden) {
        try {
          const { data } = await apiGet(page > 1 ? `/api/v1/jobs/pages/${page}/` : '/api/v1/jobs/', isJobList, { signal: controller.signal });
          if (controller.signal.aborted) return;
          failures = 0;
          setJobs(data);
          setProblem(null);
          if (data.some(isActive)) delay = ACTIVE_POLL_MS;
        } catch (error) {
          if (controller.signal.aborted) return;
          failures += 1;
          delay = retryDelay(failures);
          setProblem(error instanceof ApiError ? error.message : 'The request failed.');
        }
      }
      timer = setTimeout(poll, delay);
    };
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [version, page]);

  const refresh = useCallback(() => setVersion((value) => value + 1), []);
  return { jobs, problem, refresh };
}

function JobRow({ job, onCancel, onRunAgain }: { job: Job; onCancel: () => void; onRunAgain: () => void }) {
  const name = KIND_LABELS[job.kind] ?? job.kind;
  const when = new Date(job.created_at).toLocaleString();
  const stopping = isActive(job) && job.cancel_requested;
  return (
    <li className="panel flex flex-wrap items-center gap-3 p-4">
      <div className="min-w-0 flex-1">
        <h2 className="font-semibold">{name}</h2>
        <p className="status-note">{when}</p>
        <p>{stopping ? 'Cancelling' : STATE_LABELS[job.state]}</p>
        {job.state === 'failed' && (
          <p className="text-sm">{ERROR_LABELS[job.error_code] ?? `Error code: ${job.error_code}`}</p>
        )}
        {job.state === 'running' && (
          <progress className="job-progress" max={100} value={job.progress} aria-label={`${name} progress`}>
            {job.progress}%
          </progress>
        )}
      </div>
      {isActive(job) && !job.cancel_requested && (
        <button type="button" className="button" onClick={onCancel} aria-label={`Cancel ${name}, ${when}`}>Cancel</button>
      )}
      {(job.state === 'failed' || job.state === 'cancelled') && job.kind === 'database_backup' && (
        <button type="button" className="button" onClick={onRunAgain} aria-label={`Run again: ${name}, ${when}`}>Run again</button>
      )}
    </li>
  );
}

export default function Jobs() {
  const [page, setPage] = useState(1);
  const { jobs, problem, refresh } = useJobs(page);
  const [actionProblem, setActionProblem] = useState<string | null>(null);

  const act = async (request: () => Promise<unknown>) => {
    setActionProblem(null);
    try {
      await request();
    } catch (error) {
      setActionProblem(error instanceof ApiError ? error.message : 'The request failed.');
    }
    refresh();
  };

  return (
    <Page title="Jobs" icon="jobs" intro="Tasks that run in the background on this computer.">
      {problem && <div role="alert" className="alert"><p>Jobs could not be read. {problem}</p></div>}
      {actionProblem && <div role="alert" className="alert"><p>That did not work. {actionProblem}</p></div>}
      {jobs === null && !problem && <p role="status">Reading jobs</p>}
      {jobs?.length === 0 && page === 1 && (
        <EmptyState title="No jobs yet">You can start a backup of the application data from Settings.</EmptyState>
      )}
      {jobs && jobs.length > 0 && (
        <ul className="space-y-3 long-list">
          {jobs.map((job) => (
            <JobRow
              key={job.id}
              job={job}
              onCancel={() => void act(() => apiPost(`/api/v1/jobs/${job.id}/cancel/`, isJob))}
              onRunAgain={() => void act(() => apiPost('/api/v1/system/backup/', isJobAccepted))}
            />
          ))}
        </ul>
      )}
      {jobs && (page > 1 || jobs.length === PAGE_SIZE) && (
        <nav className="flex items-center gap-3" aria-label="Pages of jobs">
          <button type="button" className="button" disabled={page === 1} onClick={() => setPage(page - 1)}>Newer</button>
          <span role="status">Page {page}</span>
          <button type="button" className="button" disabled={jobs.length < PAGE_SIZE} onClick={() => setPage(page + 1)}>Older</button>
        </nav>
      )}
    </Page>
  );
}
