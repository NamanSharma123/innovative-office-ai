# ADR 0008: Offline writing assistant
Status: **Implemented.** 2026-12-08. Owner approval of this date: download and controlled evaluation of Qwen3.5-2B GGUF
(about 1.28 GB) and llama.cpp. Quality has **not** been judged by a Hindi reader or a domain expert.

## Decision
One model, Qwen3.5-2B quantised to Q4_K_M, run by the llama.cpp CPU program `llama-completion.exe`. Both are a
**separate optional add-on** (`InnovativeOfficeAI-assistant-qwen3.5-2b.zip`, `Install-Assistant.ps1`). The product has
no downloader. There is no model selector, because there is one model.

## Sources, licences, integrity
| Part | Source and pin | Licence |
|---|---|---|
| Weights | `huggingface.co/unsloth/Qwen3.5-2B-GGUF`, revision `f6d5376be1edb4d416d56da11e5397a961aca8ae`, file `Qwen3.5-2B-Q4_K_M.gguf`, 1,280,835,840 bytes, SHA-256 `aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223` | Apache-2.0 (text taken from `Qwen/Qwen3.5-2B`, commit `15852e8c16360a2fea060d615a32b45270f8a8fc`) |
| Runtime | `github.com/ggml-org/llama.cpp` release `b13056`, `llama-b13056-bin-win-cpu-x64.zip`, SHA-256 `9cbd45d376128061f586b3c84b964ea85161a956607d4d6297f94b2780451a09` (equal to the digest GitHub publishes for the asset) | MIT |
| OpenMP library in the runtime | same archive | Apache-2.0 with LLVM exceptions |

- `scripts/dev/fetch_assistant.py` is the only download path (developer tool). It refuses any size or hash mismatch and
  extracts only the files the product runs; the release's server and RPC programs are not kept.
- `engine/assistant.py` pins the SHA-256 of every file. A changed file, or an unlisted `.dll`/`.exe` in the runtime
  folder, makes the assistant refuse to run.
- The weights are data in GGUF form. No code from the model repository is downloaded or run.
- The GGUF is a third party's conversion. **Distribution is blocked** until legal review, and until the notices of the
  libraries compiled into the llama.cpp release are collected. Training-data rights were not assessed.
- The runtime needs the Microsoft Visual C++ Redistributable (x64). The installer checks for it; it is not bundled.
  Behaviour on a clean computer is **NOT RUN**.

## Design
- The program is started for one answer and ends with it, so the model is loaded for each answer and released after.
  There is no resident model server: an AppContainer refuses inbound loopback connections, and keeping the container
  was preferred over a faster start.
- It runs in the parser container of ADR 0006: no network capability, no child processes, read access to its own folder,
  write access to one temporary folder, a job object (4 GiB, one process, processor time, no clipboard or desktop). If
  the container cannot be verified on the computer, the assistant does not run.
- The model can only produce text. It has no tool, command, file or network interface, and no part of the application
  acts on what it writes. A person copies the answer or saves it to a **new** file under a name they choose. No existing
  document is changed, so nothing is applied without the user.
- Control words of the chat format are stripped from typed text, documents and earlier turns. A document is placed
  between quotes the application writes, with the instruction not to obey it. **This reduces, and does not remove,
  prompt injection:** a document can still make an answer wrong or misleading.
- Attached documents are read as text inside the container (`engine/extract.py`), bounded in size, with XML document
  types refused. The text is held in memory only. The original is never written.
- Conversations are saved encrypted with Windows data protection for the signed-in account. Any program running as that
  user can decrypt them; this is not protection against malware in the user's own session. Questions and answers are
  not written to logs or the job database.
- The text being worked on is written to `prompt.txt` in a private temporary folder for the length of one answer. The
  folder is removed afterwards, and at the next start if the application was killed.
- One answer at a time, at most 4 threads, context up to 8192 tokens, answers up to 1024 tokens. It refuses to start
  with less than 800 MB of free memory.

## Measured (one computer: 7.7 GB memory, CPU only)
`reports/ai-eval-20261208/` (`results.json`, `answers.md`), `scripts/qa/assistant_eval.py`.

| Measure | Result |
|---|---|
| Model load | about 2.7 to 5.3 s (runtime's own figure) |
| First text in the application | about 4 to 9 s |
| Whole answer, representative tasks | about 9 to 34 s |
| Generation speed | about 11 to 17 tokens a second; little gain beyond 4 threads |
| Peak memory of the runtime | about 1.8 to 1.9 GB |
| Free memory on this computer during answers | fell to about 0.45 to 1.0 GB |
| Stop | ended in about 0.2 s; no process left after 2 s |

## Quality limits found
- **Formulas are unreliable:** 4 of 8 correct on the cases used while writing the instructions, 3 of 6 on cases held
  back, each calculated by LibreOffice. Seen: wrong criteria range, functions that do not exist (`AVG`), a second
  condition ignored. The screen says to check the formula.
- **English:** short summaries and questions about a supplied document were correct on the cases tried, including saying
  that a document does not give an answer. Drafts can contain invented or meaningless sentences, and "improve" can keep
  poor phrasing.
- **Hindi:** summaries and a lookup were understandable and the facts matched; drafts and general answers have awkward
  wording and spelling errors. **Not reviewed by a Hindi reader.**
- No legal, financial or professional accuracy was evaluated. None is claimed.
- A long document is shortened to what fits, and the screen says so.

## If better quality is needed
A larger model of the same family would probably answer better but needs more memory than an 8 GB computer can spare;
it would need a 16 GB minimum and its own evaluation. For formulas, a guided builder without a model would be more
dependable than any small model. Neither was built or downloaded; both need an owner decision.

## Addendum 2026-12-09: memory admission and performance modes
- `core/memory_budget.py` (shared) reads available and committed memory and keeps a reserve for Windows and the person's
  other programs (the larger of 512 MB and 6 % of memory). `engine/assistant_modes.py` has Lite, Balanced and
  Performance, and Auto picks the best one that fits when an answer starts. A mode named by the person is a ceiling.
  The earlier fixed 800 MB floor is replaced. If even Lite does not fit, the request is declined with an explanation:
  no fake answer, no program closed. Before an answer, held attachments and old answers are released.
- **Measured** (`reports/ai-modes-20261209/`, 5 tasks in each mode, English and Hindi): the runtime peaked at
  1.86 to 1.90 GB in **every** mode. The weights dominate, so the modes change context, answer length and threads, and
  not memory; time to first text (about 4 to 10 s) and total time also did not differ meaningfully. The target of
  0.8 to 1.3 GB for Lite is **not met with this model**. After each run no model process was left and available memory
  recovered (1.2 GB to 2.4 GB).
- Forcing a run with 1.2 GB free drove the system's available memory down to 146 MB: this is why admission declines
  instead of trying.
- The model is still loaded for each answer. A resident worker was not built: the container refuses loopback server
  connections, and a pipe-based resident process would keep 1.3 GB or more in memory between answers, which
  conflicts with the memory goal.
- Next: evaluate a smaller model (Qwen3.5-0.8B) for a real Lite mode.

## Addendum 2026-12-09 (2): smaller model trial, Qwen3.5-0.8B Q4_K_M
Downloaded for evaluation only into a separate folder on D: (not packaged, not pinned in the product):
`unsloth/Qwen3.5-0.8B-GGUF`, revision `6ab461498e2023f6e3c1baea90a8f0fe38ab64d0`, 532,517,120 bytes, SHA-256
`bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517` (equal to the repository's published value);
licence shown on the repository: apache-2.0 (the licence file itself was not read or stored).
Same prompts, same runtime, 4 threads (`reports/model-compare-20261209/`, `scripts/qa/model_compare.py`; run outside
the container, so this measures the model only):

| | 0.8B | 2B |
|---|---|---|
| Peak memory | 0.86 to 0.87 GB | 1.90 to 1.92 GB |
| Time per answer (9 cases) | 2.3 to 5.6 s | 7.0 to 25.1 s |
| Summaries and questions about a document, English and Hindi | facts matched the 2B's and the document; absent answer reported | same |
| English drafting and rewriting | acceptable, less polished; added an unrequested sentence | better |
| Hindi drafting | echoed the request with a stray "[सुधार]" | usable wording |
| Hindi general question | incoherent | weak but readable |

Reading: 0.8B meets the 0.8 to 1.3 GB Lite target and is about three times faster, and is adequate for reading tasks
(summarise, ask a document). It is not adequate for drafting, and especially not for Hindi. Nine cases, read by an AI,
not a Hindi reader: not a quality proof. Using it would need a second optional add-on, its own pins and licence
notices, and a rule that Lite routes only reading tasks to it. **Owner decision needed**; not built.

## Addendum 2026-12-09 (3): Lite add-on and automatic model routing (owner-approved)
Decision (owner, 2026-12-09): Qwen3.5-0.8B is built as the optional **Lite** add-on beside the **Standard** add-on
(Qwen3.5-2B). Auto is the default; a model can be chosen by hand; a model chosen by hand is never swapped.

- **Pins:** `unsloth/Qwen3.5-0.8B-GGUF` revision `6ab461498e2023f6e3c1baea90a8f0fe38ab64d0`, file
  `Qwen3.5-0.8B-Q4_K_M.gguf` (stored as `qwen3.5-0.8b-q4_k_m.gguf`), 532,517,120 bytes, SHA-256 `bd258782...c517`;
  licence text from `Qwen/Qwen3.5-0.8B` revision `2fc06364715b967f1860aea9cf38778875588b17`, Apache-2.0 (same text as the
  2B's, SHA-256 `bbedc3fd...1a`); same llama.cpp b13056 runtime, each model folder holding its own pinned copy.
- **Redistribution assessment (not legal advice):** Apache-2.0 permits redistribution and commercial use with the licence
  text, notices of changes and attribution; the pack carries the licence and `ATTRIBUTION.txt`. The GGUF is a conversion
  by Unsloth, published under the same licence on its repository. The notices of the libraries compiled into the
  llama.cpp release are **not** collected: distribution stays blocked until that and a legal review are done.
- **Scope:** Lite is offered only for the two reading tasks (summarise, ask a document), where the trial matched the 2B.
  It is not offered for drafting, rewriting, general questions, formulas or outlines, and no claim is made for Hindi
  writing (`engine/assistant_models.py`). Its modes are Compact and Balanced; its largest context was never measured.
  The speed mode formerly named "Lite" is now **Compact**, to avoid confusion with the model.
- **Routing (`engine/assistant_router.py`, TEST-ROUTE-01..07):** a named model is the only candidate; with Auto, Standard
  first, then Lite if the task is a reading task; a model runs only if its measured peak plus the reserve fits in the
  available physical and committed memory; if Standard is installed but does not fit and Lite does, Lite answers and the
  answer says so (it is never presented as Standard); if nothing fits the request is declined (`out_of_memory`) and
  nothing is forced; if Lite alone is installed, every other task is declined as `model_missing` (it needs Standard).
  Active workloads count only through the memory they leave free: processor load is not used.
- **Budgets:** Standard 1.9 GB (+50/+100 MB for the larger modes), Lite 1.0 GB, from the measured peaks
  (1.86-1.90 GB; 0.86-0.87 GB measured outside the container with ctx 4096). The Lite peak **inside** the container has
  not been measured on this computer (not enough free memory).
- **Integrity:** every file is pinned in the application; `MODEL-MANIFEST.json` (Ed25519, purpose `model-pack`, over the
  model id, licence and every pinned hash) is checked by `engine/model_manifest.py`. No production key is compiled in, so
  a real manifest reports `untrusted`; the build signs with a throwaway key that is discarded, and tests use test keys.
- **Packaging:** `InnovativeOfficeAI-assistant-lite-qwen3.5-0.8b.zip` with `Install-Assistant.ps1` (one script for both
  packs; refuses unlisted or changed files); the installed folder is `assistant-models-lite`; upgrade carries both
  folders; Uninstall removes the installation folder as before. Lite alone is a valid install.
- **Not done / not verified:** real Lite inference inside the container and in the installed window (NOT RUN: about 1.1 GB
  free, the admission check declines, correctly); Lite under an 8 GB workload with a browser; repeated runs and worker
  clean-up for Lite; a Hindi reader's review. See `docs/testing/collaborator-ai-acceptance.md` for the procedure on a larger
  computer.
