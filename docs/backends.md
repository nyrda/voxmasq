# Backends

## Which backend to use

The tiers rank how well each backend serves dictation with the correction
pass on, from the [benchmark](benchmarks.md) of 91 recordings. After
correction with GPT-6.1 Terra (the default), every active backend lands between
1.5% and 3.0% word error rate, so the draft matters less than speed, price, and
your hardware.

### Hosted

Every package includes them. They need an API key from the provider and
upload audio while you dictate.

| Tier | Backend | Draft WER | Corrected | Ready after stop | Price per hour | Use it when |
| --- | --- | --- | --- | --- | --- | --- |
| **S** | `vercel-api`, MAI-Transcribe-2 | 5.5% | 2.0% | 0.38 s | Not listed | You want the best balance of draft quality and speed |
| **S** | `openai-api`, GPT Live Transcribe | 5.6% with keywords | 2.6% | 0.80 s | $1.02, covered by ChatGPT Pro credits | You have ChatGPT Pro or Business, or dictate many of your own names |
| **A** | `inworld-api` | 6.2% with hints | 1.5% | 2.3 s | $0.10 to $0.15 | You want the highest corrected accuracy at low cost and do not mind a ~2 s wait |
| **A** | `muse-api` | 10.1% | 3.0% | 0.19 s | $0.18 | You want it cheap and quick |
| **A** | `voxtral-api` | 6.4% with context bias | 2.8% | 1.8 to 2.1 s | $0.48, $0.53 in the EU | You want an EU endpoint, or dictate with correction off |

Corrected figures come from GPT-6.1 Terra (low reasoning, Fast tier) on the
same 91 recordings. With GPT-6.2 Sol, the six backends land between 1.3% and
2.7% WER. Mistral's figures are Voxtral Mini Transcribe Realtime 3 with the
benchmark vocabulary as context bias, Inworld's use its key-term hints, and
OpenAI's use keywords.

- **MAI-Transcribe-2** has the most accurate draft of any backend without any
  hints and reaches 2.0% WER (90% fully right) after correction, ready 0.38 s
  after you stop. It spells your own terms less often (19 of 37 in the
  benchmark) because it takes no hints, and the correction pass fixes most of
  those. Vercel's catalog lists no price for it, so check before relying on it.
- **GPT Live Transcribe** has a draft level with MAI's, 5.6% against 5.5%, and
  spells your terms best of all backends (36 of 37), so recordings with a term
  come out as accurate as those without. After correction it reaches 2.6% WER
  with GPT-6.1 Terra and 2.2% with GPT-6.2 Sol, and its text is ready 0.8
  seconds after you stop. At $1.02 per hour it is the most expensive hosted
  backend, though the API credits included with ChatGPT Pro and Business plans
  cover it.
- **Inworld** takes your vocabulary as hints and spells 27 of 37 terms right at
  the lowest price ($0.10 to $0.15 per hour). With hints enabled, it achieved
  the best corrected accuracy of any backend in the benchmark (1.5% WER and 93%
  fully right with Terra, 1.3% and 96% with GPT-6.2 Sol). Its main drawback is
  waiting about 2.3 seconds after you stop for its stream to close.
- **Muse** has the weakest draft, and correction brings it down to 3.0% WER
  (2.7% with GPT-6.2 Sol) while delivering its text fastest (0.19 s after
  stop). Meta bills audio at $0.18 per hour, and new accounts start with free
  credit, $20 at launch, which is over 100 hours of dictation. See Meta's
  [pricing](https://dev.meta.ai/docs/pricing-rate-limits).
- **Mistral** takes your vocabulary as context bias and spells your terms
  second best of all backends (35 of 37), after GPT Live Transcribe, so its
  draft alone is as good as `qwen-local`'s and MAI's. After correction that
  lead disappears (2.8% WER and 84% fully right with Terra): the correction
  pass fixes term spellings anyway, and Realtime 3's remaining mistakes are
  real words, such as "rewrites" for "revises", that read as plausible. It
  waits about 2 seconds after you stop and is the second most expensive hosted
  backend, though it is the only one with an EU endpoint (`region = "eu"`),
  which returned the same transcripts. Use it for EU processing, with
  correction off, or if you already pay Mistral. See
  [benchmarks](benchmarks.md#mistral-realtime-3) and
  [validation](validation.md#mistral-realtime-3-context-bias-october-20-2026).

### Local

Free, with audio kept on your machine.

| Tier | Backend | Draft WER | Corrected | Use it when |
| --- | --- | --- | --- | --- |
| **S** | `qwen-local` | 6.1% | 2.0% | You have a GPU with a Vulkan driver |
| **B** | `qwen-local`, 0.6B on the CPU | 9.7% | 4.5%, with Sonnet 5.5 | You have no fitting GPU and want it local |

`qwen-local` takes your vocabulary as spelling hints and spells 30 of 37
terms right, behind GPT Live Transcribe with keywords and Mistral's Realtime 3
with context bias. Its
figures come from its llama.cpp worker on October 21, which beat the qwen-asr
runtime it replaced; see
[benchmarks](benchmarks.md#qwen-local-on-llamacpp). It is the only local
backend: Voxtral Mini Realtime, the other local model benchmarked, had a
weaker draft than qwen-asr in the same run, 8.9% against 6.9%, and fell
further behind on recordings with a technical term.

Without a GPU, `qwen-local` runs Qwen3-ASR 0.6B on the processor, the
`small-cpu` setup. On an 8-core Ryzen 7 5800X3D the text was ready a
median 0.7 seconds after you stop, with about 3.5 cores busy while you speak
and 1.5 GB of RAM. Corrected with Sonnet 5.5, it got 85% of dictations fully
right, level with 1.7B on a GPU at 86%. But its remaining errors are twice as
many words, 4.5% against 2.7% with the same model, mostly because it
sometimes writes English speech in German, which the correction pass keeps.
See [models and devices](#models-and-devices).

### Tested, not supported

These models were benchmarked as well and are not Voxmasq backends. Most can
only transcribe a finished recording, which adds their whole processing time
after you stop; see
[transcribing while you speak](benchmarks.md#transcribing-while-you-speak).

| Tier | Model | Why not |
| --- | --- | --- |
| **C** | Whisper large-v3 | Accurate, but not real-time: it starts when you stop, and took 2 to 5 seconds after each 10-second dictation |
| **C** | Whisper large-v3-turbo | Not real-time, and less accurate than large-v3 |
| **C** | Parakeet TDT 0.6B v3 | Not real-time in its usual runtimes and takes no vocabulary hints. A parakeet.cpp build streams, but had 9.5% word errors where `qwen-local` had 7.7% |
| **C** | Cohere's ASR model | Not real-time, and cannot detect the language: you have to set it per dictation |
| **C** | ARK-ASR 0.6B | Streams, but had 10.8% word errors where `qwen-local` had 7.7% |
| **D** | ARK-ASR 3B | Translated German dictations into English |
| **D** | Nemotron 3.5 streaming | Real-time, but two to four times the word errors of the supported backends |
| **D** | VibeVoice ASR streaming 1.5B | Real-time, but two to four times the word errors of the supported backends |
| **D** | GPT-Live through Codex | Built for conversation: it spoke a reply to five of six dictations, and its transcript trailed every supported backend |

See [benchmarks](benchmarks.md#other-speech-models) for the numbers.

## Privacy

Local inference keeps audio on your machine. Every hosted backend uploads
microphone audio to its provider **during dictation** so it can be
transcribed. Voxmasq itself saves no audio to disk, keeps no idle connection,
and sends no idle silence. Recording starts capture alongside connection
setup and sends the buffered opening audio once the session is ready.

Using a hosted backend bills that provider account and is subject to the
provider's data handling and retention. Check the provider's current terms
before dictating sensitive material. Live API checks, including
`demo --sample` against a hosted backend, open real sessions and may bill.

The correction pass is separate from the backend. When it is enabled, which is
the default, the draft transcript text, your vocabulary terms and replacement
targets, and the phrases of your spoken instructions go to the correction
engine's provider through your own pi, Claude Code, or Codex login, with
any backend, including `qwen-local`. No audio is sent. That provider's terms
and your plan's usage limits apply; each recording makes a short warm-up
request plus one request per corrected chunk. Most of each request is a fixed
prompt that providers cache, so recordings a few minutes apart cost less. Set
`enabled = false` under `[correction]` to keep local transcripts on your
machine. See [the correction pass](correction.md) for models, cost, and data
retention.

Prices below were correct at the linked pages when this was written; providers
change them, so confirm before use.

## Overview

Every backend is a real-time model that transcribes while you speak, so the
wait after stop does not grow with how long you talked. It is a fraction of a
second for `qwen-local`, Muse, and Vercel, and 0.8 seconds for OpenAI.
`voxtral-api` and `inworld-api` take a median 1.8 to 2.1 and 2.3 seconds to
finalize, as Ready after stop in the [hosted table](#hosted) shows.
Models that only transcribe a finished recording would add their whole
processing time after you stop; see
[benchmarks](benchmarks.md#transcribing-while-you-speak).

| Backend | Runs on | Audio | Credentials |
| --- | --- | --- | --- |
| `qwen-local` | Your GPU through Vulkan (default package), NVIDIA through CUDA (`#qwen-cuda`), or the CPU with the 0.6B model | 16 kHz, 160 ms chunks by default | None |
| `voxtral-api` | Mistral's hosted Voxtral endpoint | 16 kHz, 160 ms chunks | Mistral API key |
| `muse-api` | Meta's Muse Voice Transcribe endpoint | 24 kHz, 80 ms chunks by default | Meta API key |
| `inworld-api` | Inworld's STT endpoint | 16 kHz, 80 ms chunks | Inworld Basic credentials |
| `vercel-api` | A streaming model through Vercel AI Gateway | 16 kHz, 80 ms chunks by default | AI Gateway API key |
| `openai-api` | OpenAI's GPT Live Transcribe endpoint | 24 kHz, 80 ms chunks by default | OpenAI API key |

Every package includes the hosted backends. The API-only (`#api`) package has
no local model or inference runtime.
Switching from local to a hosted backend releases the local worker and its
GPU memory.

API keys are entered with a hidden prompt and stored in a private credential
file under `~/.config/voxmasq/credentials/`, mode 600. Interactive changes create
a new `BACKEND-UNIQUE_ID` file and save its path only when configuration succeeds.
Existing credential paths still work. `MISTRAL_API_KEY`,
`META_API_KEY`, `INWORLD_API_KEY`, `AI_GATEWAY_API_KEY`, and `OPENAI_API_KEY`
override their backend's file when set in the daemon's environment. Keep keys out of CLI arguments, TOML values, and
the repository.

Voxmasq sends no language hint to any hosted backend, so recognition relies
on each provider's automatic language detection. `voxtral-api`,
`inworld-api`, and `openai-api` receive your vocabulary terms and replacement
targets with each recording.

## qwen-local

The local backend: Qwen3-ASR through Voxmasq's own llama.cpp worker. No
package includes the model: `voxmasq setup`, `voxmasq model use`, or
`voxmasq model download` fetches it. The 1.7B model runs on any GPU with a Vulkan
driver and needs about 2.8 GiB VRAM. Tested on an AMD RX 7900 XT, a Steam Deck, and an
Intel Arc A310 on Linux, and NVIDIA's Vulkan driver is untested. The smaller 0.6B
model also runs on the CPU. See [models and devices](#models-and-devices).

The package carries Mesa's Vulkan drivers for AMD, Intel, and NVIDIA (NVK)
from its own nixpkgs. Mesa only loads into a program built against a glibc at
least as new as its own, so these keep the worker working when the system's
Mesa is newer than the package. The system's drivers, such as NVIDIA's, still
load, and the worker uses one device per GPU.

On NVIDIA GPUs, the experimental `#qwen-cuda` package builds the same worker
against llama.cpp's CUDA backend instead. It needs the NVIDIA driver and a
Turing or newer GPU (compute capability 7.5). The worker is not in the
project's binary cache: Nix compiles it locally, which can take an hour or
more. It links NVIDIA's unfree CUDA runtime and cuBLAS dynamically, which come
from the nix-community cache. It is untested on NVIDIA hardware. See
[validation](validation.md#qwen-local-on-cuda). If it fails, the default
package runs on NVIDIA's Vulkan driver.

The worker runs the audio encoder through llama.cpp's libmtmd and the decoder
through libllama, with the streaming method of antirez's qwen-asr: it decodes
every second, leaves the last five tokens open for revision, and encodes each
completed 8-second window once. At most 32 seconds of audio and 150 tokens of
text stay in context. On a GPU too slow for one-second steps, a step takes
every whole second that arrived while the last one ran, so the draft updates
every two or three seconds and the stream keeps up; the Arc A310 and the Steam
Deck do this. Unlike qwen-asr, the worker never drops its context to
re-anchor, which lost or repeated text in long dictations.

The model loads on first dictation in a few seconds, warms up on one to
eight seconds of silence, and stays loaded by default; the overlay shows
Loading model until it is ready. The loaded worker uses about 0.5 GiB of RAM.
Set `idle_timeout_seconds` to unload it after an idle interval; the next
recording buffers speech in RAM while it reloads. `doctor` reports the device
and model it would load, without loading it.

Your vocabulary terms and replacement targets are given to the model as
spelling hints with each recording, entirely on your machine. They bias
recognition toward those spellings without forcing them. The draft shows the
model's current hypothesis, updated about once a second from roughly two
seconds into the recording; its last words may still change. At stop the
model's final transcript replaces the draft, like Muse and Inworld revisions.
With correction off, live typing applies these revisions with Backspaces.
Streaming uses about an eighth of real time on an RX 7900 XT. In the
[benchmark](benchmarks.md#speech-backends-without-correction), the spelling
hints made it spell 30 of 37 terms right, behind `openai-api` with keywords
and `voxtral-api` with context bias.

The model detects the language itself and supports 30 languages, including
English, German, French, Spanish, Italian, Portuguese, Dutch, Russian,
Chinese, Japanese, and Korean.

### Models and devices

`model` chooses between Qwen3-ASR 1.7B and 0.6B, and `device` between the GPU
and the CPU. With both on `auto`, the default, Voxmasq asks the worker for a
GPU when it first loads. It runs 1.7B on a GPU, and 0.6B on the CPU when there
is none. It never picks 1.7B for the CPU by itself: that has to be set.
`threads` sets the CPU threads, half the hardware threads by default.

Voxmasq downloads the models when you choose one: 2.8 GB for 1.7B and 1.2 GB
for 0.6B. `voxmasq setup` asks, and `voxmasq model use large-gpu`,
`small-gpu`, or `small-cpu` downloads one and sets `model` and `device`. See [Qwen models](configuration.md#qwen-models).

The 91 benchmark recordings on October 31, 2026, played at speaking pace on a
Ryzen 7 5800X3D and an RX 7900 XT, corrected with Sonnet 5.5:

| | 1.7B, GPU | 0.6B, GPU | 0.6B, CPU | 1.7B, CPU |
| --- | --- | --- | --- | --- |
| Draft WER | 6.1% | 10.2% | 9.7% | 6.1% |
| Corrected WER | 2.7% | 5.3% | 4.5% | Not measured |
| Corrected fully right | 86% | 85% | 85% | Not measured |
| Ready after stop, median / 90th percentile | 0.13 / 0.23 s | 0.10 / 0.17 s | 0.74 / 1.3 s | 2.6 / 3.9 s |
| CPU cores busy while you speak | 0.05 | 0.04 | 3.5 | 6.5 |
| Memory | 0.5 GB RAM, 2.8 GB VRAM | 0.3 GB RAM, 1.4 GB VRAM | 1.5 GB RAM | 3.0 GB RAM |

RAM includes the GPU driver's buffers in system memory.

On the CPU, 0.6B keeps up with speech using under half of this processor.
1.7B is as accurate there as on the GPU but computes 1.2 seconds per second
of audio. Its steps grow until they keep up, so its draft updates every few
seconds and the text arrives seconds after you stop. A processor with fewer
or slower cores than this one lags more, so try `voxmasq demo` first.

0.6B wrote 3 of the 66 English recordings by this German speaker in German,
which the correction pass kept, and spelled 27 or 28 of the 37 terms right,
against 30 for 1.7B. On a GPU it needs half the VRAM of 1.7B, for GPUs with
less than about 3 GiB free. See
[benchmarks](benchmarks.md#qwen-local-06b-and-the-cpu).

## voxtral-api

Mistral's hosted Voxtral realtime endpoint using model
`voxtral-mini-transcribe-realtime-3`, Voxtral Mini Transcribe Realtime 3, a
public preview, with a requested 480 ms streaming delay. Audio is 16 kHz mono
`pcm_s16le`; chunks default to 160 ms. Text arrives as append-only deltas and
can be typed live with correction off.

Your vocabulary terms and replacement targets are sent as the session's
`context_bias` before any audio. They bias spelling without forcing it, and
Mistral says a keyphrase fixes a term more reliably than a description.
Mistral sets no term limit; entries share the model's context window with the
audio. A long list biases each term less, so keep the vocabulary to names you
actually say. See [vocabulary](vocabulary.md#recognition-hints).

- Signup and keys: create a key in the
  [Mistral console](https://console.mistral.ai/), then run
  `voxmasq backend configure voxtral-api`.
- Region: `region = "global"` (default) uses `api.mistral.ai`, where Mistral
  commits to no inference location. `"eu"` uses `api.eu.mistral.ai`, which
  keeps inference in the EU and EFTA, and `"us"` uses `api.us.mistral.ai`,
  which keeps it in the US. The same key works for all three. Mistral bills
  regional endpoints at 1.1 times list price, and account data, keys, and
  billing may still be handled elsewhere; see
  [regional inference](https://docs.mistral.ai/inference/regional-inference).
- Price: **$0.48 per hour** of audio input ($0.008 per minute), per the
  [model card](https://docs.mistral.ai/models/voxtral-mini-transcribe-realtime-3-0)
  and [API pricing](https://mistral.ai/pricing/api/).
- Protocol: [realtime transcription docs](https://docs.mistral.ai/studio/audio/speech-to-text/transcribe-in-realtime)
  and [context biasing](https://docs.mistral.ai/studio/audio/speech-to-text/bias-context-and-vocabulary).
- Languages: over 35 with automatic language detection, including English,
  German, French, Spanish, Italian, Portuguese, Dutch, Japanese, and Korean,
  per the [Voxtral 3 announcement](https://mistral.ai/news/voxtral-3/).
  Voxmasq sends no language hint.
- Terms: check Mistral's current terms of service and privacy policy before
  dictating sensitive material.

## muse-api

Meta's Muse Voice Transcribe model `muse-voice-transcribe-1.0` over
`wss://api.meta.ai/v1/asr/realtime`, in push-to-talk mode with cumulative
partial transcripts. Capture defaults to 24 kHz in 80 ms chunks (the model's
native rate); 16 kHz and 160 ms chunks are also supported. Authentication
goes in the handshake frame, matching the
[guide](https://dev.meta.ai/docs/speech-to-text).

Muse emits revisable transcript snapshots. With correction on, each snapshot
replaces the draft shown in the overlay. Finished sentences of the snapshots
are corrected while you speak, one whose words change later is corrected
again, and only the final text is delivered. With correction off,
Voxmasq types partials immediately and corrects them through ordered Backspace
macros, so keep focus and the cursor at the dictation's end until playback
finishes. Stdout prints only the final transcript.

- Signup and keys: get started at [dev.meta.ai](https://dev.meta.ai/), then
  run `voxmasq backend configure muse-api`. Model details:
  [Muse Voice Transcribe](https://developer.meta.com/ai/models/muse-voice-transcribe/).
- Price: **$0.18 per hour** of audio processed, billed per minute with
  streaming and file transcription priced the same; audio time is rounded
  down to whole seconds. Per
  [pricing and rate limits](https://dev.meta.ai/docs/pricing-rate-limits).
  Usage is metered by audio minutes and limited by concurrent streams and
  streams per hour rather than tokens.
- Languages: **25 supported languages with code-switching** — Arabic,
  Bengali, Dutch, English, French, German, Hebrew, Hindi, Indonesian,
  Italian, Japanese, Kannada, Korean, Malay, Mandarin Chinese, Marathi,
  Polish, Portuguese, Spanish, Tagalog, Tamil, Telugu, Thai, Turkish, and
  Vietnamese. A `languageBias` hint exists in the API, but Voxmasq does not
  send it; the model detects the language on its own. Per the
  [speech-to-text guide](https://dev.meta.ai/docs/speech-to-text).
- Terms: check Meta's current terms and privacy policy before dictating
  sensitive material.

## inworld-api

Inworld STT-1 realtime at
`wss://api.inworld.ai/stt/v1/transcribe:streamBidirectional` using model
`inworld/inworld-stt-1`. Audio is 16 kHz mono with 80 ms chunks by default
(160 ms also supported). The client uses automatic turn detection within the
60-second recording limit; Stop sends only `closeStream`, which finalizes
pending audio. See the
[streaming endpoint reference](https://docs.inworld.ai/api-reference/sttAPI/speechtotext/transcribe-stream-websocket).

Inworld emits revisable snapshots with punctuation and segment revisions.
As with Muse, they update the draft with correction on, and finished
sentences are corrected while you speak. With correction off, the same
focus/cursor rule as Muse applies.
Stdout prints only the final transcript.

Your vocabulary terms and replacement targets are sent as Inworld key terms
(`prompts`) with each recording. They bias recognition without forcing the
spelling. Inworld accepts up to 100 terms with a limited character set; see
[vocabulary](vocabulary.md#recognition-hints) for what Voxmasq skips.

- Signup and keys: create an API key in the Inworld portal (see
  [API key docs](https://docs.inworld.ai/administration/api-keys)), then run
  `voxmasq backend configure inworld-api` and enter the Basic / Base64
  credentials with STT access.
- Price: **STT $0.15 per hour** on the On-Demand plan, **$0.10 per hour** on
  Creator, Builder, Developer, and Growth plans. Per
  [Inworld pricing](https://inworld.ai/pricing).
- Languages: **30 supported languages** for `inworld/inworld-stt-1` with
  automatic detection: Arabic (ar), Cantonese (yue), Chinese (zh), Czech
  (cs), Danish (da), Dutch (nl), English (en), Filipino (fil), Finnish (fi),
  French (fr), German (de), Greek (el), Hindi (hi), Hungarian (hu),
  Indonesian (id), Italian (it), Japanese (ja), Korean (ko), Macedonian (mk),
  Malay (ms), Persian (fa), Polish (pl), Portuguese (pt), Romanian (ro),
  Russian (ru), Spanish (es), Swedish (sv), Thai (th), Turkish (tr), and
  Vietnamese (vi). The API accepts an optional language hint, but Voxmasq
  does not send one; Inworld notes hints help most on short utterances where
  auto-detection has little context. Per
  [language support](https://docs.inworld.ai/stt/languages).
- Terms: check Inworld's current terms of service and privacy policy before
  dictating sensitive material. Your vocabulary is sent along with the audio.

## vercel-api

A streaming transcription model through
[Vercel AI Gateway](https://vercel.com/docs/ai-gateway), over
`wss://ai-gateway.vercel.sh/v4/ai/transcription-model`. `model` selects it and
defaults to `microsoft/mai-transcribe-2-streaming`. One gateway key reaches
every model; Vercel bills it and forwards audio to that model's provider.

The protocol is the AI SDK's experimental transcription-stream envelope, marked
beta and rolling out gradually; it may change without notice. Voxmasq sends a
start frame with the audio format, raw PCM16 in binary frames, and an
audio-done frame at stop. No language hint, vocabulary, or provider options
are sent.

Models send a mix of confirmed deltas, provisional partial text, and final
segments. Voxmasq builds the draft from all of them and emits it as a
revisable snapshot, like Muse and Inworld: with correction on, it updates the
draft, and finished sentences are corrected while you speak; with correction
off, live typing applies revisions with ordered Backspace macros. The gateway's
final text replaces the draft at stop. Gateway warnings about the session appear in
the result metrics as `provider_warnings`.

Only streaming models work: the
[model catalog](https://ai-gateway.vercel.sh/v1/models) tags them
`websocket-transcription`. `backend configure` and `setup` look the model up
there and reject batch-only models such as `openai/whisper-1`, listing the
streaming ones; if the catalog is unreachable they save with a warning.
`doctor` reports the lookup as `model`. `voxmasq backend models vercel-api`
lists the streaming models with their names, as the settings app's Model
button does. Picking one there also sets `sample_rate` for the models in the
table below that take one rate. Batch models through the REST endpoint are a possible follow-up.

| Model | Rate | Live check, October 5, 2026 |
| --- | --- | --- |
| `microsoft/mai-transcribe-2-streaming` (default) | 16 or 24 kHz | Correct; partials about every 0.25 s |
| `openai/gpt-realtime-whisper` | 24 kHz | Correct; frequent deltas |
| `spacexai/grok-stt` | 16 kHz | Correct; few, utterance-sized partials |
| `google/gemini-3.5-transcribe-live` | 16 kHz | Stopped after its first segment and lost the rest |

Set `sample_rate` to a rate the model accepts; the gateway rejects others when
the session starts. `chunk_ms` is 80 or 160.

- Keys: create an AI Gateway API key in the Vercel dashboard, then run
  `voxmasq backend configure vercel-api`. `AI_GATEWAY_API_KEY` overrides the
  credential file.
- Price: per the catalog, Gemini live is $0.54 per hour, GPT realtime Whisper
  $1.02 per hour, and Grok STT $0.10 per hour of audio. The catalog lists no
  price for MAI-Transcribe-2-Streaming; check the
  [model page](https://vercel.com/ai-gateway/models) before relying on it.
- Data: the catalog marks the MAI model zero data retention and no training.
  Audio still reaches Vercel and the model's provider; check both providers'
  terms before dictating sensitive material.
- Limits: Vercel documents no limits for streaming transcription. Its realtime
  limits are a 25-minute session, 5 idle minutes, and 30 seconds to the first
  client message; Voxmasq sends the start frame right after connecting and
  records at most 60 seconds.

## openai-api

OpenAI's GPT Live Transcribe, `gpt-live-transcribe`, in a Realtime
transcription session over
`wss://api.openai.com/v1/realtime?intent=transcription`. It is the model
OpenAI recommends for live transcription. Audio is 24 kHz mono PCM16, the only
rate these sessions accept, in 80 ms chunks by default, and 160 ms chunks are
also supported. See the
[realtime transcription guide](https://developers.openai.com/api/docs/guides/realtime-transcription).

Voxmasq turns turn detection off and commits the audio once, at stop. The
model sends text while you speak, which Voxmasq joins into the draft, and at
stop its completed transcript replaces the draft. This makes it a revisable
backend like Muse and Inworld. With correction on, finished sentences are
corrected while you speak and only the final text is delivered. With
correction off, live typing applies the final revision with Backspaces, and
stdout prints only the final transcript. A recording under 100 ms ends empty,
since OpenAI rejects committing that little audio.

Your vocabulary terms and replacement targets are sent as keywords, which
guide recognition without being required in the output. OpenAI rejects the
whole session for a keyword containing `<` or `>`, so Voxmasq skips those
and notes them once in the daemon log. Voxmasq sends no prompt, language, or
noise reduction setting, and the model detects the language itself.

In the [benchmark](benchmarks.md#openai-gpt-live-transcribe) its draft had
5.6% word errors, level with MAI-Transcribe-2, and spelled 36 of 37 terms,
the most of any backend. Its text was ready a median 0.8 seconds after the
audio ended.

- Keys: create an API key on the
  [API keys page](https://platform.openai.com/api-keys), then run
  `voxmasq backend configure openai-api`. `OPENAI_API_KEY` overrides the
  credential file.
- Price: **$0.017 per minute**, $1.02 per hour of audio, per
  [pricing](https://developers.openai.com/api/docs/pricing). ChatGPT Pro and
  eligible Business plans include monthly API credits that cover Realtime
  usage. Claim them in ChatGPT under Settings, Billing, and choose the API
  organization your key belongs to. Unused credits expire with each billing
  cycle. See
  [API credits for ChatGPT subscriptions](https://help.openai.com/en/articles/20001626-api-credits-benefit-for-eligible-chatgpt-subscriptions).
- Errors: Voxmasq names a rejected key, an exhausted quota or spend limit, and
  a rate limit by their error code, without OpenAI's message.
- Data: OpenAI does not train on API data unless you opt in, and keeps abuse
  monitoring logs for up to 30 days. Zero data retention needs OpenAI's
  approval. See [your data](https://developers.openai.com/api/docs/guides/your-data).
- Limits: a Realtime session lasts at most 60 minutes, and Voxmasq records at
  most 60 seconds.
