"""Which model answers, and in which speed mode: decided from the task, what is installed and the memory free now.

Rules, in this order:
1. A model asked for by name is the only one considered. It is never swapped for another one: if it cannot run, the
   request is declined with the reason.
2. With "auto", the models able to do the task are tried best first (Standard, then Lite). Lite can only read a
   document (summarise, ask), so every other task is Standard or nothing.
3. A model runs only if its measured peak fits in the memory available now, in physical and committed memory, with the
   operating system's reserve left (`core.memory_budget`). If the preferred model is installed but does not fit and a
   weaker one does, the weaker one answers and the answer says so; it is never presented as the stronger model.
4. If nothing fits, the request is declined and nothing is forced. No other program is closed.

The formula task has an exact, rule-based path of its own (`engine.formulas`, no model); this router only decides
between models.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from core import memory_budget as resources
from engine import assistant_modes
from engine.assistant_models import LITE, SPECS, STANDARD, ModelSpec

# Best first.
PREFERENCE = (STANDARD, LITE)


@dataclass(frozen=True)
class Route:
    model: ModelSpec
    mode: assistant_modes.Mode
    reason: str  # "asked_for", "best_fit", "only_installed", "low_memory"
    substituted: bool  # a weaker model than the preferred, installed one answers because of memory


class Refused(Exception):
    """A fixed code the interface explains; `need` and `available` are set for "out_of_memory"."""

    def __init__(self, code: str, need: int = 0, available: int = 0) -> None:
        super().__init__(code)
        self.code, self.need, self.available = code, need, available


def route(
    task: str, model: str, speed: str, installed: Mapping[str, str], now: resources.Snapshot
) -> Route:
    """`installed` maps a model id to "ready", "missing" or "changed"."""
    if model != "auto":
        spec = SPECS.get(model)
        if spec is None:
            raise Refused("unknown_model")
        if task not in spec.tasks:
            raise Refused("model_task_unsupported")
        candidates = [spec]
    else:
        candidates = [spec for spec in PREFERENCE if task in spec.tasks]
    ready = [spec for spec in candidates if installed.get(spec.id) == "ready"]
    if not ready:
        changed = any(installed.get(spec.id) == "changed" for spec in candidates)
        raise Refused("model_changed" if changed else "model_missing")
    smallest = 0
    for spec in ready:
        try:
            mode = assistant_modes.choose(speed, now, spec)
        except assistant_modes.NoRoom as short:
            smallest = short.need if not smallest else min(smallest, short.need)
            continue
        if model != "auto":
            reason = "asked_for"
        elif spec is not candidates[0] and installed.get(candidates[0].id) == "ready":
            reason = "low_memory"
        else:
            reason = "best_fit" if len(ready) > 1 else "only_installed"
        return Route(spec, mode, reason, substituted=reason == "low_memory")
    raise Refused("out_of_memory", smallest, now.available)
