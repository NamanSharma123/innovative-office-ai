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
