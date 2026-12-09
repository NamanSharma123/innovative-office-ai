"""The assistant's models: what each one is pinned to, what it may be used for, and what it needs to run.

Two optional add-ons share one runtime (llama.cpp) and have a folder each:
- Standard, Qwen3.5-2B: every assistant task (ADR 0008);
- Lite, Qwen3.5-0.8B: only reading a document you give it, which is the part measured to be adequate: summaries and
  questions about a document, English and Hindi (ADR 0008 addendum 2). It is not offered for drafting, rewriting,
  general questions, formulas or outlines, and nothing here claims it is good at Hindi writing.

`need_bytes` is the measured peak of the runtime process, rounded up (reports/model-compare-20261209: 0.86-0.87 GB for
Lite, reports/ai-modes-20261209: 1.86-1.90 GB for Standard). One computer; not a guarantee for another.
"""

from dataclasses import dataclass
from pathlib import Path

from core import memory_budget as resources
from engine import assistant

READING_TASKS = frozenset({"summarize", "ask"})


@dataclass(frozen=True)
class ModelSpec:
    id: str
    name: str
    short_name: str
    file: str
    sha256: str
    licence: str
    licence_file: str
    folder_suffix: str  # appended to the Standard folder's name
    tasks: frozenset[str]
    need_bytes: int
    limits: str

    @property
    def files(self) -> dict[str, str]:
        """Every file this model's folder must hold, pinned."""
        return {self.file: self.sha256, **assistant.RUNTIME_FILES}

    def folder(self, standard_folder: Path) -> Path:
        return standard_folder.with_name(standard_folder.name + self.folder_suffix)


STANDARD = ModelSpec(
    id="standard", name=assistant.MODEL_NAME, short_name="Standard", file=assistant.MODEL_FILE,
    sha256=assistant.FILES[assistant.MODEL_FILE], licence=assistant.MODEL_LICENCE,
    licence_file="LICENSE-Qwen3.5-2B.txt", folder_suffix="", tasks=frozenset(assistant.TASKS),
    need_bytes=1_900 * resources.MB,
    limits="Drafts and answers can be wrong: check them. Weaker in Hindi than in English.",
)
LITE = ModelSpec(
    id="lite", name="Qwen3.5-0.8B (Q4_K_M)", short_name="Lite", file="qwen3.5-0.8b-q4_k_m.gguf",
    sha256="bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517", licence="Apache-2.0",
    licence_file="LICENSE-Qwen3.5-0.8B.txt", folder_suffix="-lite", tasks=READING_TASKS,
    need_bytes=1_000 * resources.MB,
    limits=(
        "Summarises a document and answers questions about it. It does not draft, rewrite, answer general questions "
        "or write formulas. Hindi documents were read correctly in a small test, but it is not for Hindi writing."
    ),
)
SPECS: dict[str, ModelSpec] = {STANDARD.id: STANDARD, LITE.id: LITE}
REQUESTABLE = ("auto", *SPECS)
