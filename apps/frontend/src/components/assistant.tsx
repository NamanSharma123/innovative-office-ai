/**
 * The writing assistant. Everything shown comes from the local service: the answer appears as it is written, and
 * nothing is applied to any document. The person copies it or saves it under a new name.
 */
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react';

import {
  ApiError, apiGet, apiPost, isAssistantOutput, isAssistantRun, isAssistantState, isAttachResult, isCleanup,
  isConversation, isConversationList, isJob, isOcrSave, type AssistantOutput, type AssistantState, type Attachment,
  type ConversationSummary,
} from '../lib/api';
import { TASKS, takeRequestedTask, task as taskById, type TaskId } from '../lib/assistantTasks';
import { mac } from '../lib/macDrafts';
import { formatSize } from '../lib/format';
import { FormulaBuilder } from './formulas';
import { Icon } from './icons';
import { Markdown } from './markdown';

export const POLL_MS = 300;

export const ASSISTANT_PROBLEMS: Record<string, string> = {
  model_missing: 'The assistant add-on is not installed. Install the AI pack supplied with the application, then open this screen again. Nothing is downloaded.',
  model_changed: 'The assistant files are not the ones this application was built for, so they are not used. Install the AI pack again.',
  isolation_unavailable: 'This computer did not pass the check that keeps the assistant off the network, so it does not run.',
  unsupported_platform: 'This build supports local inference on Windows and Apple Silicon.',
};

export const ASSISTANT_ERRORS: Record<string, string> = {
  ...ASSISTANT_PROBLEMS,
  assistant_busy: 'The assistant is already writing an answer. Wait for it, or stop it.',
  assistant_failed: 'The answer could not be written. Close other programs and try again.',
  out_of_memory: 'There is not enough free memory to load the model, even in its smallest mode. Nothing was closed and nothing was lost. Close a program you do not need, then try again.',
  model_task_unsupported: 'The Lite model only summarises a document or answers questions about one. Choose Auto or Standard for this task.',
  unknown_model: 'That model is not known.',
  attachment_gone: 'The attached document is no longer held. Attach it again.',
  attachment_needed: 'Attach the document your question is about.',
  content_unavailable: 'The text was no longer waiting. Send it again.',
  no_text: 'No text was found in that file. A scanned page needs Document OCR first.',
  unreadable_document: 'That file could not be read. It may be damaged or protected with a password.',
  document_too_complex: 'That file is too large or complex to read here.',
  input_too_large: 'That file is too large to attach.',
  unsupported_type: 'That kind of file cannot be attached.',
  timeout: 'It took too long and was stopped.',
  target_exists: 'A file with that name already exists. Choose a new name.',
  save_failed: 'The file could not be saved.',
};

const problemText = (error: unknown) =>
  error instanceof ApiError ? ASSISTANT_ERRORS[error.reason ?? ''] ?? error.message : 'The request failed.';

interface Turn {
  task: string;
  user: string;
  assistant: string;
  attachment: string;
  stopped: boolean;
  /** The model that wrote it, known only for answers written in this session. */
  by?: { name: string; substituted: boolean };
}

interface Request {
  task: TaskId;
  language: string;
  text: string;
  attachment: Attachment | null;
  mode: string;
  model: string;
}

interface Running {
  jobId: string;
  request: Request;
  output: AssistantOutput | null;
  regenerate: boolean;
}

/** The company orbit mark: still when idle, turning while the model is being read or is writing. */
function Orbit({ state }: { state: 'idle' | 'loading' | 'writing' }) {
  return (
    <svg className="ai-orbit" data-state={state} viewBox="0 0 48 48" aria-hidden="true">
      <circle cx="24" cy="24" r="6" className="core" />
      <ellipse cx="24" cy="24" rx="20" ry="9" className="ring" />
      <ellipse cx="24" cy="24" rx="20" ry="9" className="ring ring-2" />
      <circle cx="44" cy="24" r="2.5" className="moon" />
    </svg>
  );
}

function Answer({ text, onRegenerate, onSave, onCopy }: {
  text: string; onRegenerate?: () => void; onSave: (format: 'docx' | 'txt') => void; onCopy: () => void;
}) {
  return (
    <>
      <div className="answer-sheet" lang={/[ऀ-ॿ]/.test(text) ? 'hi' : 'en'}>
        <Markdown text={text} />
      </div>
      <div className="answer-actions">
        <button type="button" className="button-quiet" onClick={onCopy}><Icon name="copy" className="size-4" />Copy</button>
        <button type="button" className="button-quiet" onClick={() => onSave('docx')}>Save as Word</button>
        <button type="button" className="button-quiet" onClick={() => onSave('txt')}>Save as text</button>
        {onRegenerate && <button type="button" className="button-quiet" onClick={onRegenerate}>Regenerate</button>}
      </div>
    </>
  );
}

function Workspace({ state, refreshState }: { state: AssistantState; refreshState: () => void }) {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversation, setConversation] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [taskId, setTaskId] = useState<TaskId>(() => takeRequestedTask() ?? 'write');
  const [language, setLanguage] = useState('auto');
  const [speed, setSpeed] = useState('auto');
  const [modelChoice, setModelChoice] = useState('auto');
  const [text, setText] = useState('');
  const [attachment, setAttachment] = useState<Attachment | null>(null);
  const [running, setRunning] = useState<Running | null>(null);
  const [last, setLast] = useState<Request | null>(null);
  const [message, setMessage] = useState('');
  const [attaching, setAttaching] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const chosen = taskById(taskId);
  const needsDocument = chosen.document === 'needed' && !attachment;

  const loadConversations = useCallback(() => {
    apiGet('/api/v1/assistant/conversations/', isConversationList).then(
      ({ data }) => setConversations(data), () => {});
  }, []);
  useEffect(loadConversations, [loadConversations]);

  const jobId = running?.jobId ?? null;
  useEffect(() => {
    if (jobId === null) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let latest: AssistantOutput | null = null;
    const finish = (note: string) => {
      setRunning((current) => {
        if (!current) return null;
        const answer = latest?.text ?? '';
        if (answer) {
          const turn = {
            task: current.request.task, user: current.request.text, assistant: answer,
            attachment: current.request.attachment?.name ?? '', stopped: latest?.state === 'stopped',
            ...(latest?.model_name ? { by: { name: latest.model_name, substituted: !!latest.substituted } } : {}),
          };
          setTurns((list) => [...(current.regenerate ? list.slice(0, -1) : list), turn]);
        } else {
          // Nothing was written: give the words back so that they are not lost.
          setText(current.request.text);
        }
        return null;
      });
      setMessage(note);
      loadConversations();
      refreshState();
    };
    const poll = async () => {
      try {
        const { data: job } = await apiGet(`/api/v1/jobs/${jobId}/`, isJob, { signal: controller.signal });
        try {
          const { data } = await apiGet(`/api/v1/assistant/output/${jobId}/`, isAssistantOutput, { signal: controller.signal });
          latest = data;
          setRunning((current) => (current ? { ...current, output: data } : null));
        } catch (error) {
          if (!(error instanceof ApiError) || error.reason !== 'result_gone') throw error;
        }
        if (job.state === 'succeeded') {
          finish(latest?.document_shortened ? 'Only the first part of the document fitted. The answer covers that part.' : '');
          return;
        }
        if (job.state === 'failed') {
          finish(ASSISTANT_ERRORS[job.error_code] ?? 'The answer could not be written.');
          return;
        }
        if (job.state === 'cancelled') {
          finish('Stopped.');
          return;
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        setMessage(problemText(error));
      }
      timer = setTimeout(() => void poll(), POLL_MS);
    };
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [jobId, loadConversations, refreshState]);

  const partial = running?.output?.text ?? '';
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' });
  }, [partial, turns.length]);

  const send = async (request: Request, regenerate = false) => {
    setMessage('');
    try {
      const { data } = await apiPost('/api/v1/assistant/run/', isAssistantRun, {
        body: {
          task: request.task, language: request.language, text: request.text,
          ...(conversation ? { conversation } : {}),
          ...(request.attachment ? { attachment: request.attachment.id } : {}),
          ...(regenerate ? { regenerate: true } : {}),
          ...(request.mode !== 'auto' ? { mode: request.mode } : {}),
          ...(request.model !== 'auto' ? { model: request.model } : {}),
        },
      });
      setConversation(data.conversation);
      setLast(request);
      setRunning({ jobId: data.job_id, request, output: null, regenerate });
      if (!regenerate) setText('');
    } catch (error) {
      setMessage(problemText(error));
    }
  };

  const submit = () => {
    if (running || !text.trim() || needsDocument) return;
    void send({ task: taskId, language, text, attachment, mode: speed, model: modelChoice });
  };

  const onKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  };

  const attach = async () => {
    setMessage('');
    setAttaching(true);
    try {
      const { data } = await apiPost('/api/v1/assistant/attach/', isAttachResult, { timeoutMs: 600_000 });
      if (data.attachment) setAttachment(data.attachment);
    } catch (error) {
      setMessage(problemText(error));
    } finally {
      setAttaching(false);
    }
  };

  const open = async (id: string) => {
    setMessage('');
    try {
      const { data } = await apiGet(`/api/v1/assistant/conversations/${id}/`, isConversation);
      setConversation(id);
      setTurns(data.turns);
      setLast(null);
    } catch (error) {
      setMessage(problemText(error));
    }
  };

  const startNew = () => {
    setConversation(null);
    setTurns([]);
    setLast(null);
    setAttachment(null);
    setMessage('');
  };

  const remove = async (id?: string) => {
    try {
      await apiPost('/api/v1/assistant/conversations/delete/', isCleanup, { body: id ? { conversation: id } : {} });
      if (!id || id === conversation) startNew();
      loadConversations();
    } catch (error) {
      setMessage(problemText(error));
    }
  };

  const copy = (value: string) =>
    void navigator.clipboard.writeText(value).then(
      () => setMessage('Copied.'), () => setMessage('The text could not be copied.'));

  const save = async (value: string, format: 'docx' | 'txt') => {
    setMessage('');
    try {
      const { data } = await apiPost('/api/v1/assistant/export/', isOcrSave, { timeoutMs: 600_000, body: { text: value, format } });
      if (data.saved) setMessage(`Saved ${data.name}.`);
    } catch (error) {
      setMessage(problemText(error));
    }
  };

  const phase = !running ? 'idle' : partial ? 'writing' : 'loading';
  const limited = state.mode === null ? 'There is not enough free memory to answer right now. Close a program you do not need.'
    : state.mode !== 'performance' ? `Memory is limited, so answers use ${state.mode} mode: shorter and slower, but the same model.` : '';
  const shown = running?.regenerate ? turns.slice(0, -1) : turns;

  return (
    <div className="ai-layout">
      <aside className="ai-history" aria-label="Saved conversations">
        <button type="button" className="button w-full" disabled={!!running} onClick={startNew}>New conversation</button>
        <ul>
          {conversations.map((item) => (
            <li key={item.id} data-current={item.id === conversation}>
              <button type="button" className="ai-history-open" disabled={!!running} onClick={() => void open(item.id)}>
                {item.title || 'Untitled'}
              </button>
              <button type="button" className="ai-history-delete" disabled={!!running} onClick={() => void remove(item.id)}
                aria-label={`Delete conversation: ${item.title}`}>
                <Icon name="close" className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
        {conversations.length > 1 && (
          <button type="button" className="link text-xs" disabled={!!running} onClick={() => void remove()}>Delete all</button>
        )}
        <p className="status-note">Conversations are kept on this computer, encrypted for your local account. Attached documents are not kept.</p>
      </aside>

      <section className="ai-main" aria-label="Conversation">
        <div className="ai-instrument">
          <Orbit state={phase} />
          <div className="min-w-0">
            <p className="font-semibold" role="status">
              {phase === 'loading' ? 'Reading the model into memory' : phase === 'writing' ? 'Writing' : 'Ready. Runs on this computer only.'}
            </p>
            <p className="status-note">
              {running?.output?.model_name ?? state.model}, {formatSize(state.available_memory_bytes)} of {formatSize(state.total_memory_bytes)} memory free
              {running?.output?.mode ? `, ${running.output.mode} mode` : ''}
            </p>
            {running?.output?.substituted && (
              <p className="status-note" role="status">
                The Standard model did not fit in the memory that is free, so the Lite model is answering. Lite is weaker: check the answer.
              </p>
            )}
          </div>
          {limited && !running && <p className="ai-memory-note">{limited}</p>}
        </div>

        <div className="ai-transcript">
          {shown.length === 0 && !running && (
            <div className="ai-start">
              <h2 className="section-title">What do you need written or read?</h2>
              <ul>
                {TASKS.filter((item) => item.id !== 'chat').map((item) => (
                  <li key={item.id}>
                    <button type="button" onClick={() => { setTaskId(item.id); if (item.document !== 'needed') setText(item.example); }}>
                      <span className="font-semibold">{item.name}</span>
                      <span className="text-muted">{item.example}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {shown.map((turn, index) => (
            <article key={index} className="ai-turn">
              <div className="ai-asked">
                <p className="text-xs text-muted">{taskById(turn.task).name}{turn.attachment && `, with ${turn.attachment}`}</p>
                <p className="whitespace-pre-wrap">{turn.user}</p>
              </div>
              <Answer text={turn.assistant} onCopy={() => copy(turn.assistant)} onSave={(format) => void save(turn.assistant, format)}
                onRegenerate={index === turns.length - 1 && !running && last ? () => void send(last, true) : undefined} />
              {turn.by && (
                <p className="status-note">
                  Answered by {turn.by.name}.
                  {turn.by.substituted && ' The Standard model did not fit in the memory that was free, so this weaker model answered: check it.'}
                </p>
              )}
              {turn.stopped && <p className="status-note">You stopped this answer, so it is incomplete.</p>}
              {turn.task === 'formula' && <p className="status-note">Try the formula on a few rows you can work out yourself. This model often picks the wrong column or condition.</p>}
            </article>
          ))}
          {running && (
            <article className="ai-turn">
              <div className="ai-asked"><p className="whitespace-pre-wrap">{running.request.text}</p></div>
              {partial ? <div className="answer-sheet" data-writing="true"><Markdown text={partial} /></div>
                : <div className="answer-sheet answer-waiting"><span /><span /><span /></div>}
            </article>
          )}
          <div ref={end} />
        </div>

        <div className="ai-composer">
          <p role="status" className="status-note ai-message">{message}</p>
          {taskId === 'formula' && <FormulaBuilder onCopy={copy} />}
          <fieldset className="ai-tasks">
            <legend className="sr-only">Task</legend>
            {TASKS.map((item) => (
              <label key={item.id}>
                <input type="radio" name="task" checked={taskId === item.id} onChange={() => setTaskId(item.id)} />
                {item.name}
              </label>
            ))}
          </fieldset>
          <div className="ai-box">
            {attachment && (
              <p className="ai-attachment">
                <Icon name="attach" className="size-4" />
                <span className="truncate">{attachment.name}</span>
                <span className="text-muted">{attachment.truncated ? 'first part only' : `${attachment.characters.toLocaleString()} characters`}</span>
                <button type="button" aria-label="Remove the attached document" onClick={() => setAttachment(null)}>
                  <Icon name="close" className="size-3.5" />
                </button>
              </p>
            )}
            <label>
              <span className="sr-only">{chosen.prompt}</span>
              <textarea value={text} placeholder={chosen.prompt} maxLength={state.max_characters} rows={3}
                onChange={(event) => setText(event.target.value)} onKeyDown={onKey} />
            </label>
            <div className="ai-box-row">
              <button type="button" className="button-quiet" disabled={attaching || !!running} onClick={() => void attach()}>
                <Icon name="attach" className="size-4" />{attaching ? 'Reading the file' : mac ? 'Attach a TXT file' : 'Attach a document'}
              </button>
              <label className="flex min-w-0 max-w-full items-center gap-2">
                <span className="text-muted">Answer in</span>
                <select className="field !w-auto min-w-0 max-w-full" value={language} onChange={(event) => setLanguage(event.target.value)}>
                  <option value="auto">the language I write</option>
                  <option value="en">English</option>
                  <option value="hi">हिन्दी (Hindi)</option>
                </select>
              </label>
              <label className="flex min-w-0 max-w-full items-center gap-2">
                <span className="text-muted">Model</span>
                <select className="field !w-auto min-w-0 max-w-full" value={modelChoice} onChange={(event) => setModelChoice(event.target.value)}>
                  <option value="auto">Auto (chosen from the task and free memory)</option>
                  {state.models.map((model) => (
                    <option key={model.id} value={model.id} disabled={model.status !== 'ready'}>
                      {model.short_name}{model.status === 'ready' ? '' : ' (not installed)'}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex min-w-0 max-w-full items-center gap-2">
                <span className="text-muted">Speed</span>
                <select className="field !w-auto min-w-0 max-w-full" value={speed} onChange={(event) => setSpeed(event.target.value)}>
                  <option value="auto">Auto</option>
                  <option value="compact">Compact (least memory)</option>
                  <option value="balanced">Balanced</option>
                  <option value="performance">Performance (most memory)</option>
                </select>
              </label>
              {running ? (
                <button type="button" className="button-quiet ml-auto"
                  onClick={() => void apiPost(`/api/v1/jobs/${running.jobId}/cancel/`, isJob).catch((error: unknown) => setMessage(problemText(error)))}>
                  <Icon name="stop" className="size-4" />Stop
                </button>
              ) : (
                <button type="button" className="button ml-auto" disabled={!text.trim() || needsDocument} onClick={submit}>Send</button>
              )}
            </div>
          </div>
          {modelChoice !== 'auto' && (
            <p className="status-note">{state.models.find((model) => model.id === modelChoice)?.limits}</p>
          )}
          <p className="status-note">
            {needsDocument ? 'Attach the document your question is about. '
              : 'A small model: check every answer, especially figures, dates, legal wording and Hindi. '}
            It cannot change your files.
          </p>
        </div>
      </section>
    </div>
  );
}

export function AssistantTool({ connected }: { connected: boolean }) {
  const [state, setState] = useState<AssistantState | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((value) => value + 1), []);
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    apiGet('/api/v1/assistant/', isAssistantState, { signal: controller.signal, timeoutMs: 120_000 })
      .then(({ data }) => { setState(data); setProblem(null); })
      .catch((error: unknown) => { if (!controller.signal.aborted) setProblem(problemText(error)); });
    return () => controller.abort();
  }, [connected, version]);

  if (problem) return <p className="status-note ai-pad">The assistant could not be reached. {problem}</p>;
  if (state === null) return <p className="status-note ai-pad" role="status">Checking the assistant files. This takes a few seconds the first time.</p>;
  if (state.problem) {
    return (
      <div className="ai-pad">
        <div className="empty-state">
          <p className="font-semibold">The assistant is not available</p>
          <p className="mt-1 max-w-prose text-muted">{ASSISTANT_PROBLEMS[state.problem] ?? 'It cannot run on this computer.'}</p>
          <button type="button" className="button-quiet mt-3" onClick={refresh}>Check again</button>
        </div>
        {/* The formula builder is exact and needs no model, so it stays available without the add-on. */}
        <p className="status-note mt-4">The formula builder below works without the assistant.</p>
        <FormulaBuilder onCopy={(text) => { void navigator.clipboard?.writeText(text); }} />
      </div>
    );
  }
  return <Workspace state={state} refreshState={refresh} />;
}
