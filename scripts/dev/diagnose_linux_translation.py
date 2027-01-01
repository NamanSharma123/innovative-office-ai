"""Developer step for Linux: translates one sentence behind the product's walls with each processor path of the engine.

    python scripts/dev/diagnose_linux_translation.py <folder of fetch_language_files.py>

Computers differ in the instructions they offer, and the translation library picks its code by them. The product throws
the worker's error output away because it can quote a document; here the text is fixed and the output is shown. Ends
with 0 only if every path this processor supports gave a translation.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "backend"))

from jobs.parser_boundary import worker_environment  # noqa: E402

MEMORY = 1024 ** 3
CHILD = """
import json, resource, sys
from pathlib import Path
job = Path(sys.argv[1])
from jobs.linux_worker import restrict
if sys.argv[3] == "walls":
    restrict(job, int(sys.argv[2]))
from engine.translate import translate
translate({"models": str(job / "folder-models"), "direction": "en-hi", "text": "The office is open.",
           "staging": str(job)}, job, lambda _: None)
print(json.loads((job / "result.json").read_text())["text"], resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
      "MB", [line.strip() for line in open("/proc/self/status") if line.startswith("VmData")]
      if sys.argv[3] != "walls" else "")
"""


def main() -> int:
    models = Path(sys.argv[1]).resolve(strict=True) / "en-hi"
    subprocess.run(["/usr/bin/lscpu"], check=False)
    passed = True
    for walls in ("walls", "none"):
        for isa in ("", "GENERIC", "AVX", "AVX2", "AVX512"):
            for mkl in ("", "0"):   # "1" fails on some Intel processors; the product turns it off
                with tempfile.TemporaryDirectory() as raw:
                    job = Path(raw).resolve()
                    shutil.copytree(models, job / "folder-models")
                    chosen = {"CT2_FORCE_CPU_ISA": isa, "CT2_USE_MKL": mkl}
                    environment = {**worker_environment(job), "CT2_VERBOSE": "1",   # the product's own environment
                                   **{name: value for name, value in chosen.items() if value}}
                    if not isa and not mkl:
                        environment["CT2_VERBOSE"] = "2"
                    done = subprocess.run(  # noqa: S603 - this interpreter, fixed code
                        [sys.executable, "-X", "faulthandler", "-B", "-c", CHILD, raw, str(MEMORY), walls], cwd=raw,
                        env=environment, capture_output=True, text=True, errors="replace", timeout=60, check=False)
                unsupported = "not support" in done.stderr
                good = done.returncode == 0
                passed = passed and (good or unsupported)
                word = "ok" if good else "not on this processor" if unsupported else f"FAILED {done.returncode}"
                print(f"{walls:5} isa={isa or 'own':8} mkl={mkl or 'own':3} {word} {done.stdout.strip()}", flush=True)
                if not good and not unsupported or "VERBOSE" in environment and environment["CT2_VERBOSE"] == "2":
                    print("   ", done.stderr[-1500:].replace(os.linesep, "\n    "))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
