"""Performance modes of the writing assistant, and the choice of one for the memory that is free right now.

Each mode is a fixed, tested set of limits. `need_bytes` is the runtime's measured peak (scripts/qa/assistant_modes.py,
reports/ai-modes-20261209: 1.86-1.90 GB in every mode) rounded up. With this model the weights dominate, so the modes
change context, answer length and threads, not memory. One computer; not a guarantee for another.
"""

from dataclasses import dataclass

from core import memory_budget as resources


@dataclass(frozen=True)
class Mode:
    name: str
    context: int  # tokens the runtime reserves memory for
    new_tokens: int  # longest answer
    batch: int
    threads: int  # upper limit; fewer cores are used if the computer has fewer
    need_bytes: int

    @property
    def prompt_tokens(self) -> int:
        """Room for the question, a document and earlier turns."""
        return self.context - self.new_tokens - 128


MODES: dict[str, Mode] = {
    "lite": Mode("lite", 2048, 512, 128, 2, 1_900 * resources.MB),
    "balanced": Mode("balanced", 4096, 768, 256, 4, 1_950 * resources.MB),
    "performance": Mode("performance", 8192, 1024, 512, 4, 2_000 * resources.MB),
}
# Best first.
LADDER = ("performance", "balanced", "lite")
REQUESTABLE = ("auto", *LADDER)


class NoRoom(Exception):
    """Even the smallest mode does not fit. `need` and `available` are bytes."""

    def __init__(self, need: int, available: int) -> None:
        super().__init__("not enough free memory")
        self.need, self.available = need, available


def choose(requested: str, now: resources.Snapshot) -> Mode:
    """The best mode that fits. A mode asked for by name is the ceiling, never forced where it cannot fit."""
    start = LADDER.index(requested) if requested in LADDER else 0
    for name in LADDER[start:]:
        if resources.fits(MODES[name].need_bytes, now):
            return MODES[name]
    smallest = MODES[LADDER[-1]]
    raise NoRoom(smallest.need_bytes + resources.reserve(now.total), now.available)
