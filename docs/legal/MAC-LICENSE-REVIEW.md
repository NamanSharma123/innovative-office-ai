# License review of the Mac application: working paper

Prepared 2026-12-31 from the packaged Mac application. **Engineering facts for a license reviewer. Not legal advice, and not a completed review.** The reviewer decides each point and signs at the end. Until then check 19.24 stays open.

Sources: `security/sbom/macos-app.cdx.json` (49 components, each with its declared license) and the license texts in `third_party_licenses/`.

## 1. What the application contains

| Group | Components | Declared licenses |
|---|---|---|
| Office engine | LibreOffice 26.8.3.1, unchanged, with the vendor's signature | MPL-2.0; parts under LGPL, GPL and other terms, listed in its own `LICENSE.html` |
| Python runtime | CPython 3.14.2, PyInstaller bootloader 6.22.3 | PSF-2.0; GPL-2.0-or-later with the bootloader exception |
| Python packages | 30 | MIT, BSD, Apache-2.0, PSF-2.0, ZPL-2.1, MIT-CMU |
| Recognition libraries | Tesseract, Leptonica, libarchive, OpenSSL, zstd, lz4, libb2, giflib, jpeg-turbo | Apache-2.0, BSD, CC0-1.0, MIT, IJG, Zlib; zstd is BSD-3-Clause or GPL-2.0-only, at our choice |
| Interface | react, react-dom, scheduler | MIT |
| Data | OPUS-MT translation models; English and Hindi recognition data | CC BY 4.0; Apache-2.0 |

Not inside the Mac application: the Intel OpenMP runtime and the Microsoft C++ runtime. Those questions belong to the Windows package.

## 2. Points for the reviewer

| # | Question | What the application does today | Proposal |
|---|---|---|---|
| L1 | MPL-2.0 and LGPL ask that recipients can get the source of LibreOffice | The engine is unchanged and carries its own license files. The application does **not** yet tell the user where the source is | Add a notice naming the exact version and where its source is. Decide whether the company must keep its own copy of that source |
| L2 | Do the GPL-licensed parts that LibreOffice lists affect our own code? | The engine is a separate folder. Our helper program `ioai-office` loads its library through the LibreOfficeKit interface | Reviewer to decide. The helper is the point to look at, because it runs in the same process as the engine |
| L3 | PyInstaller bootloader is GPL with an exception | Used unchanged | Confirm that the exception covers a proprietary application |
| L4 | zstd offers two licenses | Used unchanged | Record that we choose BSD-3-Clause |
| L5 | CC BY 4.0 asks for attribution of the translation models | Attribution is shown on the Translator page and in the notices | Confirm that the wording is enough, including that the models were converted to another format |
| L6 | Apache-2.0 asks that NOTICE files are passed on | Texts that the packages ship are collected | Confirm that nothing is missing |
| L7 | `proxy-tools`, `pyobjc-core` and two PyObjC packages ship no license text | Their metadata, which names MIT, is included | Accept this, or ask the authors for the text |
| L8 | Fonts inside LibreOffice | Unchanged, under the terms the engine lists | Confirm |
| L9 | Names and logos: LibreOffice, Microsoft Office file names | The product uses its own name, logo and icons | Confirm the wording used in marketing |
| L10 | CTranslate2 has other libraries compiled into it; spdlog is visible in the file | Only the text of CTranslate2 itself is included | Collect the texts of the compiled-in libraries before release |
| L11 | Our own `LICENSE` is a draft and says "not to be distributed" | Unchanged | Final customer license needed before any release |

## 3. Decision

| | |
|---|---|
| Reviewer and qualification | |
| Date | |
| Points accepted | |
| Points to change before release | |
| Signature | |
