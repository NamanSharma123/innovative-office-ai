"""Compares candidate models on the same prompts through llama.cpp directly (development measurement only).

    python scripts/qa/model_compare.py <report folder> <label=model.gguf> [<label=model.gguf> ...]

Runs outside the product's container, so it is for measuring a model, not for judging isolation. Answers are saved for
a person to read; this script scores nothing except speed and memory.
"""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant_eval as base  # noqa: E402

from engine import assistant  # noqa: E402

RUNTIME = base.MODEL / "runtime" / "llama-completion.exe"
CASES = ("draft_notice_en", "improve_en", "summarize_doc_en", "ask_present", "ask_absent", "draft_notice_hi",
         "summarize_doc_hi", "ask_hi", "question_hi")


def run(model: Path, prompt: str, task: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as work:
        file = Path(work) / "p.txt"
        file.write_bytes(prompt.encode("utf-8"))
        temperature, penalty = assistant.SAMPLING[task]
        command = [
            str(RUNTIME), "--model", str(model), "--file", str(file), "--ctx-size", "4096", "--predict", "512",
            "--temp", temperature, "--repeat-penalty", penalty, "--top-p", "0.9", "--threads", "4", "--color", "off",
            "--no-conversation", "--no-display-prompt", "--simple-io", "--no-warmup", "--offline",
        ]
        started = time.monotonic()
        process = subprocess.Popen(  # noqa: S603
            command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, cwd=work,
        )
        peak = 0
        handle = psutil.Process(process.pid)
        while process.poll() is None:
            with contextlib.suppress(psutil.Error):
                peak = max(peak, handle.memory_info().rss)
            time.sleep(0.1)
        text = (process.stdout.read() if process.stdout else b"").decode("utf-8", errors="replace")
        return {"seconds": round(time.monotonic() - started, 1), "peak_rss_mb": peak // 2**20,
                "text": text.replace("[end of text]", "").strip()}


def main(folder: Path, models: dict[str, Path]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    wanted = {c[0]: c[1:] for c in base.CASES if c[0] in CASES}
    results: dict[str, dict[str, Any]] = {}
    for label, model in models.items():
        results[label] = {}
        for case, (task, language, text, document) in wanted.items():
            prompt, _ = assistant.build_prompt(task, language, text, document)
            results[label][case] = run(model, prompt, task)
            row = results[label][case]
            print(label, case, row["seconds"], row["peak_rss_mb"], flush=True)
    (folder / "compare.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    lines = []
    for case in wanted:
        lines.append(f"## {case}\n")
        for label in models:
            row = results[label][case]
            lines.append(f"**{label}** ({row['seconds']} s, peak {row['peak_rss_mb']} MB)\n\n{row['text']}\n")
    (folder / "compare.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    pairs = dict(item.split("=", 1) for item in sys.argv[2:])
    os.environ.setdefault("PYTHONUTF8", "1")
    main(Path(sys.argv[1]), {k: Path(v) for k, v in pairs.items()})
