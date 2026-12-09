"""Measures each assistant performance mode with the real model: peak memory, time to first text, speed, and answers.

    python scripts/qa/assistant_modes.py <report folder>      (development storage loaded, PYTHONPATH set, as for
                                                                assistant_eval.py)

Each mode is forced here (the product never forces a mode that does not fit). Run it with other programs closed: the
available memory it records is what limits the result. Answers are written out for a person to judge.
"""

import json
import sys
import time
from pathlib import Path
from typing import Any

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant_eval as base  # noqa: E402

from engine import assistant_modes  # noqa: E402
from engine.assistant_history import History  # noqa: E402
from engine.assistant_service import AssistantService  # noqa: E402

CASES = ("draft_notice_en", "summarize_doc_en", "ask_present", "summarize_doc_hi", "outline_en")


def run(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    service = AssistantService(Path(base.tempfile.mkdtemp(prefix="ioai-modes-")), base.MODEL, History(folder / "h"))
    if service.problem() is not None:
        raise SystemExit(f"assistant not ready: {service.problem()}")
    wanted = {c[0]: c[1:] for c in base.CASES if c[0] in CASES}
    results: dict[str, Any] = {"total_memory_mb": psutil.virtual_memory().total // 2**20, "modes": {}}
    number = 1
    for name in reversed(assistant_modes.LADDER):
        mode = assistant_modes.MODES[name]
        assistant_modes.choose = lambda _requested, _now, _spec=None, _mode=mode: _mode  # type: ignore[assignment]
        before = psutil.virtual_memory().available // 2**20
        rows: dict[str, Any] = {}
        for case, (task, language, text, document) in wanted.items():  # noqa: B007
            rows[case] = base.answer(service, number, task, language, text, document)
            number += 1
        time.sleep(2)
        after = psutil.virtual_memory().available // 2**20
        left = [p.name() for p in psutil.Process().children(recursive=True) if p.name().startswith("llama")]
        results["modes"][name] = {
            "need_bytes_assumed": mode.need(), "available_before_mb": before, "available_after_mb": after,
            "model_processes_left": left, "cases": rows,
        }
        print(name, {c: (r.get("peak_rss_mb"), r.get("first_text_ms"), r.get("total_ms")) for c, r in rows.items()})
    (folder / "modes.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
