# Benchmarks

How much the correction pass helps, which model to use for it, how the
speech backends compare, and what transcribing while you speak saves. The
initial runs were measured on October 5 to 9, 2026, with additions on October
18 to 31 (Mistral Realtime 3, `qwen-local` on its llama.cpp worker, the Codex
engine, Qwen3-ASR 0.6B and CPU, and OpenAI GPT Live Transcribe) and October 28
to November 29 (GPT-6.1 Terra, GPT-6.2 Sol, correction of all six active
backends including GPT Live Transcribe and Inworld with hints, Gemini 4 Neon,
and a synchronized S-tier speed cohort). The aggregate numbers behind the
charts are in
[`benchmarks/results-2026-11-29.json`](benchmarks/results-2026-11-29.json) and
[`benchmarks/results-2026-10-09.json`](benchmarks/results-2026-10-09.json),
and `python3 docs/benchmarks/charts.py` redraws the charts from them. Earlier
additions are in
[`benchmarks/results-2026-10-20.json`](benchmarks/results-2026-10-20.json),
[`benchmarks/results-2026-10-31.json`](benchmarks/results-2026-10-31.json), and
[`benchmarks/qwen-0.6b-2026-10-31.json`](benchmarks/qwen-0.6b-2026-10-31.json).

`qwen-local` originally ran on antirez's qwen-asr on ROCm, and `voxtral-local`
has since been removed. The system prompt stayed byte-for-byte identical across
every run on the current prompt from October 9 through November 29.

## Summary

- Across all six active speech backends, the correction pass with GPT-6.1 Terra
  (the default) cut the word error rate (WER) from 6.7% to 2.3% (1.5% to 3.0%
  per backend) and raised fully right dictations from 67% to 88%. With GPT-6.2
  Sol it reached 2.1% WER and 89% fully right.
- On the five-backend comparison set used across all correction models, the
  share of dictations fully right rose from 62% (8.0% WER) to 84 to 89% with
  any S-tier model.
- The S-tier models acted on 98 to 100% of spoken instructions correctly,
  against 67% for exact phrase matching without correction (which also invented
  19 instructions).
- The recommended S-tier models are within noise of each other on accuracy and
  ran in a median 0.8 to 1.2 seconds side by side on November 29: DeepSeek V4.1
  Flash on OpenRouter (0.8 to 0.9 s, $0.15 to $0.26 per 1,000 dictations),
  Sonnet 5.5 on Claude Code (0.8 s), GPT-6.1 Terra on Fast (1.0 s), and GPT-6.2
  Sol on Fast (1.2 s).
- Reasoning beyond `low` did not help any top model.
- Transcribing while you speak kept the wait for the transcript under 0.4
  seconds after a 55-second dictation, where the same model took 9.4 seconds
  on the finished recording.

## Method

**Recordings.** 91 dictations by one speaker, the author, on one microphone in
a quiet room: 66 in English and 25 in German. Most are read sentences of the
kind a developer dictates to a coding agent or in chat, with project names,
commands, and file paths; a few are free-form. 27 contain a term from the
benchmark's vocabulary of 16 names, and 19 test
[spoken instructions](instructions.md), including lines where an instruction
word is part of the text. One recording has no speech. The recordings are
private and are not published.

**Drafts.** Each recording was played through each backend at speaking pace,
with the same vocabulary, and the draft that Voxmasq would hand to correction
was kept. That is 455 drafts from `voxtral-local`, `qwen-local`, `muse-api`,
`inworld-api`, and `vercel-api` with MAI-Transcribe-2. The `inworld-api`
drafts predate its vocabulary hints; see [below](#inworld-vocabulary-hints).

**Correction.** Every draft was corrected once by each model, through
Voxmasq's own correction code, prompt, and engine, with the 20-second
production timeout. Each draft was corrected in one pass, before Voxmasq
corrected finished sentences while you speak; see
[validation](validation.md#correction-while-speaking-october-13-2026) for
that change.

**Scoring.** WER ignores case, punctuation, and number words, over the 90
recordings with speech and their 1,086 reference words. A dictation is
*fully right* when its whole text matches the reference, ignoring the same
things, and its spoken instructions are exactly the ones said.
*Instructions right* counts the instruction lines only. An *invented
instruction* is one acted on but not said, on any line; it would, for
example, press Enter. *Broke a right draft* counts drafts that were fully right
before correction and wrong after.

**Limits.** One speaker, one microphone, no noise, one run per draft. One
dictation moves a model's pass rate by about 0.2 points, and differences under
about 3 points are noise.

## Correction by backend

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/correction-backends-dark.svg">
  <img alt="Word error rate by backend with GPT-6.1 Terra correction. Uncorrected drafts: qwen-local 6.1%, vercel-api with MAI-Transcribe-2 5.5%, openai-api with GPT Live Transcribe 5.6%, inworld-api with hints 6.2%, voxtral-api with Realtime 3 6.4%, muse-api 10.1%. After correction: 2.0%, 2.0%, 2.6%, 1.5%, 2.8%, and 3.0%." src="images/correction-backends-light.svg">
</picture>

All six active speech backends on their current runtimes and vocabulary hints,
corrected with GPT-6.1 Terra (low reasoning, Fast tier, the default) and
GPT-6.2 Sol (low reasoning, Fast tier), with zero errors across all 546 runs:

| Backend | Draft WER | Draft fully right | GPT-6.1 Terra WER | GPT-6.1 Terra fully right | GPT-6.2 Sol WER | GPT-6.2 Sol fully right |
| --- | --- | --- | --- | --- | --- | --- |
| `inworld-api`, with hints | 6.2% | 73% | 1.5% | 93% | 1.3% | 96% |
| `qwen-local`, llama.cpp Vulkan | 6.1% | 70% | 2.0% | 88% | 1.9% | 89% |
| `vercel-api`, MAI-Transcribe-2 | 5.5% | 68% | 2.0% | 90% | 2.2% | 90% |
| `openai-api`, GPT Live Transcribe | 5.6% | 70% | 2.6% | 87% | 2.2% | 89% |
| `voxtral-api`, Realtime 3 with context bias | 6.4% | 66% | 2.8% | 84% | 2.4% | 82% |
| `muse-api` | 10.1% | 55% | 3.0% | 87% | 2.7% | 88% |
| **All six active backends** | **6.7%** | **67%** | **2.3%** | **88%** | **2.1%** | **89%** |

The better the draft, the better the result, though the gap shrinks sharply.
`inworld-api` with key-term hints improved dramatically over its October 5
pre-hints drafts (8.6% draft WER and 2.8% corrected), reaching the best
corrected accuracy of any backend. Mistral's Realtime 3 stays the outlier: a
strong draft with context bias, and the fewest dictations fully right after
correction, see [below](#mistral-realtime-3).

## Correction models

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/correction-models-dark.svg">
  <img alt="Recommended correction models compared. Share of dictations fully right on 455 drafts, then median seconds after stop on November 29: GPT-6.2 Sol through ChatGPT subscription 89%, 1.2 s; GPT-6.1 Terra through ChatGPT subscription 88%, 1.0 s; Sonnet 5.5 through Claude subscription 87%, 0.8 s; DeepSeek V4.1 Flash through OpenRouter CoreWeave 86%, 0.9 s; DeepSeek V4.1 Flash through OpenRouter Together 84%, 0.8 s; no correction 62%." src="images/correction-models-light.svg">
</picture>

### Accuracy

All 455 drafts of the five-backend comparison set per model, with the same
system prompt. Claude subscription rows run through Claude Code, Codex rows
through Codex, and all others through pi. Errors are corrections that failed or
timed out, which deliver the uncorrected draft.

| Model | Access | Reasoning | Fully right | WER | Instructions right | Invented instructions | Broke a right draft | Errors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| No correction | | | 62% | 8.0% | 67% | 19 | | |
| GPT-6.2 Sol | ChatGPT subscription, Fast | low | 89% | 2.2% | 99% | 1 | 1 | 0 |
| GPT-6.1 Terra | ChatGPT subscription, standard | low | 88% | 2.4% | 100% | 0 | 0 | 0 |
| GPT-6.1 Terra | ChatGPT subscription, Fast | low | 88% | 2.4% | 99% | 0 | 1 | 0 |
| Sonnet 5.5 | Claude subscription | low | 87% | 2.7% | 98% | 0 | 0 | 0 |
| Opus 5.5 | Claude subscription | low | 87% | 2.6% | 100% | 1 | 0 | 0 |
| GPT-6.1 Terra | ChatGPT subscription, standard | medium | 88% | 2.5% | 100% | 0 | 0 | 0 |
| GPT-6.1 Terra | ChatGPT subscription, Fast | medium | 87% | 2.6% | 100% | 0 | 0 | 0 |
| DeepSeek V4.1 Flash | OpenRouter API, CoreWeave | low | 86% | 2.9% | 99% | 1 | 1 | 2 |
| Opus 5.5 | Anthropic API | low | 86% | 2.7% | 98% | 1 | 0 | 0 |
| Sonnet 5.5 | Anthropic API | low | 85% | 2.7% | 94% | 0 | 0 | 0 |
| Grok 4.5 | xAI subscription | low | 85% | 2.8% | 97% | 0 | 0 | 0 |
| Grok 4.7 | xAI subscription | low | 85% | 3.2% | 93% | 0 | 0 | 27 |
| DeepSeek V4.1 Flash | OpenRouter API, Together | low | 84% | 3.3% | 96% | 1 | 1 | 0 |
| GPT-6 Luna | ChatGPT subscription | medium | 82% | 3.7% | 97% | 0 | 1 | 0 |
| GPT-6 Luna | ChatGPT subscription, Codex | medium | 82% | 4.0% | 96% | 0 | 2 | 7 |
| Haiku 5.5 | Anthropic API | medium | 78% | 4.2% | 81% | 10 | 2 | 0 |
| Haiku 5.5 | Anthropic API | low | 77% | 4.1% | 79% | 10 | 3 | 0 |

- **GPT-6.1 Terra** scored 88% fully right (2.4% WER) at low reasoning, both on
  standard and Fast, with zero errors. Medium reasoning did not improve it.
- **GPT-6.2 Sol** scored the highest accuracy of any model measured on the
  455-draft set (88.8% fully right, 2.21% WER, zero errors).
- **Gemini 4 Neon** was tested on the 91 `qwen-local` drafts at low reasoning
  through OpenCode, where it tied GPT-6.2 Sol on WER (1.84%, 90.1% fully right,
  100% instructions, zero errors) and clearly beat Gemini 3.8 Flash (2.49% WER,
  86.8% fully right). However, it always runs reasoning (~132 to 157 tokens),
  missed Gemini's 2,048-token implicit cache minimum on every call, took 2.9 to
  3.1 seconds median, and cost $12.60 to $13.00 per 1,000 dictations, making it
  too slow and expensive for dictation.
- **Gemini 3.8 Flash**, also tested on the 91 `qwen-local` drafts through
  Vercel AI Gateway, reached 87% with reasoning `low` and 84% with `medium`,
  with no prompt caching ($2.64 per 1,000 dictations).
- **Codex vs pi**: measured earlier on GPT-6.1 Sol, Codex scored within noise
  of pi (86% against 87%) with the same prompt and Fast tier. GPT-6 Luna at
  medium scored the same through Codex as through pi, 82%, though 4 of 274
  corrections timed out on Codex where pi had none.
- **Claude Code** scored slightly above pi for the same Anthropic model, mostly
  on spoken instructions. Claude Code adds about 2,000 tokens of its own
  context to each request.
- **Grok 4.7** had 27 timeouts while six corrections ran at once. In the
  one-at-a-time speed test it had none, with the slowest tail.
- **Haiku 5.5** acted on 10 instructions nobody said, and medium or high
  reasoning did not fix it.

### Speed and price

**Current S-tier cohort (November 29, 2026 at 08:15 CET):** 30 drafts per
model, one at a time, all seven models running side by side with zero errors
and zero timeouts. *Median* and the percentiles are the time from stop to the
corrected text. *Startup* is the engine's start and warm-up, which overlap your
speech and only add to the wait for very short dictations.

| Model | Access | Median | 90th percentile | Slowest | Startup | API price per 1,000 |
| --- | --- | --- | --- | --- | --- | --- |
| DeepSeek V4.1 Flash | OpenRouter, Together | 0.78 s | 1.37 s | 3.86 s | 0.93 s | $0.26 |
| Sonnet 5.5 | Claude subscription | 0.82 s | 1.00 s | 1.32 s | 0.97 s | In the plan |
| DeepSeek V4.1 Flash | TensorX EU, `high` | 0.85 s | 3.43 s | 13.98 s | 0.96 s | $0.82 |
| DeepSeek V4.1 Flash | OpenRouter, CoreWeave | 0.94 s | 1.29 s | 1.85 s | 0.97 s | $0.15 |
| GPT-6.1 Terra | ChatGPT subscription, Fast | 0.95 s | 1.25 s | 2.72 s | 1.38 s | In the plan |
| GPT-6.2 Sol | ChatGPT subscription, Fast | 1.22 s | 1.55 s | 3.80 s | 1.62 s | In the plan |
| Gemini 4 Neon | OpenCode API | 3.13 s | 5.02 s | 5.88 s | 2.11 s | $13.00 |

In an earlier two-round A/B test on November 18, OpenAI's Fast tier cut GPT-6.2
Sol's median from 1.81 to 1.89 s (standard) down to 1.47 to 1.51 s (Fast),
about 20% faster with a tighter tail. On OpenRouter, CoreWeave's FP8 endpoint
priced at $0.13 / $0.59 / $0.002 per million tokens brought DeepSeek V4.1 Flash
down to $0.15 per 1,000 dictations with a 1.29-second 90th percentile. TensorX
gives EU-only DeepSeek inference with a fast 0.85-second median, though because
it only offers `high` and `max` reasoning its 90th-percentile tail is longer.

**Historical full comparison (October 9, 2026 at 16:20 CEST):** 30 drafts per
model, one at a time, all models side by side, with zero errors. Time-of-day
load shifts raw medians between dates, so compare models within the same
cohort:

| Model | Access | Median | 90th percentile | Slowest | Startup | API price per 1,000 |
| --- | --- | --- | --- | --- | --- | --- |
| DeepSeek V4.1 Flash | OpenRouter, Together | 0.76 s | 1.42 s | 2.20 s | 0.87 s | $0.32 |
| DeepSeek V4.1 Flash | OpenRouter, CoreWeave | 1.10 s | 2.66 s | 4.52 s | 0.96 s | $0.35 |
| Haiku 5.5 | Anthropic API | 1.19 s | 1.31 s | 1.50 s | 1.53 s | $0.08 |
| Sonnet 5.5 | Claude subscription | 1.51 s | 2.41 s | 5.65 s | 1.99 s | In the plan |
| Sonnet 5.5 | Anthropic API | 1.57 s | 1.73 s | 1.93 s | 1.70 s | $1.24 |
| Opus 5.5 | Anthropic API | 1.95 s | 4.36 s | 5.61 s | 1.91 s | $3.07 |
| Opus 5.5 | Claude subscription | 2.02 s | 3.06 s | 5.62 s | 2.16 s | In the plan |
| Grok 4.5 | xAI subscription | 2.10 s | 3.47 s | 5.53 s | 1.17 s | In the plan |
| Grok 4.7 | xAI subscription | 2.96 s | 7.47 s | 9.80 s | 1.62 s | In the plan |
| GPT-6 Luna | ChatGPT subscription | 3.58 s | 5.58 s | 7.32 s | 4.98 s | In the plan |

API prices are what the provider reported for the warm-up and the
correction, with the prompt cache warm, as recordings a few minutes apart have
it. For subscriptions they would be $1.28 per 1,000 for GPT-6.1 Sol, $2.74 for
Grok 4.5, and $2.97 for Sonnet through Claude Code at API prices, but the plan
bills no tokens. pi prices DeepSeek at its catalog rate; the routed providers
charge about the same. A first dictation after a pause writes the cache and
costs more: about $0.0042 instead of $0.0015 for GPT-6.1 Sol.

Through OpenRouter, the provider matters as much as the model. In an earlier
probe of seven providers with zero data retention, medians ranged from 0.73 to
2.08 seconds; one provider returned rate-limit errors and two cached so little
that they cost two to three times more. Together and CoreWeave were the fastest
and steadiest, which is why [the setup](correction.md#openrouter-deepseek-v41-flash)
pins them.

On October 18, after Anthropic announced faster responses, the four Claude
rows were measured again on the same 30 drafts, early on a Sunday morning, so
lower load may account for part of it. Through the Anthropic API both models
got faster on nearly every draft: Sonnet 5.5 from a 1.57 to a 0.95-second
median, Opus 5.5 from 1.95 to 1.37 seconds. Through Claude Code, Sonnet went
from 1.51 to 1.30 seconds and Opus did not change, at 2.02 seconds.

On October 21 at 01:43 CEST, Codex ran the same 30 drafts side by side with
pi and Claude Code, GPT-6.1 Sol at low with the Fast tier through both Codex
and pi:

| Model | Engine | Median | 90th percentile | Slowest | Startup |
| --- | --- | --- | --- | --- | --- |
| Sonnet 5.5 | Claude Code | 1.40 s | 1.51 s | 2.15 s | 1.74 s |
| GPT-6.1 Sol | Codex | 1.48 s | 1.96 s | 2.36 s | 2.21 s |
| GPT-6.1 Sol | pi | 1.52 s | 2.14 s | 3.60 s | 1.88 s |

Codex was as fast as pi with the same model, with a shorter tail; its startup,
a thread and a warm-up turn on the running app server, took 0.3 seconds
longer and overlaps your speech. pi's median was 2.26 seconds on October 9, so
part of the difference from the table above is the hour.

GPT-6 Luna at medium, side by side at 03:47 the same night, was more than
twice as fast through Codex: a median 1.34 seconds against 3.14 through pi,
and 1.94 against 4.25 seconds at the 90th percentile. One of Codex's 30
corrections timed out. Its startup took 2.87 seconds, pi's 3.99. The tier is
not the reason: through Codex, Luna at medium wrote no reasoning on most
drafts, where pi's reasoned a median 40 tokens. The Fast tier made no
difference to Luna on either engine, while for GPT-6.1 Sol it cut the median
by about 0.4 seconds on both, from about 2.0 to 1.5 seconds over 15 drafts
each.

## Transcribing while you speak

Every Voxmasq backend is a real-time model that transcribes while you speak.
A model given the finished recording starts only when you stop, and its wait
grows with every second you spoke. A streaming model keeps up as long as it
runs faster than real time, so after you stop it only has the last fraction of
a second of audio left.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/streaming-wait-dark.svg">
  <img alt="Waiting for the transcript after you stop, qwen-local on an RX 7900 XT. Transcribed after you stop: 1.67 s for an 11-second dictation, 5.49 s for 33 seconds, 9.40 s for 55 seconds. Transcribed while you speak: 0.23 s, 0.24 s, and 0.37 s." src="images/streaming-wait-light.svg">
</picture>

`qwen-local` on an RX 7900 XT, correction off, on the public 11-second sample
repeated one, three, and five times. *While you speak* is a paced replay,
timed from the end of the audio to the final draft. *After you stop* gives the
same model and GPU the finished recording at once, timed from start to the
final draft:

| Dictation | While you speak | After you stop |
| --- | --- | --- |
| 11 s | 0.23 s | 1.67 s |
| 33 s | 0.24 s | 5.49 s |
| 55 s | 0.37 s | 9.40 s |

Over the 91 benchmark recordings, `qwen-local` needed 0.12 seconds of
processing per second of audio on its llama.cpp worker, 0.21 on qwen-asr, and
`voxtral-local` 0.18. The hosted backends
delivered their final text a median 0.19 seconds after the audio ended for
Muse, 0.38 for Vercel with MAI-Transcribe-2, 0.80 for OpenAI's GPT Live
Transcribe, 2.14 for Mistral's Realtime 3
(1.35 with its previous model), and 2.28 for Inworld, which waits for its
stream to close. The correction session starts with the recording as well, so
its startup overlaps your speech too.

## Speech backends without correction

The drafts alone, from October 5, from October 20 for Mistral's Realtime 3,
and from October 31 for OpenAI's GPT Live Transcribe:

| Backend | Draft WER, all / English / German | Fully right |
| --- | --- | --- |
| `qwen-local`, llama.cpp worker, October 21 | 6.1 / 7.2 / 3.1% | 70% |
| `qwen-local`, qwen-asr, since replaced | 6.9 / 8.3 / 3.1% | 67% |
| `voxtral-local`, since removed | 8.9 / 10.1 / 5.9% | 55% |
| `voxtral-api`, Realtime 3 with context bias | 6.4 / 7.7 / 2.8% | 66% |
| `voxtral-api`, Realtime 3 without a vocabulary | 9.9 / 11.3 / 5.9% | 55% |
| `voxtral-api`, previous model 2602 | 9.9 / 11.8 / 4.5% | 53% |
| `muse-api` | 10.1 / 11.7 / 5.9% | 55% |
| `inworld-api` | 8.6 / 9.8 / 5.2% | 64% |
| `inworld-api` with vocabulary hints | 6.2 / 7.4 / 2.8% | 73% |
| `vercel-api`, MAI-Transcribe-2 | 5.5 / 6.4 / 3.1% | 68% |
| `openai-api`, GPT Live Transcribe with keywords | 5.6 / 6.5 / 3.1% | 70% |

On October 5, `qwen-local`, then on qwen-asr, was the more accurate local
backend because it receives the vocabulary as spelling hints: on the 27
recordings with a term, its draft WER was 7.1% against 12.9% for
`voxtral-local`. On the other 64, `voxtral-local` was slightly better, 6.4%
against 6.8%. Both ran at about a fifth of real time on an RX 7900 XT. The
llama.cpp worker that replaced qwen-asr is ahead on both, 6.6% and 5.7%, and
runs at about an eighth of real time; see
[below](#qwen-local-on-llamacpp). After the audio ended, hosted backends
took a median 0.19 seconds for Muse, 0.38 for Vercel, 0.80 for OpenAI, 2.14
for Mistral, and 2.28 for Inworld.

### Mistral Realtime 3

`voxtral-api` moved from `voxtral-mini-transcribe-realtime-2602` to Voxtral
Mini Transcribe Realtime 3, which takes the vocabulary as context bias. The 91
recordings were transcribed on October 20 with the benchmark vocabulary, with
an empty vocabulary, and with the vocabulary through the EU endpoint:

| `voxtral-api` | Draft WER, all / English / German | With a term / without | Fully right | Terms spelled right | Ready after stop |
| --- | --- | --- | --- | --- | --- |
| 2602, October 5 | 9.9 / 11.8 / 4.5% | 13.4 / 7.6% | 53% | 11 of 37 | 1.35 s |
| Realtime 3, no vocabulary | 9.9 / 11.3 / 5.9% | 14.8 / 6.7% | 55% | 15 of 37 | 2.07 s |
| Realtime 3, context bias | 6.4 / 7.7 / 2.8% | 7.1 / 5.9% | 66% | 35 of 37 | 2.14 s |
| Realtime 3, context bias, EU endpoint | Same transcripts | | | | 1.75 s |

Context bias is the whole gain: without a vocabulary, Realtime 3's draft is no
better than 2602's. With it, Realtime 3 spelled more of your terms than any
other backend on October 20, where `qwen-local` spelled 30 and Inworld 27 of
37. Only GPT Live Transcribe, on October 31, spelled more, 36. Realtime 3
never wrote a term that was not said. The EU endpoint returned the same
transcript for all 91 recordings. Finalizing took about 0.8 seconds longer
than with 2602.

After correction, the better draft did not carry over. Corrected with GPT-6.1
Sol and the current prompt, Realtime 3 reached 82% fully right and 2.5% WER,
where the other backends reached 86 to 89%. With the previous prompt, four
models (Opus 5.5, Sonnet 5.5, GPT-6.1 Sol, and DeepSeek V4.1 Flash) got 20
dictations right on Realtime 3 that they got wrong on 2602, and 31 the other
way round, within noise. Correction fixes term spellings anyway, which is
what context bias improves; Realtime 3's remaining mistakes are plausible
real words, such as "rewrites" for "revises", "integration test is" for
"integration tests are", or "op style" for "orb style", that no model can
tell from what was said.

### qwen-local on llama.cpp

`qwen-local` moved from antirez's qwen-asr on ROCm to Voxmasq's own llama.cpp
worker on Vulkan. On October 21 the 91 recordings were played through it at
speaking pace on an RX 7900 XT, with the same vocabulary as spelling hints.
The qwen-asr drafts were made faster than real time, so its wait after stop is
not comparable.

| `qwen-local` | Draft WER, all / English / German | With a term / without | Fully right | Terms spelled right | Corrected WER | Corrected fully right | Processing per second of audio |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen-asr on ROCm, October 5 | 6.9 / 8.3 / 3.1% | 7.1 / 6.8% | 67% | 31 of 37 | 2.3% | 86% | 0.21 s |
| llama.cpp worker on Vulkan | 6.1 / 7.2 / 3.1% | 6.6 / 5.7% | 70% | 30 of 37 | 2.2% | 87% | 0.12 s |

Corrected with GPT-6.1 Sol and the current prompt, as in
[correction by backend](#correction-by-backend). 73 of the 91 drafts were the
same. Of the other 18, eight differ only in capitalization, punctuation, or
number style, and five lost a word that qwen-asr wrote twice, such as
"headers headers" or "a a poem". The recording without speech no longer
produced "Sint.", one recording lost "Hyprland", one gained "systemd", and
two changed a word. The worker had its draft ready a median 0.14 seconds
after the audio ended, 0.25 seconds at the 90th percentile.

### OpenAI GPT Live Transcribe

`openai-api` runs OpenAI's `gpt-live-transcribe` in a Realtime transcription
session. On October 31 the 91 recordings were played through it at speaking
pace with the benchmark vocabulary as keywords. OpenAI accepts 24 kHz audio
only, so the 16 kHz recordings were resampled with ffmpeg first, which adds
no detail. The drafts were not corrected.

| Backend | Draft WER, all / English / German | With a term / without | Fully right | Terms spelled right | Ready after stop |
| --- | --- | --- | --- | --- | --- |
| `openai-api`, GPT Live Transcribe with keywords | 5.6 / 6.5 / 3.1% | 5.6 / 5.6% | 70% | 36 of 37 | 0.80 s |
| `vercel-api`, MAI-Transcribe-2 | 5.5 / 6.4 / 3.1% | 7.3 / 4.4% | 68% | 19 of 37 | 0.38 s |
| `qwen-local`, llama.cpp worker | 6.1 / 7.2 / 3.1% | 6.6 / 5.7% | 70% | 30 of 37 | 0.14 s |
| `voxtral-api`, Realtime 3 with context bias | 6.4 / 7.7 / 2.8% | 7.1 / 5.9% | 66% | 35 of 37 | 2.14 s |

Its draft is level with MAI-Transcribe-2's, within noise, and the keywords
make the difference on your own terms. It is the only backend whose
recordings with a term were as accurate as those without, and it spelled one
term more than Mistral's context bias. The one it missed was "PipeWire",
written as "PyPI". Its first text came a median 2.1 seconds into a recording,
against 1.5 for MAI. Its final text was ready 0.80 seconds after the audio
ended, 0.87 at the 90th percentile, of which 0.2 seconds is the adapter's
wait for OpenAI to close the connection. See
[validation](validation.md#openai-gpt-live-transcribe-october-31-2026).

### qwen-local 0.6B and the CPU

On October 31 the 91 recordings were played at speaking pace through the
llama.cpp worker with Qwen3-ASR 1.7B and 0.6B, on the RX 7900 XT and on the
Ryzen 7 5800X3D's 8 cores, one at a time. The worker's CPU time, memory, and
VRAM were read from `/proc` and the amdgpu driver every 50 ms. The CPU build
used AVX2 and FMA, as the packaged worker now picks on such a processor, with
8 threads. Each draft was corrected with Sonnet 5.5 through Claude Code, with
low reasoning.

| | 1.7B, GPU | 0.6B, GPU | 0.6B, CPU | 1.7B, CPU |
| --- | --- | --- | --- | --- |
| Draft WER, all / English / German | 6.1 / 7.2 / 3.1% | 10.2 / 12.4 / 4.1% | 9.7 / 11.9 / 3.5% | 6.1 / 7.4 / 2.4% |
| Draft fully right | 70% | 63% | 63% | 71% |
| Terms spelled right | 30 of 37 | 27 of 37 | 28 of 37 | 30 of 37 |
| Corrected WER | 2.7% | 5.3% | 4.5% | Not measured |
| Corrected fully right | 86% | 85% | 85% | Not measured |
| Ready after stop, median / 90th percentile | 0.13 / 0.23 s | 0.10 / 0.17 s | 0.74 / 1.31 s | 2.60 / 3.92 s |
| First draft words, median | 2.2 s | 1.3 s | 1.8 s | 3.1 s |
| Processing per second of audio | 0.11 s | 0.08 s | 0.51 s | 1.24 s |
| CPU cores busy while you speak, mean / max | 0.05 / 0.07 | 0.04 / 0.08 | 3.5 / 4.6 | 6.5 / 7.1 |
| RAM, VRAM | 0.5, 2.8 GB | 0.3, 1.4 GB | 1.5 GB, none | 3.0 GB, none |

The 1.7B drafts on the GPU were the same as on October 21. 0.6B gave the same
share of fully right dictations after correction, but twice the remaining
word errors: 57 and 49 words against 29 for 1.7B. 24 of the extra words come
from three English recordings it wrote partly or wholly in German, such as
"Sendet zu Anna bevor die Meeting." for "Send it to Anna before the meeting.".
The correction pass turned those into German sentences rather than back into
English. 83 of the 91 0.6B drafts were the same on the CPU and the GPU, and the
others differed in a few words, as streaming steps of different lengths do.

1.7B on the CPU kept its accuracy, but took longer than real time to compute,
so its steps grew to several seconds and the text came seconds after the
recording ended. Its corrections were not run. Startup took a median 4.4
seconds for 0.6B on the CPU with the eight-length warmup the GPU uses. In a
separate run of six recordings on a busier machine, the one-second CPU warmup
the worker now uses was ready in a median 2.1 seconds, against 12.7 seconds
with all eight, and its first draft words came no later.

The worker built as before, without AVX2, took 24 seconds to start and 12
seconds after the recording ended for 0.6B on one recording, with 7 cores
busy. Other desktop processes ran during the CPU runs, so an idle machine may
be a little faster.

### Inworld vocabulary hints

Since October 9, `inworld-api` sends the vocabulary as key-term hints and stops
with `closeStream` alone. Inworld returns the same transcript for the same
audio, so re-running the 91 recordings isolated the client's changes:

| `inworld-api` | Draft WER, all / English / German | With a term / without | Terms spelled right |
| --- | --- | --- | --- |
| Before | 8.6 / 9.8 / 5.2% | 10.8 / 7.1% | 15 of 37 |
| `closeStream` only | 8.0 / 9.0 / 5.2% | 11.1 / 6.1% | 13 of 37 |
| With hints | 6.2 / 7.4 / 2.8% | 7.5 / 5.3% | 27 of 37 |

The hints improved 18 drafts and worsened 3. They also stopped Inworld from
starting six recordings without a term with an invented "Yeah.", "E.", or
"T.". For comparison, `qwen-local` spelled 30 of the 37 terms right on its
llama.cpp worker, 31 on qwen-asr. See
[validation](validation.md#inworld-vocabulary-hints-and-shutdown-october-9-2026)
for the shutdown change.

## Other speech models

Models that were benchmarked and are not Voxmasq backends; the
[tiers](backends.md#tested-not-supported) say why. Two groups, scored
separately, so compare each only with the supported backends in its own table.

**All 91 recordings**, October 7, with the experiment's own scoring, which
counts a few spellings differently, so these WERs are not comparable with the
tables above:

| Model | WER, all / English / German | Notes |
| --- | --- | --- |
| `vercel-api`, MAI-Transcribe-2, for reference | 4.9 / 5.9 / 2.3% | |
| `qwen-local`, for reference | 7.7 / 9.5 / 2.7% | With vocabulary hints |
| Parakeet, parakeet.cpp `ultra` GGUF | 9.5 / 11.8 / 3.6% | Q8_0 on Vulkan; F16 and F32 scored the same |
| ARK-ASR 0.6B, Q8_0 | 10.8 / 12.6 / 6.0% | |
| ARK-ASR 3B, Q8_0 | 26.9 / 11.8 / 66.7% | Translated German into English; a German prompt only brought German to 52% |

**Six free-form recordings** only, October 5, scored as above. One word is
about 0.7 points here, so these are rough:

| Model | WER | Real-time | Notes |
| --- | --- | --- | --- |
| `vercel-api`, MAI-Transcribe-2 | 4.4% | Yes | Supported, for reference |
| Whisper large-v3, through voxtype | 5.9% | No | 5.1% with a vocabulary prompt; 2.2 to 4.8 s after each dictation |
| Qwen3-ASR 1.7B without hints | 6.6% | Yes, as `qwen-local` | With hints: 2.9% |
| Parakeet TDT 0.6B v3 | 7.4% | No | |
| Cohere's ASR model, Q8, through voxtype | 7.4% | No | Language set per clip, its best case |
| `voxtral-local` | 8.1% | Yes | Removed after this benchmark |
| Whisper large-v3-turbo, through voxtype | 9.6% | No | 8.1% with a vocabulary prompt |
| `muse-api` and `voxtral-api` | 9.6% | Yes | Supported, for reference |
| GPT-Live through Codex | 11.0% | Yes | Spoke a reply to five of six dictations |
| VibeVoice ASR streaming 1.5B | 18.4% | Yes | 16.2% with hints |
| Nemotron 3.5 streaming | 19.1% | Yes | |

## Other correction models

Models measured on October 5 to 8, and later where marked, with the previous
correction prompt, on the drafts of six backends, including `voxtral-api`
with its previous model; the
[tiers](correction.md#tiers) say how they rank. GPT-6.1 Sol from the same run
is included for reference. On the same five backends, the current prompt scored 0 to 3
points lower than the previous one for the models tested on both, within
noise; it changed cost, not quality.

| Model | Fully right | Instructions right | Invented instructions | Broke a right draft | Errors | Median | 90th percentile |
| --- | --- | --- | --- | --- | --- | --- | --- |
| GPT-6.1 Sol, for reference | 88% | 100% | 1 | 0 | 0 | 1.85 s | 3.05 s |
| GPT-6 Astra | 88% | 100% | 1 | 0 | 0 | 2.35 s | 4.35 s |
| DeepSeek V4.1 Flash, October 17 checkpoint, OpenCode Go, October 20 | 85% | 95% | 1 | 1 | 4 | 1.78 s | 7.41 s |
| Muse Spark 1.3 | 84% | 96% | 0 | 0 | 3 | 2.80 s | 7.06 s |
| DeepSeek V4 Pro | 84% | 94% | 0 | 0 | 27 | 3.95 s | 14.57 s |
| DeepSeek V4.1 Flash, October 17 checkpoint, TensorX, `high`, October 18 | 84% | 96% | 1 | 0 | 0 | 0.46 s | 0.90 s |
| MiMo V2.6 Pro | 82% | 96% | 1 | 0 | 20 | 5.05 s | 12.48 s |
| GLM 5.3 | 81% | 85% | 6 | 8 | 0 | 1.45 s | 3.05 s |
| GLM 5.3 Flash | 81% | 90% | 0 | 5 | 10 | 1.81 s | 7.82 s |
| Beam, free on OpenCode Go, October 20 | 81% | 94% | 0 | 0 | 0 | 0.96 s | 2.11 s |
| GPT-6 Luna, low | 77% | 85% | 5 | 2 | 0 | 1.36 s | 2.56 s |
| Step 5 Preview | 77% | 85% | 6 | 0 | 95 | 6.78 s | 20.00 s |
| Mistral Large 4 | 77% | 83% | 12 | 5 | 0 | 1.07 s | 3.72 s |
| MiniMax M3.1 Flash, free on OpenCode Go, October 20 | 77% | 75% | 7 | 13 | 3 | 3.01 s | 6.54 s |
| Haiku 5.5, low, Claude Code | 76% | 85% | 6 | 0 | 0 | 0.72 s | 1.14 s |
| Space Bunny, MiniMax M3.1 Flash before release | 74% | 72% | 7 | 12 | 0 | 1.10 s | 1.68 s |

Times here come from the parallel quality run, not the one-at-a-time speed
test, so they run higher under load. Haiku 5.5 at medium and high reasoning
scored 77%, GPT-6 Luna 84% at medium and 85% at high, and DeepSeek V4.1 Flash
84% at high against 86% at low. DeepSeek's October 17 checkpoint of V4.1
Flash, which OpenCode Go serves since October 19, tied the previous one on the
same drafts: 9 dictations better and 14 worse. It missed 6 spoken
instructions where the previous checkpoint missed 1, not enough to call it a
regression. TensorX offers DeepSeek only `high` and `max` reasoning and runs
`low` as `high`; it was the fastest correction measured, but limits each key
to 60 requests a minute. Gemini 3.8 Flash, on the 91 `qwen-local`
drafts of October 9 with the current prompt, reached 87% with reasoning
`low`, every instruction right, and a 1.66-second median, and 84% with
`medium`.

