"""Counts and times database queries. SQL text and parameters are never kept or logged (V3-DB)."""

import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Any

from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper

from core import metrics


@dataclass
class QueryStats:
    count: int = 0
    seconds: float = 0.0


@contextmanager
def track_queries(wrappers: Iterable[BaseDatabaseWrapper] | None = None) -> Iterator[QueryStats]:
    stats = QueryStats()

    def timed(execute: Callable[..., Any], sql: str, params: Any, many: bool, context: dict[str, Any]) -> Any:
        started = time.perf_counter_ns()
        try:
            return execute(sql, params, many, context)
        finally:
            elapsed = (time.perf_counter_ns() - started) / 1e9
            stats.count += 1
            stats.seconds += elapsed
            metrics.DB_QUERIES.inc()
            metrics.DB_DURATION.observe(elapsed)

    targets = wrappers if wrappers is not None else [connections[alias] for alias in connections]
    with ExitStack() as stack:
        for wrapper in targets:
            stack.enter_context(wrapper.execute_wrapper(timed))
        yield stats
