"""Builds the UNSIGNED internal alpha package for Windows. Nothing is uploaded or distributed.

Prerequisites: `npm run build` in apps/frontend; the packaging environment holds runtime.lock and packaging.lock;
Tesseract is installed in Program Files; the folder of extra language data holds hin.traineddata and LICENSE
(IOAI_LANGUAGE_DATA, a build-time setting only). Run with the packaging environment:
    .venv-packaging\\Scripts\\python.exe scripts\\packaging\\build_alpha.py
Output: build/alpha/InnovativeOfficeAI-<version>-alpha-win64/ and the same as a .zip, with SHA256SUMS.txt inside.
"""

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build" / "alpha"
HERE = Path(__file__).resolve().parent
APP = "InnovativeOfficeAI"
# Development and test code that must not ship.
EXCLUDED = (
    "config.settings.development", "config.settings.engineering", "config.settings.schema", "drf_spectacular",
    "pytest", "_pytest", "mypy", "mypy_django_plugin", "mypy_drf_plugin", "django_stubs_ext", "ruff", "coverage",
    "django.contrib.admin", "tkinter",
    # Only CTranslate2's model converters import these; the product loads converted models.
    "torch", "transformers",
)


def version() -> str:
    sys.path.insert(0, str(ROOT / "apps" / "backend"))
    from core import __version__

    return __version__


def version_file(text: str) -> Path:
    numbers = ", ".join((*text.split("."), "0"))
    path = BUILD / "version_info.txt"
    path.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({numbers}), prodvers=({numbers})),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Innovative AI Solutions'),
    StringStruct('FileDescription', 'Innovative Office AI (internal alpha, unsigned)'),
    StringStruct('FileVersion', '{text}'),
    StringStruct('ProductName', 'Innovative Office AI'),
    StringStruct('ProductVersion', '{text}-alpha')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""",
        encoding="utf-8",
    )
    return path


def module_names(folder: Path, package: str) -> list[str]:
    """Modules named in strings (settings, URLs, job targets) are invisible to import analysis."""
    names = []
    for path in sorted((folder / package).rglob("*.py")):
        parts = list(path.relative_to(folder).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        name = ".".join(parts)
        if name not in EXCLUDED and path.name != "uno_worker.py":
            names.append(name)
    return names


def add_runtime(inside: Path) -> None:
    """Windows only. PyInstaller leaves out the renamed C++ runtime that SentencePiece's loader needs, and translation
    then fails in the packaged program alone: the folder is copied whole."""
    libraries = Path(next(iter(find_spec("sentencepiece").submodule_search_locations))).parent / "sentencepiece.libs"
    if not any(libraries.glob("*.dll")):
        raise RuntimeError("The C++ runtime of SentencePiece is missing")
    shutil.copytree(libraries, inside / "sentencepiece.libs", dirs_exist_ok=True)


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


LANGUAGE_DATA = Path(os.environ.get("IOAI_LANGUAGE_DATA", r"D:\InnovativeOfficeAI_Data\models\tessdata"))


def native_closure(program: Path) -> list[Path]:
    """tesseract.exe and only the libraries beside it that it (directly or indirectly) imports."""
    import pefile

    present = {path.name.lower(): path for path in program.glob("*.dll")}
    chosen: dict[str, Path] = {}
    pending = [program / "tesseract.exe"]
    while pending:
        image = pefile.PE(str(pending.pop()), fast_load=True)
        image.parse_data_directories(directories=[1, 13])
        kinds = ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT")
        for entry in [item for kind in kinds for item in getattr(image, kind, [])]:
            name = entry.dll.decode().lower()
            if name in present and name not in chosen:
                chosen[name] = present[name]
                pending.append(present[name])
        image.close()
    return [program / "tesseract.exe", *(chosen[name] for name in sorted(chosen))]


def add_recognition(internal: Path, package: Path, language_data: Path = LANGUAGE_DATA) -> None:
    """Puts Tesseract, English and Hindi data, and a record of exactly what was copied into the package."""
    from engine.ocr import APP_LANGUAGE_DATA, find_tesseract

    program = find_tesseract()
    if program is None:
        raise SystemExit("Tesseract is not installed in a protected folder")
    hindi = language_data / "hin.traineddata"
    if not hindi.is_file() or sha256(hindi) != APP_LANGUAGE_DATA["hin"]:
        raise SystemExit("the Hindi language data is missing or not the pinned file")
    target = internal / "tesseract"
    (target / "tessdata").mkdir(parents=True)
    files = native_closure(program)
    for source in files:
        shutil.copyfile(source, target / source.name)
    shutil.copyfile(program / "tessdata" / "eng.traineddata", target / "tessdata" / "eng.traineddata")
    (internal / "language-data").mkdir(exist_ok=True)
    shutil.copyfile(hindi, internal / "language-data" / "hin.traineddata")
    notices = package / "third_party_licenses" / "tesseract"
    notices.mkdir(parents=True)
    shutil.copyfile(program / "doc" / "LICENSE", notices / "TESSERACT-LICENSE")
    shutil.copyfile(program / "doc" / "AUTHORS", notices / "TESSERACT-AUTHORS")
    shutil.copyfile(language_data / "LICENSE", notices / "tessdata_fast-LICENSE")
    copied = [*sorted(target.rglob("*")), internal / "language-data" / "hin.traineddata"]
    (notices / "NATIVE-FILES.txt").write_text(
        "Copied from an installed Tesseract build. DISTRIBUTION BLOCKED: the licence texts of the libraries beside\n"
        "tesseract.exe are not included and have NOT been verified; no security advisory review of them has been done."
        "\n\n"
        + "".join(f"{sha256(p)}  {p.relative_to(internal).as_posix()}\n" for p in copied if p.is_file()),
        encoding="utf-8", newline="\n",
    )


def check_no_developer_code(work: Path) -> None:
    """The fixtures-only test mode and the audit tools must never be part of the program."""
    listed = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in work.rglob("*.toc"))
    if "ioai_launcher" not in listed:
        raise SystemExit("the build's module list could not be read")
    found = [name for name in ("pdf_fixtures", "pdf_dev_mode", "ocr_dev_mode", "desktop_audit") if name in listed]
    if found:
        raise SystemExit(f"developer code in the build: {found}")


TRANSLATION_MODELS = Path(
    os.environ.get("IOAI_TRANSLATION_MODELS", r"D:\InnovativeOfficeAI_Data\models\translation\ct2")
)


def translation_pack() -> None:
    """The optional add-on, kept out of the application package (contract: optional model packs)."""
    from engine.translate import MODELS, verified

    if not all(verified(TRANSLATION_MODELS, name) for name in MODELS):
        print("translation pack NOT BUILT: the pinned model files are not on this computer")
        return
    archive = BUILD / f"{APP}-translation-en-hi.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        sums = []
        for direction, files in MODELS.items():
            for name in (*files, "LICENSE", "README.md"):
                source = TRANSLATION_MODELS / direction / name
                target.write(source, f"translation-models/{direction}/{name}")
                sums.append(f"{sha256(source)}  {direction}/{name}")
        # The installer checks the copy against this list before it replaces anything.
        target.writestr("SHA256SUMS.txt", "".join(f"{line}\n" for line in sums))
        target.write(HERE / "alpha" / "Install-Translation.ps1", "Install-Translation.ps1")
        target.writestr("ATTRIBUTION.txt", (
            "English-Hindi translation models: OPUS-MT, Language Technology Research Group at the University of\n"
            "Helsinki (Helsinki-NLP). Licence: Creative Commons Attribution 4.0 International (CC BY 4.0), included\n"
            "with each model. Source releases: Tatoeba-MT-models eng-hin opus+bt-2021-04-10 and OPUS-MT-models\n"
            "hi-en opus-2019-12-18. Changed here only by conversion to the CTranslate2 int8 format.\n"
        ))
    print(f"translation pack {archive.stat().st_size / 1e6:.1f} MB, sha256 {sha256(archive)}")


ASSISTANT_MODELS = Path(os.environ.get("IOAI_ASSISTANT_DIR", r"D:\InnovativeOfficeAI_Data\models\assistant"))


def test_manifest(spec: object, source: Path) -> bytes:
    """A model-pack manifest signed with a throwaway key made for this build and then discarded.

    The application trusts no key yet, so it reports such a manifest as "untrusted"; it is here so the packaging and the
    verification path are exercised end to end. The production key is held offline by the owner and never used here.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from core import signed
    from engine import model_manifest

    private = Ed25519PrivateKey.generate()
    payload = json.dumps(
        {"model_id": spec.id, "licence": spec.licence, "files": spec.files}, sort_keys=True  # type: ignore[attr-defined]
    ).encode()
    return json.dumps({
        "format": 1, "key_id": "throwaway-" + hashlib.sha256(payload).hexdigest()[:8],
        "payload": base64.b64encode(payload).decode(),
        "signature": base64.b64encode(private.sign(signed.message(model_manifest.PURPOSE, payload))).decode(),
    }).encode()


def model_pack(lite: bool) -> None:
    """An optional model add-on: one model, the runtime and their licences. Never part of the application."""
    from engine import assistant, assistant_models, model_manifest

    spec = assistant_models.LITE if lite else assistant_models.STANDARD
    folder = spec.folder(ASSISTANT_MODELS)
    label = "lite" if lite else "standard"
    if assistant.installed(folder, spec.files) != "ready":
        print(f"{label} assistant pack NOT BUILT: the pinned model and runtime files are not on this computer")
        return
    notices = (spec.licence_file, "LICENSE-llama.cpp.txt", "runtime/LICENSE-LLVM-OpenMP", "SOURCES.txt")
    archive = BUILD / f"{APP}-assistant-{'lite-qwen3.5-0.8b' if lite else 'qwen3.5-2b'}.zip"
    inner = "assistant-models-lite" if lite else "assistant-models"
    manifest = test_manifest(spec, folder)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        sums = []
        for name in (*spec.files, *notices):
            source = folder / name
            # The model barely compresses, so it is stored as it is.
            target.write(source, f"{inner}/{name}", compress_type=zipfile.ZIP_STORED if name == spec.file else None)
            sums.append(f"{sha256(source)}  {name}")
        target.writestr(f"{inner}/{model_manifest.FILE_NAME}", manifest)
        sums.append(f"{hashlib.sha256(manifest).hexdigest()}  {model_manifest.FILE_NAME}")
        target.writestr("SHA256SUMS.txt", "".join(f"{line}\n" for line in sums))
        target.write(HERE / "alpha" / "Install-Assistant.ps1", "Install-Assistant.ps1")
        target.writestr("ATTRIBUTION.txt", (
            f"Model: {spec.name} by the Qwen team, {spec.licence}; Q4_K_M GGUF conversion published by Unsloth.\n"
            "Runtime: llama.cpp (ggml-org) release b13056, MIT; LLVM OpenMP, Apache-2.0 with LLVM exceptions.\n"
            f"Licence texts are in {inner}. The manifest is signed with a throwaway test key: the application reports\n"
            "it as untrusted until the company's production key is supplied. DISTRIBUTION BLOCKED until reviewed:\n"
            "notices of the libraries compiled into the llama.cpp release have NOT been collected or verified.\n"
        ))
    print(f"{label} assistant pack {archive.stat().st_size / 1e6:.1f} MB, sha256 {sha256(archive)}")


def trusted_keys(source: Path) -> bytes:
    """Public keys to trust for licences, updates and model packs. Anything else in the file stops the build."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_public_key

    keys = json.loads(source.read_bytes())
    if not isinstance(keys, dict) or not keys:
        raise SystemExit("the key file must be {\"key id\": \"Ed25519 public key in PEM form\"}")
    raw = {}
    for name, value in keys.items():
        # PEM says what it holds. A bare 32-byte value could as easily be the private key.
        if not isinstance(value, str) or not value.startswith("-----BEGIN PUBLIC KEY-----"):
            raise SystemExit(f"{name} is not a PEM public key")
        public = load_pem_public_key(value.encode())
        if not isinstance(public, Ed25519PublicKey):
            raise SystemExit(f"{name} is not an Ed25519 key")
        raw[name] = base64.b64encode(public.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    return json.dumps(raw, indent=1).encode()


def write_build_info(internal: Path) -> None:
    """Records the exact source commit and whether the tree was clean, so the application can say what it is."""
    def git(*arguments: str) -> str:
        return subprocess.run(["git", *arguments], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()  # noqa: S603, S607

    commit = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    (internal / "build_info.json").write_text(json.dumps({
        "commit": commit, "dirty": dirty, "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }), encoding="utf-8")
    print(f"build identity: {commit[:7]}{' (uncommitted changes in the tree)' if dirty else ''}")


def main() -> int:
    # The app falls back to the old embedded editor when the private engine is missing, and says nothing about it.
    print("NOTE: this package has the OLD Writer/Sheets/Slides editor (embedded LibreOffice window). It does not include\n"
          "the new live editor and ribbon. For those, build with scripts/packaging/desktop_preview.py (see AI.md, section 4).",
          file=sys.stderr, flush=True)
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--trusted-keys", type=Path, help="public keys to include; without it nothing can be imported")
    chosen = options.parse_args().trusted_keys
    keys = trusted_keys(chosen.resolve()) if chosen else None
    ui = ROOT / "apps" / "frontend" / "dist"
    if not (ui / "index.html").is_file():
        raise SystemExit("build the frontend first")
    BUILD.mkdir(parents=True, exist_ok=True)
    release = version()
    name = f"{APP}-{release}-alpha-win64"
    icon = BUILD / "app.ico"
    subprocess.run([sys.executable, "-I", str(HERE / "make_icon.py"), str(icon)], check=True)  # noqa: S603
    backend, desktop = ROOT / "apps" / "backend", ROOT / "apps" / "desktop"
    hidden = [
        *(m for package in ("config", "core", "engine", "jobs") for m in module_names(backend, package)),
        *module_names(desktop, "ioai_launcher"),
    ]
    arguments = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
        # A console that is hidden at once keeps the standard streams the worker protocol needs.
        "--console", "--hide-console", "hide-early",
        "--name", APP, "--icon", str(icon), "--version-file", str(version_file(release)),
        "--distpath", str(BUILD / "dist"), "--workpath", str(BUILD / "work"), "--specpath", str(BUILD),
        # DRF and Django load many modules from names in settings.
        "--collect-submodules", "rest_framework",
        "--collect-submodules", "django.db.backends.sqlite3",
        # PDFium is a data file beside its Python bindings.
        "--collect-all", "pypdfium2", "--collect-all", "pypdfium2_raw",
        # The translation engine and tokenizer keep their native libraries beside their Python files.
        "--collect-all", "ctranslate2", "--collect-all", "sentencepiece",
        "--paths", str(backend), "--paths", str(desktop),
        "--add-data", f"{ui}{os.pathsep}ui",
        # LibreOffice's own Python runs this file, so it must exist as source.
        "--add-data", f"{backend / 'engine' / 'uno_worker.py'}{os.pathsep}engine",
        # Copied into each embedded editor's profile and run by LibreOffice's Python (ADR 0009).
        "--add-data", f"{backend / 'engine' / 'editor_agent.py'}{os.pathsep}engine",
        *(item for module in hidden for item in ("--hidden-import", module)),
        *(item for module in EXCLUDED for item in ("--exclude-module", module)),
        str(desktop / "ioai_launcher" / "__main__.py"),
    ]
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join((str(backend), str(desktop)))}
    subprocess.run(arguments, check=True, env=environment, cwd=BUILD)  # noqa: S603
    check_no_developer_code(BUILD / "work")

    package = BUILD / name
    if package.exists():
        shutil.rmtree(package)
    shutil.copytree(BUILD / "dist" / APP, package / "app")
    write_build_info(package / "app" / "_internal")
    add_recognition(package / "app" / "_internal", package)
    # The editor-protection setup runs exactly this script (its hash is checked by the application).
    (package / "app" / "_internal" / "security").mkdir()
    shutil.copyfile(
        ROOT / "scripts" / "security" / "firewall" / "IoaiEngineFirewall.ps1",
        package / "app" / "_internal" / "security" / "IoaiEngineFirewall.ps1",
    )
    if keys:
        (package / "app" / "_internal" / "trusted-keys.json").write_bytes(keys)
        print("includes trusted public keys: " + ", ".join(json.loads(keys)))
    # The CTranslate2 wheel carries NVIDIA's cuDNN loader. The product runs on the CPU only, so it is not shipped.
    for unused in (package / "app" / "_internal").rglob("cudnn*.dll"):
        unused.unlink()
    add_runtime(package / "app" / "_internal")
    for item in ("Install.ps1", "Uninstall.ps1", "Set-EditorProtection.ps1", "README-ALPHA.txt"):
        shutil.copyfile(HERE / "alpha" / item, package / item)
    shutil.copytree(ROOT / "third_party_licenses", package / "third_party_licenses", dirs_exist_ok=True)
    shutil.copyfile(ROOT / "security" / "sbom" / "innovative-office-ai.cdx.json", package / "sbom.cdx.json")
    (package / "VERSION.txt").write_text(f"{release}-alpha (internal, unsigned)\n", encoding="utf-8")
    files = sorted(p for p in package.rglob("*") if p.is_file())
    (package / "SHA256SUMS.txt").write_text(
        "".join(f"{sha256(p)}  {p.relative_to(package).as_posix()}\n" for p in files), encoding="utf-8", newline="\n"
    )
    archive = BUILD / f"{name}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for path in sorted(p for p in package.rglob("*") if p.is_file()):
            target.write(path, Path(name) / path.relative_to(package))
    # Intermediate output; the package folder and the archive are what is kept.
    for intermediate in (BUILD / "dist", BUILD / "work"):
        shutil.rmtree(intermediate, ignore_errors=True)
    size = sum(p.stat().st_size for p in package.rglob("*") if p.is_file())
    print(f"folder {size / 1e6:.1f} MB, zip {archive.stat().st_size / 1e6:.1f} MB, {len(files) + 1} files")
    print(f"zip sha256 {sha256(archive)}")
    translation_pack()
    model_pack(lite=False)
    model_pack(lite=True)
    print(archive)
    return 0


if __name__ == "__main__":
    sys.exit(main())
