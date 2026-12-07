"""Trial of offline English-Hindi translation (CTranslate2 with OPUS-MT). Developer experiment; never packaged.

    <trial venv>\\Scripts\\python.exe -I scripts\\experiments\\translation_trial.py <ct2 folder> <report.json>

Measures load time, time per sentence and peak memory, and records what the models actually wrote for a fixed set of
office sentences, so that a Hindi reader can judge it. Network use is not measured: sockets are replaced with a function
that fails, which shows only that Python code in this process asked for none.
"""

import ctypes
import io
import json
import socket
import sys
import time
from ctypes import wintypes
from pathlib import Path

import ctranslate2
import sentencepiece

SENTENCES = {
    "en-hi": [
        "Please find the report attached.",
        "The meeting will be held on Monday at 11 AM.",
        "Kindly submit your leave application before Friday.",
        "The total amount payable is Rs. 45,000.",
        "This office will remain closed on 26 January.",
        "The contractor must complete the work within thirty days of receiving the order.",
        "Do not share your password with anyone.",
        "We regret to inform you that your request has not been approved.",
    ],
    "hi-en": [
        "कृपया संलग्न रिपोर्ट देखें।",
        "बैठक सोमवार को सुबह 11 बजे होगी।",
        "कृपया शुक्रवार से पहले अपना अवकाश आवेदन जमा करें।",
        "कुल देय राशि 45,000 रुपये है।",
        "यह कार्यालय 26 जनवरी को बंद रहेगा।",
        "ठेकेदार को आदेश प्राप्त होने के तीस दिनों के भीतर कार्य पूरा करना होगा।",
        "अपना पासवर्ड किसी को न बताएँ।",
        "हमें खेद है कि आपका अनुरोध स्वीकृत नहीं हुआ है।",
    ],
}


def peak_memory_mb() -> int:
    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ("peak", "now", "a", "b", "c", "d", "e", "f")]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    get = ctypes.windll.psapi.GetProcessMemoryInfo
    get.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD)
    current = ctypes.windll.kernel32.GetCurrentProcess
    current.restype = wintypes.HANDLE
    get(current(), ctypes.byref(counters), counters.cb)
    return int(counters.peak) >> 20


def refuse(*_args: object, **_kwargs: object) -> None:
    raise RuntimeError("the trial must not use the network")


def main(models: Path, report: Path) -> int:
    socket.socket.connect = refuse  # type: ignore[method-assign, assignment]
    socket.getaddrinfo = refuse  # type: ignore[assignment]
    result: dict[str, object] = {"ctranslate2": ctranslate2.__version__, "memory_before_models_mb": peak_memory_mb()}
    for direction, sentences in SENTENCES.items():
        folder = models / direction
        started = time.perf_counter()
        translator = ctranslate2.Translator(str(folder), device="cpu", compute_type="int8", intra_threads=4)
        source = sentencepiece.SentencePieceProcessor(model_file=str(folder / "source.spm"))
        target = sentencepiece.SentencePieceProcessor(model_file=str(folder / "target.spm"))
        load_ms = (time.perf_counter() - started) * 1000
        rows = []
        for text in sentences:
            started = time.perf_counter()
            output = translator.translate_batch([source.encode(text, out_type=str)], beam_size=4,
                                                max_decoding_length=256)
            elapsed = (time.perf_counter() - started) * 1000
            rows.append({"source": text, "output": target.decode(output[0].hypotheses[0]), "ms": round(elapsed)})
        times = sorted(row["ms"] for row in rows)
        result[direction] = {"load_ms": round(load_ms), "median_ms": times[len(times) // 2], "max_ms": times[-1],
                             "peak_memory_mb": peak_memory_mb(), "sentences": rows}
        translator.unload_model()
        del translator
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()))
