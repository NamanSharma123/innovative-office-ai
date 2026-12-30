"""Application side of the writing assistant: the gate, the run in the container, the streamed answer.

The runtime is started for one answer and ends with it, so the model is in memory only while it is working. It runs in
the same kind of container as the file parsers (ADR 0006): no network, no child processes, read access to its own files
and write access to one temporary folder. If that cannot be shown to work on this computer, it does not run.
"""

import codecs
import contextlib
import gc
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil

from core import memory_budget as resources
from core.logging_config import log_event
from core.private_dirs import ensure_private_directory
from engine import assistant, assistant_modes, assistant_router, extract, mac_assistant, model_manifest
from engine.assistant_history import History
from engine.assistant_models import SPECS, STANDARD, ModelSpec
from jobs import appcontainer
from jobs.manager import MAX_QUEUED, JobManager
from jobs.models import Job
from jobs.parser_boundary import ParserBoundary
from jobs.process_runner import clean_environment, remove_workdir
from jobs.registry import JobContext, JobFailed, JobKind, JobStopped

logger = logging.getLogger("ioai.assistant")

ASSISTANT_KIND = "assistant_answer"
TIMEOUT_SECONDS = 600
MEMORY_LIMIT_BYTES = 4 * 1024 * 1024 * 1024
MAX_OUTPUT_CHARS = 20_000
KEPT = 8
_END_MARK = "[end of text]"
# Terminal colour codes and other control characters never belong in an answer.
_TERMINAL = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]")

_EXTRACT = JobKind(
    name="assistant_extract", timeout_seconds=60, target="engine.extract:run",
    memory_limit_bytes=768 * 1024 * 1024, process_limit=1,
)

# Runs the program and gives each piece of output to `receive`. Replaced only by tests.
Runner = Callable[[Path, str, list[str], threading.Event, float, Callable[[str], None]], None]


def threads() -> int:
    return max(2, min(4, psutil.cpu_count(logical=False) or 2))


class AssistantService:
    def __init__(
        self, temp_root: Path, folder: Path, history: History, boundary: ParserBoundary | None = None,
        runner: Runner | None = None,
    ) -> None:
        self.temp_root = temp_root
        self.folder = folder
        self.history = history
        self.boundary = boundary or ParserBoundary(temp_root)
        self._runner = runner
        # Typed words, documents and answers are held in memory, never in the job database or a log.
        self._pending: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._outputs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._attachments: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self._one_at_a_time = threading.Lock()
        self._granted: set[Path] = set()
        self._spec: ModelSpec = STANDARD

    # -- state ---------------------------------------------------------------------------------------------------------

    def statuses(self) -> dict[str, str]:
        """For each model: "ready", "missing" (not installed) or "changed" (a file differs from its pin)."""
        if self._runner is not None:
            return {spec_id: "ready" for spec_id in SPECS}
        if mac_assistant.supported():
            return {spec.id: mac_assistant.status(spec.folder(self.folder), spec) for spec in SPECS.values()}
        return {spec.id: assistant.installed(spec.folder(self.folder), spec.files) for spec in SPECS.values()}

    def problem(self) -> str | None:
        """Why the assistant cannot answer at all, as a fixed code, or None. Whether a model fits a request is
        decided per request by the router."""
        if self._runner is not None:
            return None
        if sys.platform != "win32" and not mac_assistant.supported():
            return "unsupported_platform"
        found = self.statuses()
        if "ready" not in found.values():
            return "model_changed" if "changed" in found.values() else "model_missing"
        if not self.boundary.verified(no_children=True):
            return "isolation_unavailable"
        return None

    def state(self) -> dict[str, Any]:
        now = resources.snapshot()
        found = self.statuses()
        ready = [spec for spec in assistant_router.PREFERENCE if found.get(spec.id) == "ready"]
        lead = ready[0] if ready else STANDARD
        try:
            planned: str | None = assistant_modes.choose("auto", now, lead).name
        except assistant_modes.NoRoom:
            planned = None
        best = assistant_modes.MODES[assistant_modes.LADDER[0]]
        return {
            "problem": self.problem(), "model": lead.name, "model_licence": lead.licence,
            "runtime": assistant.RUNTIME_NAME, "available_memory_bytes": now.available,
            "total_memory_bytes": now.total,
            "recommended_memory_bytes": best.need(STANDARD) + resources.reserve(now.total),
            "threads": threads(), "busy": self._one_at_a_time.locked(),
            "max_characters": assistant.MAX_INSTRUCTION, "mode": planned,
            "models": [
                {
                    "id": spec.id, "name": spec.name, "short_name": spec.short_name, "licence": spec.licence,
                    "status": found.get(spec.id, "missing"), "tasks": sorted(spec.tasks), "limits": spec.limits,
                    "need_bytes": spec.need_bytes,
                    "manifest": (
                        model_manifest.status(spec.folder(self.folder), spec)
                        if found.get(spec.id) == "ready" else "unsigned"
                    ),
                }
                for spec in SPECS.values()
            ],
        }

    # -- attachments ---------------------------------------------------------------------------------------------------

    def attach(self, source: Path) -> dict[str, Any]:
        """Reads the text of one chosen document inside the parser container. The file is only read."""
        if not self.boundary.verified(no_children=True):
            raise JobFailed("isolation_unavailable")
        job_id = secrets.token_hex(16)
        staging = ensure_private_directory(self.temp_root / f"assistant-{job_id}")
        try:
            try:
                self.boundary.run(
                    _EXTRACT, job_id, {"inputs": [str(source)], "staging": str(staging)}, threading.Event(),
                    time.monotonic() + _EXTRACT.timeout_seconds, lambda _: None,
                    inputs={"inputs": extract.MAX_INPUT_BYTES}, outputs=("result.json",), no_children=True,
                )
            except JobStopped:
                raise JobFailed("timeout") from None
            found = _checked_text(staging / "result.json")
        finally:
            with contextlib.suppress(OSError):
                remove_workdir(staging)
        attachment = {"id": secrets.token_hex(16), "name": source.name, **found}
        with self._lock:
            self._attachments[attachment["id"]] = attachment
            while len(self._attachments) > KEPT:
                self._attachments.popitem(last=False)
        return {
            "id": attachment["id"], "name": attachment["name"], "characters": len(attachment["text"]),
            "truncated": attachment["truncated"],
        }

    def attachment(self, attachment_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._attachments.get(attachment_id)

    # -- answering -----------------------------------------------------------------------------------------------------

    def submit(self, manager: JobManager, request: dict[str, Any]) -> tuple[Job, str]:
        """`request` holds task, language, text, conversation, attachment and regenerate. Raises QueueFull."""
        reference = secrets.token_hex(16)
        conversation = request.get("conversation") or History.new_id()
        with self._lock:
            self._pending[reference] = {**request, "conversation": conversation}
            while len(self._pending) > MAX_QUEUED * 2:
                self._pending.popitem(last=False)
        try:
            return manager.submit(ASSISTANT_KIND, {"content": reference}), conversation
        except Exception:
            with self._lock:
                self._pending.pop(reference, None)
            raise

    def output(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            found = self._outputs.get(job_id)
            return dict(found) if found is not None else None

    def job_kind(self) -> JobKind:
        def handler(context: JobContext) -> dict[str, Any]:
            with self._lock:
                request = self._pending.pop(context.params["content"], None)
            if request is None:
                raise JobFailed("content_unavailable")
            problem = self.problem()
            if problem is not None:
                raise JobFailed(problem)
            if not self._one_at_a_time.acquire(blocking=False):
                raise JobFailed("assistant_busy")
            try:
                self._answer(context, request)
            finally:
                self._one_at_a_time.release()
            return {}

        return JobKind(name=ASSISTANT_KIND, timeout_seconds=TIMEOUT_SECONDS, handler=handler, resumable=False)

    def _answer(self, context: JobContext, request: dict[str, Any]) -> None:
        # A runner given by a test replaces the program and the machine's memory, never the routing rules.
        if self._runner is None:
            # Let go of what this application holds that the next answer does not need, then see what fits.
            self._release(context.job_id, request.get("attachment"))
            now = resources.snapshot()
        else:
            now = resources.Snapshot(64 << 30, 64 << 30, None, 0.0)
        try:
            chosen = assistant_router.route(
                request["task"], request.get("model", "auto"), request.get("mode", "auto"), self.statuses(), now
            )
        except assistant_router.Refused as refused:
            if refused.code == "out_of_memory":
                log_event(logger, "assistant_declined_low_memory", logging.WARNING, available=refused.available)
            raise JobFailed(refused.code) from None
        spec, mode, why, substituted = chosen.model, chosen.mode, chosen.reason, chosen.substituted
        self._spec = spec
        conversation = request["conversation"]
        saved = self.history.read(conversation) or {"turns": []}
        turns = saved["turns"][:-1] if request.get("regenerate") else saved["turns"]
        document = None
        name = ""
        shortened = False
        if request.get("attachment"):
            attached = self.attachment(request["attachment"])
            if attached is None:
                raise JobFailed("attachment_gone")
            document, name, shortened = attached["text"], attached["name"], attached["truncated"]
        prompt, cut = assistant.build_prompt(
            request["task"], request["language"], request["text"], document,
            [(str(turn.get("user", "")), str(turn.get("assistant", ""))) for turn in turns],
            mode.prompt_tokens,
        )
        started = time.monotonic()
        output: dict[str, Any] = {
            "state": "loading", "text": "", "conversation": conversation, "document_shortened": shortened or cut,
            "first_text_ms": None, "total_ms": None, "saved": False, "mode": mode.name,
            "model": spec.id, "model_name": spec.name, "routing": why, "substituted": substituted,
        }
        with self._lock:
            self._outputs[context.job_id] = output
            while len(self._outputs) > KEPT:
                self._outputs.popitem(last=False)
        pieces: list[str] = []
        size = 0
        full = threading.Event()

        def receive(piece: str) -> None:
            nonlocal size
            pieces.append(piece)
            size += len(piece)
            text = "".join(pieces)
            with self._lock:
                if output["first_text_ms"] is None and text.strip():
                    output["first_text_ms"] = int((time.monotonic() - started) * 1000)
                    output["state"] = "writing"
                # The tail is held back until the end, because the runtime's end mark arrives in pieces.
                output["text"] = _visible(text, final=False)
            if size >= MAX_OUTPUT_CHARS:
                full.set()

        stop = _Either(context.stop, full)
        new_tokens = mode.new_tokens
        context_size = min(mode.context, max(1024, assistant.estimate_tokens(prompt) + new_tokens + 128))
        temperature, penalty = assistant.SAMPLING[request["task"]]
        options = [
            "--ctx-size", str(context_size), "--predict", str(new_tokens), "--temp", temperature,
            "--repeat-penalty", penalty, "--top-p", "0.9", "--threads", str(min(mode.threads, threads())),
            "--batch-size", str(mode.batch),
        ]
        finished = "failed"
        try:
            try:
                (self._runner or self._contained)(
                    spec.folder(self.folder), prompt, options, stop, time.monotonic() + TIMEOUT_SECONDS, receive
                )
                finished = "done"
            except JobStopped:
                finished = "done" if full.is_set() else "stopped"
                if not full.is_set():
                    raise
        finally:
            text = _visible("".join(pieces), final=True)
            kept = False
            if text and finished != "failed":
                kept = self.history.append(conversation, {
                    "task": request["task"], "language": request["language"], "user": request["text"],
                    "assistant": text, "attachment": name, "stopped": finished == "stopped",
                }, replace_last=bool(request.get("regenerate")))
            with self._lock:
                output.update(
                    state=finished, text=text, saved=kept, total_ms=int((time.monotonic() - started) * 1000)
                )
        if not text:
            raise JobFailed("assistant_failed")

    def _release(self, current_job: str, attachment: str | None) -> None:
        """Drops answers and documents held for earlier requests. The model itself is never resident between answers."""
        with self._lock:
            for key in [key for key in self._outputs if key != current_job]:
                del self._outputs[key]
            for key in [key for key in self._attachments if key != attachment]:
                del self._attachments[key]
        gc.collect()

    # -- the runtime ---------------------------------------------------------------------------------------------------

    def _contained(
        self, folder: Path, prompt: str, options: list[str], stop: threading.Event, deadline: float,
        receive: Callable[[str], None],
    ) -> None:
        from ioai_launcher.process_group import ProcessGroup

        workdir = ensure_private_directory(self.temp_root / f"assistant-run-{secrets.token_hex(16)}")
        try:
            if mac_assistant.supported():
                mac_assistant.run(folder, self._spec, workdir, prompt, options, stop, deadline, receive)
                return
            if folder not in self._granted:
                # Read access for the containers of this application only, on the assistant's own folder.
                appcontainer.grant(folder, appcontainer.runtime_capability()[1], "(RX)")
                self._granted.add(folder)
            (workdir / "prompt.txt").write_bytes(prompt.encode("utf-8", errors="replace"))
            count = int(options[options.index("--threads") + 1])
            command = [
                str(folder / assistant.PROGRAM), "--model", str(folder / self._spec.file),
                "--file", str(workdir / "prompt.txt"), *options,
                "--color", "off", "--no-conversation", "--no-display-prompt", "--simple-io", "--no-warmup", "--offline",
            ]
            environment = clean_environment(workdir)
            environment["LOCALAPPDATA"] = str(workdir)
            environment["OMP_NUM_THREADS"] = str(count)
            with appcontainer.container() as identity:
                appcontainer.grant(workdir, identity.sid_text, "(M)")
                try:
                    group = ProcessGroup(
                        memory_limit_bytes=MEMORY_LIMIT_BYTES, process_limit=1,
                        cpu_seconds=max(1.0, deadline - time.monotonic()) * count, restrict_ui=True,
                    )
                    with group:
                        process = appcontainer.spawn(
                            identity, group, command, environment, workdir, no_children=True
                        )
                        try:
                            _stream(process, group, stop, deadline, receive)
                        finally:
                            process.close()
                finally:
                    with contextlib.suppress(OSError, subprocess.SubprocessError):
                        appcontainer.revoke(workdir, identity.sid_text)
        except (OSError, subprocess.SubprocessError) as error:
            log_event(logger, "assistant_not_started", logging.ERROR)
            raise JobFailed("assistant_failed") from error
        finally:
            with contextlib.suppress(OSError):
                remove_workdir(workdir)


class _Either(threading.Event):
    """Set when the user stops, or when the answer has reached its size limit."""

    def __init__(self, first: threading.Event, second: threading.Event) -> None:
        super().__init__()
        self._events = (first, second)

    def is_set(self) -> bool:
        return any(event.is_set() for event in self._events)


def _stream(
    process: Any, group: Any, stop: threading.Event, deadline: float, receive: Callable[[str], None]
) -> None:
    """Passes the program's output on as it arrives. Raises JobStopped or JobFailed."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    failure: list[BaseException] = []

    def read() -> None:
        try:
            descriptor = process.stdout.fileno()
            while piece := os.read(descriptor, 4096):
                text = decoder.decode(piece).replace("\r\n", "\n").replace("\r", "")
                if text:
                    receive(text)
        except (OSError, ValueError):
            pass
        except BaseException as error:  # reported by the waiting thread
            failure.append(error)

    with contextlib.suppress(OSError):
        process.stdin.close()
    reader = threading.Thread(target=read, name="ioai-assistant-output", daemon=True)
    reader.start()
    try:
        while process.poll() is None:
            if stop.is_set() or time.monotonic() >= deadline:
                raise JobStopped
            time.sleep(0.05)
        reader.join(timeout=10)
    finally:
        group.close()
        reader.join(timeout=10)
        if not reader.is_alive():
            with contextlib.suppress(OSError):
                process.stdout.close()
    if failure or process.returncode != 0:
        raise JobFailed("assistant_failed")


def _visible(text: str, *, final: bool) -> str:
    """The answer without the runtime's end mark or terminal codes."""
    text = _TERMINAL.sub("", text).lstrip()
    if not final:
        return text[: max(0, len(text) - len(_END_MARK) - 2)]
    text = text.rstrip()
    if text.endswith(_END_MARK):
        text = text[: -len(_END_MARK)].rstrip()
    return text[:MAX_OUTPUT_CHARS]


def _checked_text(path: Path) -> dict[str, Any]:
    """The worker read a hostile file, so its answer is untrusted: only the expected shape passes."""
    import json

    try:
        found = json.loads(path.read_bytes())
        text, truncated = found["text"], found["truncated"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        raise JobFailed("unreadable_document") from error
    if not isinstance(text, str) or not text or len(text) > extract.MAX_CHARS * 2 or type(truncated) is not bool:
        raise JobFailed("unreadable_document")
    return {"text": text, "truncated": truncated}
