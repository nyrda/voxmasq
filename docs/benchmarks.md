# Benchmarks

How Voxmasq's speech backends, correction models, and streaming pipeline
perform on real developer dictations. Aggregate numbers live in
[benchmarks/](benchmarks/), and `python3 docs/benchmarks/charts.py` regenerates
every chart below.

## Speech backends

Across seven live-draft backends, **Sonnet 5.5** cut word error rate from
**6.2% to 2.4%** and raised fully right dictations from **69% to 88%**.
In one pass, **GPT-6.3 Astra** got **89/91** right on Codex Standard and
**87/91** on Codex Fast. Responses got **79/81** right at both speeds.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/correction-backends-dark.svg">
  <img alt="Speech backend accuracy, vocabulary, wait after stop and price for seven live-draft backends and GPT-6.3 Astra through Responses and Codex at Standard and Fast speeds." src="images/correction-backends-light.svg">
</picture>

<details><summary>Accuracy and time after stop for all nine backends</summary>

For live drafts we scored 91 recordings with Sonnet 5.5 and timed 62 paced
replays per backend. The chart shows median time to finished text, including
correction. The lighter segment shows when the draft was ready. The last
column shows the November results with GPT-6.1 Terra, the default correction
model.

| Backend | Draft WER (all / EN / DE) | Draft right | Terms spelled | Final draft (med / p90) | Finished text (med / p90) | Final WER / right | Terra WER / right |
| --- | --- | ---: | ---: | --- | --- | --- | --- |
| `gemini-api` (Transcribe Live 1) | 3.5 / 4.3 / 1.4% | 81% | 32 / 37 | 0.14 / 0.19 s | 0.82 / 0.99 s | **2.4% / 89%** | — |
| `qwen-local` (1.7B GPU) | 6.1 / 7.2 / 3.1% | 70% | 30 / 37 | 0.12 / 0.22 s | 0.82 / 1.07 s | **2.2% / 89%** | 2.0% / 88% |
| `vercel-api` (MAI-Transcribe-2) | 5.5 / 6.4 / 3.1% | 68% | 19 / 37 | 0.26 / 0.37 s | 0.88 / 1.09 s | **1.9% / 91%** | 2.0% / 90% |
| `openai-api` (GPT Live) | 5.6 / 6.5 / 3.1% | 70% | 36 / 37 | 0.87 / 0.92 s | 1.85 / 2.04 s | **2.0% / 88%** | 2.6% / 87% |
| `inworld-api` (hints) | 6.2 / 7.4 / 2.8% | 72% | 27 / 37 | 2.23 / 2.28 s | 3.25 / 3.61 s | **1.7% / 93%** | 1.5% / 93% |
| `muse-api` | 10.1 / 11.7 / 5.9% | 55% | 13 / 37 | 0.20 / 0.22 s | 0.88 / 1.04 s | **3.9% / 82%** | 3.0% / 87% |
| `voxtral-api` (Realtime 3) | 6.3 / 7.7 / 2.8% | 66% | 35 / 37 | 1.32 / 1.39 s | 2.30 / 2.49 s | **2.4% / 85%** | 2.8% / 84% |
| **Seven live drafts** | **6.2%** | **69%** | — | — | — | **2.4% / 88%** | — |
| `openai-responses` (Standard) | — | — | 32 / 32 | — | 1.59 / 1.74 s | **1.36% / 79 of 81** | — |
| `openai-responses` (Fast) | — | — | 32 / 32 | — | 1.30 / 1.70 s | **1.04% / 79 of 81** | — |
| `openai-codex` (Standard) | — | — | 36 / 37 | — | 2.81 / 3.66 s | **1.11% / 89 of 91** | — |
| `openai-codex` (Fast) | — | — | 37 / 37 | — | 2.68 / 3.41 s | **1.20% / 87 of 91** | — |

The one-pass rows count terms in the finished text. Codex used WAV on all
91 clips. Responses timings used prompt warmup on 12 paced clips. Its revised
prompt scored 81 matched clips, excluding the command-only clip missed in
the first run. Without warmup, estimated cost per 1,000 dictations is
**$6.40 Standard** or **$12.81 Fast**. [Run details](benchmarks/astra-2026-12-11.json).

- **Gemini Transcribe Live 1** has the most accurate drafts, right before
  correction in 81% of dictations, and German at 1.4% WER.
- **Inworld with hints** had the highest accuracy with Sonnet. Its draft
  took 2.23 s to finalize after stop.
- **OpenAI GPT Live Transcribe** spelled 36 of 37 vocabulary terms right.
- **Mistral Realtime 3** spelled 35 of 37 terms right with context bias, but its
  remaining errors are plausible real words (such as *"rewrites"* for
  *"revises"*) that a text-only correction model cannot spot.

</details>

<details><summary>Local Qwen3-ASR 1.7B vs 0.6B, GPU vs CPU resources</summary>

Measured October 31 on an AMD RX 7900 XT and Ryzen 7 5800X3D (8 cores, AVX2),
corrected with Sonnet 5.5:

| Metric | 1.7B GPU | 0.6B GPU | 0.6B CPU | 1.7B CPU |
| --- | --- | --- | --- | --- |
| Draft WER (all / EN / DE) | 6.1 / 7.2 / 3.1% | 10.2 / 12.4 / 4.1% | 9.7 / 11.9 / 3.5% | 6.1 / 7.4 / 2.4% |
| Draft / corrected fully right | 70% / 86% | 63% / 85% | 63% / 85% | 71% / — |
| Corrected WER | 2.7% | 5.3% | 4.5% | — |
| Ready after stop (med / p90) | 0.13 / 0.23 s | 0.10 / 0.17 s | 0.74 / 1.31 s | 2.60 / 3.92 s |
| Processing per second of audio | 0.11 s | 0.08 s | 0.51 s | 1.24 s |
| CPU cores busy (mean / max) | 0.05 / 0.07 | 0.04 / 0.08 | 3.5 / 4.6 | 6.5 / 7.1 |
| RAM / VRAM | 0.5 / 2.8 GB | 0.3 / 1.4 GB | 1.5 GB / none | 3.0 GB / none |

`0.6b` on CPU keeps up easily on an 8-core desktop CPU, while `1.7b` on CPU
runs slower than real time (1.24×). Most extra 0.6B errors come from three
English clips it drifted into German.

</details>

<details><summary>Why batch models and other tested ASR models are not shipped</summary>

- **Whisper large-v3 / turbo, Parakeet TDT, Cohere ASR, Liquid LFM3-Audio-2B:**
  batch-only (no streaming while you speak), adding multi-second waits after
  stop.
- **VibeVoice ASR 1.5B (18.4% WER), Nemotron 3.5 streaming (19.1%), ARK-ASR
  0.6B/3B (10.8% / 26.9%):** weak multilingual or technical accuracy.
- **Voxtral local (removed):** 8.9% draft WER (12.9% with custom terms) vs
  `qwen-local`'s 6.1% with spelling hints.

</details>

## Local hardware

Local `qwen-local` adapts automatically to your GPU or CPU. Discrete desktop
GPUs run the **1.7B** model near-instantly (~0.08 to 0.33 s after stop), while
**0.6B** stays under half a second on handhelds and older AMD integrated GPUs
and under a second on an 8-core desktop CPU.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/local-hardware-dark.svg">
  <img alt="Local Qwen3-ASR wait after stop by hardware: RX 7900 XT 1.7B at 0.10 s median (0.12 s p90), NVIDIA RTX 5060 Ti 1.7B at 0.08 s and 0.6B at 0.06 s, NVIDIA RTX 4060 Ti 1.7B at 0.15 s and 0.6B at 0.13 s, Intel Arc A770 1.7B at 0.33 s and 0.6B at 0.19 s, Steam Deck 0.6B at 0.42 s and 1.7B at 0.85 s, AMD Radeon Vega iGPU 0.6B at 0.46 s and 1.7B at 1.16 s, and Ryzen 7 5800X3D CPU 0.6B at 0.74 s." src="images/local-hardware-light.svg">
</picture>

<details><summary>Per-device measurements, long recordings, and runtime paths</summary>

AMD and Intel GPU rows below were timed locally on each machine across four
public 39C3 excerpts (4 to 7 s, English and German, 160 ms real-time pacing,
correction off). NVIDIA rows were timed on rented VMs with the card passed
through ([lab/nvidia](../lab/nvidia/README.md), driver 595) on five samples (4
to 11 s) at speaking pace, with the default Vulkan package and the experimental
`#qwen-cuda` package. The RX 7900 XT also ran the 91 natural-length recordings
(no whole-second endings) at **0.09 s median / 0.16 s p90** and 30 to 55 s
recordings at **0.07 to 0.09 s median** (`speech30`: 0.09 s, `talk55`: 0.09 s,
`talk30`: 0.07 s).

| Hardware | Model | Wait after stop (med / p90) | VRAM / Peak RSS | Encoder path | Notes |
| --- | --- | ---: | ---: | --- | --- |
| AMD RX 7900 XT (RDNA 3) | 1.7B | 0.10 / 0.12 s | 2.8 GB / 141 MB | FP16 + RDNA 3 tiles | 0.09 / 0.16 s on 91 dictations |
| NVIDIA RTX 5060 Ti (Blackwell) | 1.7B | 0.08 / 0.17 s | 2.8 GB / — | Original BF16 | CUDA: 0.06 / 0.12 s, 3.0 GB |
| NVIDIA RTX 5060 Ti (Blackwell) | 0.6B | 0.06 / 0.06 s | 1.4 GB / — | Original BF16 | CUDA: 0.04 / 0.04 s, 1.6 GB |
| NVIDIA RTX 4060 Ti (Ada) | 1.7B | 0.15 / 0.26 s | 2.8 GB / — | Original BF16 | CUDA: 0.11 / 0.22 s, 2.9 GB |
| NVIDIA RTX 4060 Ti (Ada) | 0.6B | 0.13 / 0.15 s | 1.4 GB / — | Original BF16 | CUDA: 0.08 / 0.08 s, 1.5 GB |
| Intel Arc A770 | 1.7B | 0.33 / 0.63 s | 2.8 GB / 130 MB | Original BF16 | 0.26 s median on 4-clip confirmation |
| Intel Arc A770 | 0.6B | 0.19 / 0.37 s | 1.4 GB / — | Original BF16 | Recommended for lower VRAM |
| Steam Deck (Van Gogh RDNA 2) | 0.6B | 0.42 / 0.63 s | shared | FP16 | Recommended on handheld APU |
| Steam Deck (Van Gogh RDNA 2) | 1.7B | 0.85 / 1.26 s | shared | FP16 | Keeps up in real time |
| AMD Radeon Vega iGPU (4750U) | 0.6B | 0.46 / 0.69 s | shared | FP16 | Recommended on older iGPU |
| AMD Radeon Vega iGPU (4750U) | 1.7B | 1.16 / 1.63 s | shared | FP16 | Adaptive multi-second steps |
| Intel Arc A310 (low-profile) | 1.7B | 0.98 / 1.41 s | 2.8 GB / 115 MB | Original BF16 | Timed over SSH |
| AMD Ryzen 7 5800X3D (CPU) | 0.6B | 0.74 / 1.31 s | none / 1.5 GB | Original BF16 | 8 cores, AVX2 (91 recordings) |

[Run details](benchmarks/qwen-hardware-2026-12-13.json).

</details>

## Correction models

Dictation needs a model that is **fast, accurate, and never invents spoken
instructions** (a false `"send"` presses Enter). Four model families clear that
bar in S-tier at **0.3 to 1.2 seconds** after stop: **GPT-6.1 Terra**, **GPT-6.2
Sol**, **Sonnet 5.5**, and open-weight **DeepSeek V4.1 Flash** (on fast
OpenRouter ZDR endpoints, EU-only TensorX, or Fireworks' Ultra-fast endpoint,
the fastest at 0.3 s).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/correction-models-dark.svg">
  <img alt="Correction models: tier, fully right rate, WER, spoken instruction safety, median and p90 wait after stop, and API cost per 1,000 dictations." src="images/correction-models-light.svg">
</picture>

<details><summary>What to expect from each model</summary>

| Model | Tier | What to expect |
| --- | --- | --- |
| **GPT-6.1 Terra** | **S** | Default. 88% fully right (2.4% WER), 1.0 s median on Fast tier, zero errors. **$1.95/1k** on OpenAI Fast API (**$0.77/1k** standard), or included in ChatGPT plans. |
| **GPT-6.2 Sol** | **S** | Highest accuracy measured (89% fully right, 2.2% WER), 1.2 s median on Fast tier (Fast cut 0.35 s off standard in A/B tests). **$7.37/1k** on OpenAI Fast API (**$3.34/1k** standard), or included in ChatGPT plans. |
| **Sonnet 5.5** | **S** | 87% fully right, zero false instructions, fastest tail through Claude Code (0.8 s median, 1.0 s p90 on Nov 29). **$1.24/1k** on the Anthropic API, or included in Claude plans. |
| **DeepSeek V4.1 Flash** | **S** | Open-weight surprise: 84 to 86% right in 0.8 to 0.9 s for **$0.15 to $0.26 per 1,000** on OpenRouter (CoreWeave / Together ZDR), or EU-only on **TensorX** ($0.82/1k, higher p90 because TensorX forces `high` reasoning). |
| **DeepSeek V4.1 Flash Ultra Fast** | **S** | Fastest correction measured: 0.33 s median and 0.51 s p90 on Fireworks' API, 85% right (3.1% WER) with zero false instructions, for **$1.05 to $1.21/1k**. Vercel AI Gateway (no time limit) and OpenCode Zen (limited time) forward to the same endpoint at the same price, 0.4 to 0.5 s median with a 0.6 to 0.7 s p90 also at peak hours, and scored 85% and 87%. |
| **Opus 5.5** | **A** | Very reliable (87% right), slower and pricier (**$3.07/1k** API) than Sonnet 5.5 with no accuracy gain. |
| **Grok 4.5** | **A** | 85% right and zero false instructions, slower at 2.1 s median (**$2.74/1k** API). |
| **Muse Ember 1.1** | **A** | 85% right (3.1% WER), zero false instructions, **$0.18/1k** on Meta's API (free until Dec 15). Slower at 1.4 s median (3.1 s p90), as it reasons ~230 tokens even at `low`. With `muse-api` it keeps the whole dictation with Meta and lifts Muse drafts from 55% to 84% right. `minimal` was faster (1.1 s) but scored 83% and invented an instruction. |
| **Gemini 4 Neon** | **A** | S-tier accuracy on `qwen-local` (90% right, 1.8% WER, 100% instructions), too slow (3.1 s median, 5.0 s p90) and costly ($13/1k) due to mandatory thinking tokens and 0% cache hits below Gemini's 2,048-token cache threshold. |
| **GPT-6 Luna** | **B** | Trails at 82% even at medium reasoning (**$0.83/1k** Fast API, **$0.43/1k** standard), with timeouts under concurrency on Codex. |
| **Qwen4 35B-A3B** | **B** | Open-weight with 3B active parameters: 82% right (3.7% WER), zero false instructions, 0.5 s median (1.1 s p90) for **$0.26/1k** on TensorX EU. Use `low`: `off` invented 15 instructions and broke 18 right drafts, and `medium` gained nothing. OpenRouter routes ran 0.8 to 1.5 s. |
| **Haiku 5.5** | **D** | Fast and cheap (**$0.08/1k** API), yet invented **10 unspoken instructions** (more reasoning did not help). |

</details>

<details><summary>Full 455-draft accuracy table (current prompt)</summary>

Same 455 drafts across 5 speech backends, identical system prompt (SHA-256
prefix `20307baa01330da8`):

| Model | Access | Reasoning | Fully right | WER | Instr right | False | Broke right | Errors |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No correction | — | — | 62% | 8.0% | 67% | 19 | — | — |
| GPT-6.2 Sol | ChatGPT sub, Fast | low | **89%** | **2.2%** | 99% | 1 | 1 | 0 |
| GPT-6.1 Terra | ChatGPT sub, standard | low | 88% | 2.4% | 100% | 0 | 0 | 0 |
| GPT-6.1 Terra | ChatGPT sub, Fast | low | 88% | 2.4% | 99% | 0 | 1 | 0 |
| Sonnet 5.5 | Claude sub | low | 87% | 2.7% | 98% | 0 | 0 | 0 |
| Opus 5.5 | Claude sub | low | 87% | 2.6% | 100% | 1 | 0 | 0 |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks, through OpenCode Zen | low | 87% | 2.8% | 99% | 1 | 0 | 0 |
| GPT-6.1 Terra | ChatGPT sub, standard | medium | 88% | 2.5% | 100% | 0 | 0 | 0 |
| GPT-6.1 Terra | ChatGPT sub, Fast | medium | 87% | 2.6% | 100% | 0 | 0 | 0 |
| DeepSeek V4.1 Flash | OpenRouter, CoreWeave | low | 86% | 2.9% | 99% | 1 | 1 | 2 |
| Opus 5.5 | Anthropic API | low | 86% | 2.7% | 98% | 1 | 0 | 0 |
| Sonnet 5.5 | Anthropic API | low | 85% | 2.7% | 94% | 0 | 0 | 0 |
| Grok 4.5 | xAI sub | low | 85% | 2.8% | 97% | 0 | 0 | 0 |
| Grok 4.7 | xAI sub | low | 85% | 3.2% | 93% | 0 | 0 | 27 |
| Muse Ember 1.1 | Meta API | low | 85% | 3.1% | 99% | 0 | 0 | 1 |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks API | low | 85% | 3.1% | 97% | 0 | 0 | 0 |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks, through Vercel AI Gateway | low | 85% | 3.2% | 100% | 0 | 0 | 0 |
| DeepSeek V4.1 Flash | OpenRouter, Together | low | 84% | 3.3% | 96% | 1 | 1 | 0 |
| Muse Ember 1.1 | Meta API | minimal | 83% | 3.2% | 95% | 1 | 0 | 0 |
| GPT-6 Luna | ChatGPT sub | medium | 82% | 3.7% | 97% | 0 | 1 | 0 |
| Qwen4 35B-A3B | TensorX EU | low | 82% | 3.7% | 95% | 0 | 0 | 0 |
| Qwen4 35B-A3B | TensorX EU | medium | 81% | 3.7% | 93% | 0 | 3 | 1 |
| Haiku 5.5 | Anthropic API | medium | 78% | 4.2% | 81% | 10 | 2 | 0 |
| Haiku 5.5 | Anthropic API | low | 77% | 4.1% | 79% | 10 | 3 | 0 |
| Qwen4 35B-A3B | TensorX EU | off | 74% | 5.1% | 78% | 15 | 18 | 6 |

The three DeepSeek V4.1 Flash Ultra Fast rows reach the same Fireworks
endpoint, measured on three consecutive days, and differ within noise (paired
sign test against OpenCode Zen p = 0.07 for Vercel and 0.10 for Fireworks'
API).

</details>

<details><summary>Speed and API cost tables (Nov 29, Dec 9 to 11, and Oct 9 cohorts)</summary>

**Synchronized S-tier cohort (November 29, 2026 at 08:15 CET):** 30 drafts one
at a time, all seven models side by side, zero errors and zero timeouts.
*Startup* overlaps speech and only affects very short dictations.

| Model | Access | Median | p90 | Max | Startup | API / 1,000 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| DeepSeek V4.1 Flash | OpenRouter, Together | 0.78 s | 1.37 s | 3.86 s | 0.93 s | $0.26 |
| Sonnet 5.5 | Anthropic API / Claude plan | 0.82 s | 1.00 s | 1.32 s | 0.97 s | $1.24 (or plan) |
| DeepSeek V4.1 Flash | TensorX EU, `high` | 0.85 s | 3.43 s | 13.98 s | 0.96 s | $0.82 |
| DeepSeek V4.1 Flash | OpenRouter, CoreWeave | 0.94 s | 1.29 s | 1.85 s | 0.97 s | $0.15 |
| GPT-6.1 Terra | OpenAI API / ChatGPT plan, Fast | 0.95 s | 1.25 s | 2.72 s | 1.38 s | $1.95 Fast / $0.77 std (or plan) |
| GPT-6.2 Sol | OpenAI API / ChatGPT plan, Fast | 1.22 s | 1.55 s | 3.80 s | 1.62 s | $7.37 Fast / $3.34 std (or plan) |
| Gemini 4 Neon | OpenCode API | 3.13 s | 5.02 s | 5.88 s | 2.11 s | $13.00 |

API costs per 1,000 dictations are computed from measured warmup and correction
tokens (including observed prompt cache hits) at published provider API rates.

**December cohorts (Dec 9 at 23:54, Dec 10 at 00:14 and 20:07, and Dec 11 at
02:32 CET):** the same 30 drafts, twice each, with DeepSeek V4.1 Flash on
CoreWeave as the reference and no timeouts. Three ran late at night, when
providers are less loaded, and Dec 10 at 20:07 at peak hours. The last two
compare Fireworks' Ultra-fast endpoint directly and through the services that
forward to it. On Dec 11, OpenCode Zen answered every request of the first run
with `503 Endpoint is unavailable`, so its row counts the second run only, and
no other row had errors.

| Model | Access | Cohort | Median | p90 | Max | Startup | API / 1,000 |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks, through OpenCode Zen | Dec 9 23:54 | 0.44 s | 0.62 s | 1.14 s | 0.65 s | $1.09 |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks, through OpenCode Zen | Dec 10 00:14 | 0.54 s | 0.74 s | 1.26 s | 0.72 s | $1.17 |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks, through Vercel AI Gateway | Dec 10 20:07 | 0.45 s | 0.68 s | 1.70 s | 0.67 s | $1.30 |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks, through OpenCode Zen | Dec 10 20:07 | 0.48 s | 0.74 s | 1.34 s | 0.70 s | $1.16 |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks API | Dec 11 02:32 | 0.33 s | 0.51 s | 0.74 s | 0.57 s | $1.21 |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks, through Vercel AI Gateway | Dec 11 02:32 | 0.41 s | 0.59 s | 0.81 s | 0.63 s | $1.24 |
| DeepSeek V4.1 Flash Ultra Fast | Fireworks, through OpenCode Zen | Dec 11 02:32 | 0.42 s | 0.62 s | 1.01 s | 0.65 s | $1.32 |
| Qwen4 35B-A3B | TensorX EU | Dec 9 23:54 | 0.49 s | 1.13 s | 1.85 s | 0.71 s | $0.26 |
| DeepSeek V4.1 Flash | OpenRouter, CoreWeave | Dec 9 23:54 | 0.91 s | 1.45 s | 8.86 s | 0.98 s | $0.17 |
| DeepSeek V4.1 Flash | OpenRouter, CoreWeave | Dec 10 00:14 | 0.79 s | 1.33 s | 4.93 s | 0.98 s | $0.11 |
| DeepSeek V4.1 Flash | OpenRouter, CoreWeave | Dec 10 20:07 | 0.89 s | 1.46 s | 2.35 s | 0.99 s | $0.13 |
| DeepSeek V4.1 Flash | OpenRouter, CoreWeave | Dec 11 02:32 | 0.79 s | 1.46 s | 3.14 s | 0.97 s | $0.14 |
| Muse Ember 1.1, `minimal` | Meta API | Dec 10 00:14 | 1.09 s | 1.92 s | 4.96 s | 1.38 s | $0.09 |
| Muse Ember 1.1 | Meta API | Dec 10 00:14 | 1.41 s | 3.05 s | 5.13 s | 1.68 s | $0.18 |

Fireworks advertises 900 to 1,200 output tokens per second for its Ultra-fast
endpoint. A correction writes 120 to 150 tokens, reasoning included, so most
of the remaining wait is the time to the first token.

**Qwen4 35B-A3B through OpenRouter (Dec 8 at 03:26 CET):** six ZDR endpoints,
each pinned without fallback, ran 0.83 to 1.55 s median (1.7 to 2.9 s p90)
against 0.45 s on TensorX directly. OpenRouter's published throughput (104 to
244 tokens/s) did not predict the order, as a ~100-token reply waits mostly for
its first token. The priority endpoint (`primeintellect/fast`) cost twice as
much for no gain.

**Earlier full cohort (October 9, 2026 at 16:20 CEST, 30 drafts each):**
Opus 5.5 (Anthropic API 1.95 s / $3.07, Claude plan 2.02 s), Sonnet 5.5
(Anthropic API 1.57 s / $1.24, dropped to 0.95 s on Oct 18), Grok 4.5
(2.10 s / $2.74 API), Grok 4.7 (2.96 s / $6.25 API), GPT-6 Luna (3.58 s /
$0.83 Fast API, $0.43 std), Haiku 5.5 (1.19 s / $0.08 API).

</details>

<details><summary>Other tested correction models (rejected or superseded)</summary>

Measured on earlier runs (most on the previous prompt across 546 drafts, or on
91 `qwen-local` drafts):

- **Gemini 3.8 Flash** (`qwen-local` only): 87% right at 1.66 s, 0% caching on
  Vercel ($2.64/1k).
- **Beam (free, OpenCode Go):** 81% right, 0.96 s, zero false instructions,
  rate-limited.
- **Muse Spark 1.3 (84%), DeepSeek V4 Pro (84%, 27 errors), MiMo V2.6 Pro
  (82%, 20 errors):** slow tails (7 to 15 s p90) or timeouts.
- **GLM 5.3 / 5.3 Flash (81%), Mistral Large 4 (77%, 12 false), MiniMax M3.1
  Flash (77%, 7 false, 13 damaged), Step 5 Preview (77%, 95 errors):** broke
  correct drafts, invented instructions, or timed out.
- **Local LFM3-1.7B (`llama.cpp`):** 46% right with thinking off (84 damaged
  drafts) and 64% at 37 s median with thinking on, worse than no correction.

</details>

## Transcribing while you speak

This test measures time to the final draft with correction off. We replayed
the same 11-second sample once, three times, and five times on an RX 7900 XT.
Because Voxmasq transcribes while you speak, wait after stop stays flat at
**0.08 to 0.10 seconds** even for 55 seconds of speech, compared with **0.89
seconds** when processing the full recording after stop.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/streaming-wait-dark.svg">
  <img alt="Waiting for the transcript after you stop on qwen-local 1.7B (RX 7900 XT): 0.08 s vs 0.24 s for 11 s speech, 0.08 s vs 0.62 s for 33 s, 0.10 s vs 0.89 s for 55 s." src="images/streaming-wait-light.svg">
</picture>

## Method

- **Recordings:** 91 dictations (66 English, 25 German, 1,086 reference words,
  1 empty clip) by one speaker on one microphone in a quiet room: developer
  sentences with file paths, commands, 16 custom vocabulary terms (37
  occurrences), and 19 spoken-instruction tests including false-positive traps
  like *"Send it to Anna."* Audio is private and not published.
- **Scoring:** WER ignores case, punctuation, and number words. *Fully right*
  requires both exact normalized text and exact instruction actions. One clip
  changes the score by 1.1 points on 91 recordings or 0.2 on 455 drafts.
- **Data files:**
  [qwen-hardware-2026-12-13.json](benchmarks/qwen-hardware-2026-12-13.json),
  [astra-2026-12-11.json](benchmarks/astra-2026-12-11.json),
  [backends-2026-12-11.json](benchmarks/backends-2026-12-11.json),
  [results-2026-12-11.json](benchmarks/results-2026-12-11.json),
  [results-2026-12-10.json](benchmarks/results-2026-12-10.json),
  [results-2026-11-29.json](benchmarks/results-2026-11-29.json),
  [results-2026-10-09.json](benchmarks/results-2026-10-09.json),
  [results-2026-10-20.json](benchmarks/results-2026-10-20.json),
  [results-2026-10-31.json](benchmarks/results-2026-10-31.json), and
  [qwen-0.6b-2026-10-31.json](benchmarks/qwen-0.6b-2026-10-31.json).
