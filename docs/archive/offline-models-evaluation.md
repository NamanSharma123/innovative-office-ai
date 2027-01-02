# Offline translation and assistant: options (2026-12-05)
Nothing was downloaded or installed. From web-search summaries and general knowledge; **re-check every licence on the
exact repository before approval**. RAM and speed are estimates, NOT MEASURED. Target: 7.7 GB RAM, CPU only.

## Translation, English and Hindi
| Option | Size on disk | Licence found | Notes |
|---|---|---|---|
| Opus-MT `en-hi` and `hi-en` (Helsinki-NLP) | not confirmed; typically a few hundred MB each | `en-hi` card: Apache-2.0; other builds say CC BY 4.0; `hi-en` check | Smallest; quality on office text unknown |
| IndicTrans2 distilled 200M (AI4Bharat), one model per direction | about 3.2 GB listed for En-Indic | MIT on the Indic-En card; En-Indic check; download is gated | Built for Indian languages; likely better Hindi; heavier |

Runtime: CTranslate2 (believed MIT, not verified here) plus a tokenizer library. Estimate: under 2 GB RAM with int8.

## Writing assistant and summaries
| Option | Size (Q4_K_M) | Licence found | Notes |
|---|---|---|---|
| Qwen2.5 1.5B Instruct | about 1.0-1.1 GB | Apache-2.0 (verify on the Instruct repo) | Fits 8 GB; Hindi quality likely weak |
| Qwen2.5 3B Instruct | about 1.9-2.1 GB | **Qwen research licence: not for commercial use without agreement** | Do not ship |

Runtime: llama.cpp (believed MIT, not verified here). Estimate: 2-3 GB RAM for 1.5B; slow on CPU for long documents.

## Recommendation, needs approval
Trial CTranslate2 with Opus-MT first (smallest), compare against IndicTrans2 on the same sentences, measure RAM, time
and quality with a Hindi reader. Defer the assistant until translation is measured. Approvals needed: the two runtime
dependencies, one model download, and licence confirmation.

Sources: https://huggingface.co/ai4bharat/indictrans2-indic-en-dist-200M ,
https://huggingface.co/ai4bharat/indictrans2-en-indic-dist-200M , https://huggingface.co/Helsinki-NLP/opus-mt-en-hi ,
https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/tree/main ,
https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF

## Update 2026-12-07
Translation was trialled and built with CTranslate2 and OPUS-MT: see `docs/adr/0007-offline-translation.md` for the
verified licences, hashes, measurements and quality limits. IndicTrans2 was not downloaded or compared.
The writing assistant and summaries have **not** been evaluated: no language-model runtime or model was downloaded.

## Writing assistant: assessment before download (2026-12-08)
Nothing downloaded. Licence and size lines below were read on the pages named; RAM and speed are estimates.

| | Recommended | Alternative |
|---|---|---|
| Model | Qwen3.5-2B, Q4_K_M GGUF (unsloth conversion) | Gemma 4 E2B-it, Q4_K_M |
| Download | 1.28 GB | about 3.1 GB (search result, repository listing not opened) |
| Licence on the model page | apache-2.0 | apache-2.0; the page also links a separate Gemma 4 licence document, **not read** |
| Hindi | "201 languages"; Hindi not named on the page: **must be measured** | "140+ languages" in pre-training: must be measured |
| Estimated working memory | 2 to 2.5 GB | 4 GB or more: too large for a 7.7 GB computer |

Runtime: llama.cpp, MIT (`LICENSE` read), official Windows x64 CPU zip of about 25 MB (secondhand figure; the asset
list did not load). It runs as a local child process; it must use no network, which the parser container can enforce.

- **Integrity:** pin SHA-256. Model `Qwen3.5-2B-Q4_K_M.gguf`:
  `aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223`. Runtime: record the release tag and hash at
  download and check both in the pack build.
- **Redistribution:** Apache-2.0 and MIT allow commercial redistribution with the licence texts and notices. The GGUF is
  a third party's conversion of the publisher's weights: legal review before any distribution. Training-data rights are
  not covered by this assessment.
- **Machine limit:** this computer had about 0.1 GB of free memory on 2026-12-08; measurements need other programs closed.

Sources: https://huggingface.co/Qwen/Qwen3.5-2B , https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/main ,
https://github.com/ggml-org/llama.cpp/blob/master/LICENSE , https://huggingface.co/google/gemma-4-E2B-it

## Writing assistant: downloaded, built and measured (2026-12-08)
The recommended option was approved, downloaded and built. Pins, licences, design, measurements and quality limits are
in `docs/adr/0008-offline-writing-assistant.md`; they replace the estimates above (peak memory measured about 1.9 GB;
runtime archive 25.6 MB). Gemma 4 E2B was not downloaded or compared.
