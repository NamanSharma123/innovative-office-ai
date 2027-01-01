# Notices

> Draft for the owner's review. Not a legal opinion.

Innovative Office AI. Copyright (c) 2026 Innovative AI Solutions. Proprietary: see [LICENSE](LICENSE).

## What this repository contains from others
Licence texts only, in [third_party_licenses/](third_party_licenses/). Dependencies are downloaded from their publishers using the lock files; no third-party binaries, font files, model weights or language data are committed.

## What a built package contains
A package redistributes third-party software, so these obligations apply to packages, not to this source repository:

| Component | Licence | State |
|---|---|---|
| Python and npm runtime dependencies | see [third_party_licenses/INVENTORY.md](third_party_licenses/INVENTORY.md) | texts included, except `proxy-tools` |
| Inter and Manrope fonts | OFL-1.1 | text included |
| CPython, SQLite, OpenSSL, native libraries inside wheels | various | Mac: texts for CPython and OpenSSL in [third_party_licenses/macos/](third_party_licenses/macos/INVENTORY.md), wheel texts in the package; SQLite is in the public domain and has no text here. Windows and Ubuntu: **texts not collected** |
| Tesseract and the libraries beside it | Apache-2.0 and various | Mac: texts included, terms not legally reviewed. Windows and Ubuntu: **libraries not verified: distribution blocked** |
| Intel OpenMP runtime (with CTranslate2; not in the Mac application) | Intel terms | **not reviewed** |
| Microsoft C++ runtime (with SentencePiece and others) | Microsoft redistributable terms | not reviewed |
| English and Hindi recognition data | Apache-2.0 | text included in the package |
| OPUS-MT translation models, Helsinki-NLP (optional add-on) | CC BY 4.0 | attribution shown in the application and in the add-on |

LibreOffice is an original vendor-signed engine in the proposed self-contained macOS development bundle (native packaging review pending); its own license texts must remain included. Windows engine and WebView2 packaging follow their existing separate build and installer process. Redistribution review, including corresponding source obligations where applicable, is still required before release.

The company logo (`apps/frontend/src/assets/logo.png`) is the property of Innovative AI Solutions.

The Mac application contains its own component list, `IOAI-Notices/components.cdx.json`, made from the files that are really in it. It is an engineering list, not a legal review. The open questions for a reviewer are in [docs/legal/MAC-LICENSE-REVIEW.md](docs/legal/MAC-LICENSE-REVIEW.md).
