# ADR 0007: Offline English-Hindi translation
Status: **Implemented.** 2026-12-07. Owner approval of this date: a bounded trial of one lightweight offline translation runtime and one commercially compatible Hindi-English model. Translation quality has **not** been judged by a Hindi reader.

## Decision
CTranslate2 4.9.2 (MIT) and SentencePiece 0.2.3 (Apache-2.0), with NumPy 2.5.5 and PyYAML 6.0.4 as their dependencies, all pinned with hashes. Two OPUS-MT models (Helsinki-NLP), one per direction, CPU only, int8.

The runtime is part of the application. The models are a **separate optional add-on** (`InnovativeOfficeAI-translation-en-hi.zip`, `Install-Translation.ps1`). Without them the Translator screen says they are not installed. Nothing is downloaded by the product.

## Model sources
Licence file inside both releases: CC BY 4.0 (commercial use and redistribution allowed with attribution). Attribution is shown on the Translator screen and in the add-on's `ATTRIBUTION.txt`. This reading of the licence is not legal advice.

| Direction | Release | Download SHA-256 |
|---|---|---|
| English to Hindi | https://object.pouta.csc.fi/Tatoeba-MT-models/eng-hin/opus+bt-2021-04-10.zip | `48801b2a15e2ab9985e78154a1544a757895dbc339806cdccf06c1faf4e35a47` |
| Hindi to English | https://object.pouta.csc.fi/OPUS-MT-models/hi-en/opus-2019-12-18.zip | `24228662b66469e64abdeb5c66e584c715d77655cb72c85275f9d83aa081b0a2` |

**2027-01-01: the publisher replaced both archives on 2026-12-28.** New SHA-256: English to Hindi `3988f1d0a82aaeed4e4bf0ca914312cf8f37008be3c3f0a8d67f83cdbf8d1121`, Hindi to English `8e8279b46a1803235b79402562d3af9ad356405648d2411beb7ed6043e05a9c9`. Both were converted again: every file pinned in `engine/translate.py` came out identical (`config.json` and `shared_vocabulary.json` after giving them Windows line ends), so the models did not change. The archives now say "Apache-2.0 OR CC-BY-4.0" and carry both texts. What the product ships and shows is still the CC BY 4.0 notice; the license reviewer should see this. `scripts/dev/fetch_language_files.py` repeats the download, check and conversion.

Change made here: conversion to the CTranslate2 int8 format (81 MB each). The SHA-256 of every converted file is in `engine/translate.py`.

## Design
- A direction is offered only if every one of its files matches the pinned SHA-256 and is a regular file. A changed, partial or substituted model is not loaded.
- Translation runs in its own process inside a job object (1 GiB memory, process and time limits). It is **not** an AppContainer: its input is text the user typed or pasted (at most 5000 characters), and the only files it parses are the pinned ones. Anyone able to replace the application's own files is outside this boundary.
- The user's text and the result are held in memory (last five results). The database stores a random reference only. The result passes through a private temporary folder that is removed after the job.
- The screen says the result is a machine draft, and warns when the numbers in the result differ from the numbers in the source.
- CTranslate2's wheel includes NVIDIA's cuDNN loader (`cudnn64_9.dll`). It is removed from the package; only the CPU is used. It also includes Intel's OpenMP runtime (`libiomp5md.dll`), which is shipped. **Its redistribution terms have not been reviewed.**

## Measured (this computer only)
`reports/translation-trial-20261207/trial.json`: model load 429 / 318 ms; median per sentence 76 / 52 ms; peak memory 156 / 168 MB (English-Hindi / Hindi-English). Real window (`reports/translate-ui/`): 1.44 s and 0.93 s including process start.

## Quality limits found
Both models are old and small; published BLEU on newstest2014 is 17.4 (en-hi) and 13.6 (hi-en), which is low. On office sentences the trial found "contractor" turned into "lawyer" in both directions, "amount payable" turned into "salary amount", and currency lost or written as "bucks". **Do not use for contracts, money or official text without a human translator.** A better model (for example IndicTrans2) needs a separate evaluation of licence, size and memory.

## Not done
Licence entitlement for the add-on; signature on the add-on archive (the per-file pins stand in for it); review by a Hindi reader; second computer.
