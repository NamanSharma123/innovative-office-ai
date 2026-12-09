"""Performance modes of the writing assistant, and the choice of one for the memory that is free right now.

Each mode is a fixed, tested set of limits (named "compact", "balanced", "performance": not to be confused with the
Lite model). The memory a run needs is the model's measured peak plus a small step per mode; with these models the
weights dominate, so the modes change context, answer length and threads, not memory (reports/ai-modes-20261209).
The Lite model is only offered the two smaller modes: its largest context was never measured. One computer; not a
guarantee for another.
"""

from dataclasses import dataclass

from core import memory_budget as resources
from engine.assistant_models import STANDARD, ModelSpec


@dataclass(frozen=True)
class Mode:
    name: str
    context: int  # tokens the runtime reserves memory for
    new_tokens: int  # longest answer
    batch: int
    threads: int  # upper limit; fewer cores are used if the computer has fewer
    extra_bytes: int  # above the model's own peak

    @property
    def prompt_tokens(self) -> int:
        """Room for the question, a document and earlier turns."""
        return self.context - self.new_tokens - 128

    def need(self, model: ModelSpec = STANDARD) -> int:
        return model.need_bytes + self.extra_bytes


MODES: dict[str, Mode] = {
    "compact": Mode("compact", 2048, 512, 128, 2, 0),
    "balanced": Mode("balanced", 4096, 768, 256, 4, 50 * resources.MB),
    "performance": Mode("performance", 8192, 1024, 512, 4, 100 * resources.MB),
}
# Best first.
LADDER = ("performance", "balanced", "compact")
REQUESTABLE = ("auto", *LADDER)


def ladder(model: ModelSpec) -> tuple[str, ...]:
    return LADDER if model.id == STANDARD.id else ("balanced", "compact")


class NoRoom(Exception):
    """Even the smallest mode does not fit. `need` and `available` are bytes."""

    def __init__(self, need: int, available: int) -> None:
        super().__init__("not enough free memory")
        self.need, self.available = need, available


def choose(requested: str, now: resources.Snapshot, model: ModelSpec = STANDARD) -> Mode:
    """The best mode that fits. A mode asked for by name is the ceiling, never forced where it cannot fit."""
    steps = ladder(model)
    start = steps.index(requested) if requested in steps else 0
    for name in steps[start:]:
        if resources.fits(MODES[name].need(model), now):
            return MODES[name]
    smallest = MODES[steps[-1]]
    raise NoRoom(smallest.need(model) + resources.reserve(now.total), now.available)
