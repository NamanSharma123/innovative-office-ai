"""Offline English-Hindi translation (CTranslate2 with OPUS-MT models, CC BY 4.0). ADR 0007.

The models are an optional add-on. A direction exists only if every one of its files is exactly the file listed here, so
a changed, partial or substituted model is never loaded. Nothing is downloaded. The worker function runs in a separate,
memory-limited process. Its input is text the user typed or pasted or, on macOS inside the verified worker boundary, a
TXT or DOCX the user picked (`translate_document`). Only its paragraphs and a few fixed formats are taken.
"""

import hashlib
import json
import os
import re
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jobs.registry import JobFailed

MAX_TEXT = 5_000
MAX_OUTPUT = 4 * MAX_TEXT
DOCUMENT_SUFFIXES = (".txt", ".docx")
MAX_DOCUMENT_TEXT = 20_000
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
_CHUNK_WORDS = 60
_BATCH = 8

# Converted on 2026-12-07 from the published releases named in docs/adr/0007-offline-translation.md.
_CONFIG = "95dabd564e6abdb470e95f9106766647d8dc59e1bc2a1517d292c0cee5ca5812"
MODELS: dict[str, dict[str, str]] = {
    "en-hi": {
        "config.json": _CONFIG,
        "model.bin": "626a7a6373910c37d389b79154859c64711eff7a9d918041f10064101f71b304",
        "shared_vocabulary.json": "6a534c29b44f83ace556f3ec0f48109f98b19949994ed96b549d8c341f6b15fc",
        "source.spm": "fd4e951487aed00bae6a6c2ee4ef5d8d1db05fd098b19b608046c9334b58d24d",
        "target.spm": "f5529d3a72f8c1d5f7e357f1b6fd30e3cf58f6e1ba0401db135a118ac92f4a76",
    },
    "hi-en": {
        "config.json": _CONFIG,
        "model.bin": "b25d238347addc64430a7dcff4a5c64ccd6a6ee35756eaf7255a6694dc4fcc01",
        "shared_vocabulary.json": "4ff1d518ca23416b26d41d364d8a2335e17024b0fded9562a73d4b843038f4fa",
        "source.spm": "dd20c408ec4568361d32b41080e3f6fa5b82895135bd25c2747b2c145e42d07b",
        "target.spm": "5e29ae4dc88885934c6c9de3aa93755484485d8b4eb545ee5f46821621c11671",
    },
}

_verified: dict[tuple[str, str], tuple[tuple[int, int], ...]] = {}
_verified_lock = threading.Lock()


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def verified(folder: Path, direction: str) -> bool:
    """True if every file of the direction is the pinned one. Re-hashed only when a size or time changes."""
    expected = MODELS.get(direction)
    if expected is None:
        return False
    try:
        paths = [folder / direction / name for name in expected]
        if any(path.is_symlink() or not path.is_file() for path in paths):
            return False
        seen = tuple((path.stat().st_size, path.stat().st_mtime_ns) for path in paths)
        key = (str(folder), direction)
        with _verified_lock:
            if _verified.get(key) == seen:
                return True
        if any(_digest(path) != digest for path, digest in zip(paths, expected.values(), strict=True)):
            return False
    except OSError:
        return False
    with _verified_lock:
        _verified[key] = seen
    return True


# A full stop after these does not end a sentence.
_ABBREVIATIONS = frozenset({"rs", "mr", "mrs", "ms", "dr", "no", "st", "smt", "shri", "prof", "sh", "vs", "etc"})
_BOUNDARY = re.compile(r"(?<=[.!?।])\s+")


def sentences(line: str) -> list[str]:
    """Splits one line, because the models translate single sentences. Very long runs are cut by words."""
    parts: list[str] = []
    for piece in _BOUNDARY.split(line.strip()):
        previous = parts[-1] if parts else ""
        last = previous.rsplit(None, 1)[-1].rstrip(".").casefold() if previous else ""
        joined = previous.endswith(".") and (last in _ABBREVIATIONS or len(last) == 1 or piece[:1].islower()
                                             or piece[:1].isdigit())
        if joined:
            parts[-1] = f"{previous} {piece}"
        elif piece:
            parts.append(piece)
    chunks: list[str] = []
    for part in parts:
        words = part.split()
        chunks.extend(" ".join(words[start:start + _CHUNK_WORDS]) for start in range(0, len(words), _CHUNK_WORDS))
    return chunks


_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def numbers(text: str) -> list[str]:
    """The numbers in a text, written the same way whatever digits or separators were used."""
    plain = re.sub(r"(?<=\d),(?=\d)", "", text.translate(_DEVANAGARI_DIGITS))
    return sorted(re.findall(r"\d+(?:\.\d+)?", plain))


def _lines(folder: Path, direction: str, lines: list[str], workdir: Path, report: Callable[[int], None]) -> list[str]:
    """Translates line by line, so paragraphs and empty lines stay where they were."""
    # A contained worker gets only a staged copy of this direction. Rebuild the expected
    # layout inside the private job directory and recheck all five digests there.
    if folder == workdir / "folder-models" and direction in MODELS:
        # Renamed in place: the Linux sandbox refuses to move anything between two folders.
        folder.rename(workdir / direction)
        folder = workdir
    if not verified(folder, direction):
        raise JobFailed("translation_unavailable")
    if sys.platform in ("linux", "win32"):
        # Intel's own library, chosen by itself on Intel processors, can need more memory than the worker may use.
        os.environ.setdefault("CT2_USE_MKL", "0")
    import ctranslate2  # type: ignore[import-untyped]
    import sentencepiece

    model = folder / direction
    translator = ctranslate2.Translator(str(model), device="cpu", compute_type="int8", intra_threads=4)
    source = sentencepiece.SentencePieceProcessor(model_proto=(model / "source.spm").read_bytes())
    target = sentencepiece.SentencePieceProcessor(model_proto=(model / "target.spm").read_bytes())
    split = [sentences(line) for line in lines]
    flat = [sentence for line in split for sentence in line]
    done: list[str] = []
    for start in range(0, len(flat), _BATCH):
        batch = [source.encode(sentence, out_type=str) for sentence in flat[start:start + _BATCH]]
        results = translator.translate_batch(batch, beam_size=4, max_decoding_length=256)
        done.extend(target.decode(result.hypotheses[0]) for result in results)
        report(min(99, (start + len(batch)) * 100 // len(flat)))
    remaining = iter(done)
    return [" ".join(next(remaining) for _ in line) for line in split]


def _write(params: dict[str, Any], result: dict[str, Any]) -> None:
    (Path(str(params["staging"])) / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def translate(params: dict[str, Any], workdir: Path, report: Callable[[int], None]) -> dict[str, Any]:
    """Worker target. `params`: models (folder), direction, text, staging (where result.json is written)."""
    text = str(params["text"])
    if len(text) > MAX_TEXT:
        raise JobFailed("input_too_large")
    lines = text.replace("\r\n", "\n").split("\n")
    done = _lines(Path(str(params["models"])), str(params["direction"]), lines, workdir, report)
    output = "\n".join(done)[:MAX_OUTPUT]
    _write(params, {"text": output, "numbers_differ": numbers(text) != numbers(output)})
    return {"lines": len(lines)}


def translate_document(params: dict[str, Any], workdir: Path, report: Callable[[int], None]) -> dict[str, Any]:
    """Worker target for a picked file. Refuses a long document rather than translating only part of it."""
    from engine.extract import paragraphs

    found = paragraphs(Path(str(params["source"])), MAX_DOCUMENT_TEXT)
    lines = [line for line, _ in found]
    text = "\n".join(lines)
    output = _lines(Path(str(params["models"])), str(params["direction"]), lines, workdir, report)
    # One output line for each paragraph, so the formats still fit.
    output = [" ".join(line.split()) for line in output]
    _write(params, {"text": "\n".join(output), "numbers_differ": numbers(text) != numbers("\n".join(output)),
                    "source": text, "formats": [style for _, style in found]})
    return {"lines": len(lines)}
