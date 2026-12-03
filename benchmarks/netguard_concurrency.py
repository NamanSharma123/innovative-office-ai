"""Several requests ask for the network-protection state at once. Usage: netguard_concurrency.py [rounds] [callers]

Real read-only firewall query; changes nothing. Prints the time until every caller has its answer and the number of
PowerShell queries actually run.
"""

import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend"))

from engine.detect import detect  # noqa: E402
from engine.netguard import NetworkGuard, fetch_windows_rules  # noqa: E402


def counted_guard(program: Path | None) -> tuple[NetworkGuard, list[int]]:
    count: list[int] = []

    def fetch() -> dict[str, object]:
        count.append(1)
        return fetch_windows_rules()

    return NetworkGuard(program, fetch), count


def ask(guard: NetworkGuard, states: set[str]) -> None:
    states.add(guard.status().state)


def main(rounds: int = 5, callers: int = 4) -> None:
    program = detect().program
    times, queries, states = [], [], set()
    for _ in range(rounds):
        guard, count = counted_guard(program)
        threads = [threading.Thread(target=ask, args=(guard, states)) for _ in range(callers)]
        started = time.perf_counter()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        times.append(time.perf_counter() - started)
        queries.append(len(count))
    ordered = sorted(times)
    print(f"{rounds} rounds, {callers} callers: median {ordered[len(ordered) // 2]:.2f} s, max {ordered[-1]:.2f} s, "
          f"queries per round {queries}, states {sorted(states)}")


if __name__ == "__main__":
    main(*(int(value) for value in sys.argv[1:3]))
