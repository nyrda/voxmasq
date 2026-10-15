# Backends

## Which backend to use

The tiers rank how well each backend serves dictation with the correction
pass on, from the [benchmark](benchmarks.md) of 91 recordings. After
correction, every S- and A-tier backend lands between 2.1% and 3.0% word error
rate, so the draft matters less than speed, price, and your hardware.

### Hosted

Every package includes them. They need an API key from the provider and
upload audio while you dictate.

| Tier | Backend | Draft WER | Corrected | Ready after stop | Price per hour | Use it when |
| --- | --- | --- | --- | --- | --- | --- |
| **S** | `vercel-api`, MAI-Transcribe-2 | 5.5% | 2.1% | 0.38 s | Not listed | You want the best result |
| **A** | `muse-api` | 10.1% | 2.5% | 0.19 s | $0.18 | You want it cheap and quick |
| **A** | `inworld-api` | 6.2% with hints | 2.8% | 2.3 s | $0.10 to $0.15 | You dictate many of your own names |
| **B** | `voxtral-api` | 9.9% | 3.2% | 1.35 s | $0.36 | You already pay Mistral |

Inworld's and Mistral's corrected figures come from earlier drafts: Inworld's
from before its vocabulary hints, Mistral's from the October 5 run.

- **MAI-Transcribe-2** has the most accurate draft of any backend without any
  hints and the best result after correction. It spells your own terms less
  often (19 of 37 in the benchmark) because it takes no hints, but the
  correction pass fixes most of those. Vercel's catalog lists no price for it;
  check before relying on it.
- **Muse** has the weakest draft, but correction brings it level with the
  best, and its text is ready fastest. Meta bills audio at $0.18 per hour,
  and new accounts start with free credit, $20 at launch, which is over 100
  hours of dictation. See Meta's
  [pricing](https://dev.meta.ai/docs/pricing-rate-limits).
- **Inworld** takes your vocabulary as hints and spells your terms best among
  the hosted backends (27 of 37), at the lowest price. Its overall accuracy on
  recordings with a term is level with MAI. It waits about 2.3 seconds after
  you stop for its stream to close.
- **Mistral** is the most expensive and no more accurate than the free
  `voxtral-local`. Use it only if you already have a Mistral account.

### Local

Free, with audio kept on your machine.

| Tier | Backend | Draft WER | Corrected | Use it when |
| --- | --- | --- | --- | --- |
| **S** | `qwen-local` | 6.9% | 2.3% | You have an AMD RDNA 3 or newer GPU, or NVIDIA with the experimental `#qwen-cuda` |
| **A** | `voxtral-local` | 8.9% | 3.0% | Your GPU has no ROCm support |

`qwen-local` takes your vocabulary as spelling hints and spells your terms
best of all backends (31 of 37). `voxtral-local` runs on any Vulkan GPU.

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
engine's provider through your own pi or Claude Code login, with
any backend, including `voxtral-local`. No audio is sent. That provider's terms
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
second for the local backends, Muse, and Vercel; `voxtral-api` and
`inworld-api` take a median 1.35 and 2.3 seconds to finalize, as Ready after
stop in the [hosted table](#hosted) shows.
Models that only transcribe a finished recording would add their whole
processing time after you stop; see
[benchmarks](benchmarks.md#transcribing-while-you-speak).

| Backend | Runs on | Audio | Credentials |
| --- | --- | --- | --- |
| `qwen-local` | Your AMD GPU through ROCm (default package), or NVIDIA through CUDA (`#qwen-cuda`) | 16 kHz, 160 ms chunks by default | None |
| `voxtral-local` | Your Vulkan GPU (`#voxtral` package) | 16 kHz, 160 ms chunks by default | None |
| `voxtral-api` | Mistral's hosted Voxtral endpoint | 16 kHz, 160 ms chunks | Mistral API key |
| `muse-api` | Meta's Muse Voice Transcribe endpoint | 24 kHz, 80 ms chunks by default | Meta API key |
| `inworld-api` | Inworld's STT endpoint | 16 kHz, 80 ms chunks | Inworld Basic credentials |
| `vercel-api` | A streaming model through Vercel AI Gateway | 16 kHz, 80 ms chunks by default | AI Gateway API key |

Every package includes the hosted backends. The API-only (`#api`) package has
no local model or inference runtime.
Switching from local to a hosted backend releases the local worker and its
GPU memory.

API keys are entered with a hidden prompt and stored in a private credential
file under `~/.config/voxmasq/credentials/`, mode 600. Interactive changes create
a new `BACKEND-UNIQUE_ID` file and save its path only when configuration succeeds.
Existing credential paths still work. `MISTRAL_API_KEY`,
`META_API_KEY`, `INWORLD_API_KEY`, and `AI_GATEWAY_API_KEY` override their
backend's file when set in the daemon's environment. Keep keys out of CLI arguments, TOML values, and
the repository.

Voxmasq sends no language hint to any hosted backend, so recognition relies
on each provider's automatic language detection.

## qwen-local

The default local backend: Qwen3-ASR 1.7B through antirez's qwen-asr C
runtime on ROCm, in the default package. Needs a wave32 AMD GPU (RDNA 3, 3.5,
or 4), its ROCm driver (`amdgpu` with `/dev/kfd`), and about 2.8 GiB VRAM.
Tested on an RX 7900 XT. Intel, older AMD, and CPU-only systems are not
supported; install the `#voxtral` package and use `voxtral-local` there.

On NVIDIA GPUs, the experimental `#qwen-cuda` package builds the same pinned
qwen-asr with the same patches and worker against its upstream CUDA backend
instead. It needs the NVIDIA driver and a Turing or newer GPU (compute
capability 7.5). The prebuilt worker comes from the project's binary cache
and links NVIDIA's unfree CUDA runtime and cuBLAS dynamically; those come from
the nix-community cache, so nothing is compiled locally. It has been verified
through ZLUDA on an RX 7900 XT, with the same transcript and memory use as the
ROCm build, but not yet on NVIDIA hardware. See
[validation](validation.md#qwen-local-on-cuda). If it fails, use
`voxtral-local` from the `#voxtral` package.

The package pins qwen-asr with three maintained patches: one keeps only the
8-bit decoder weights on the GPU, which halves its memory use; one reports the
streaming hypothesis for the live draft; and one frees the host copies of the
weights after upload, so the loaded worker uses about 0.3 GiB of RAM instead of
5 GiB. The model loads on first dictation, warms up on a second of silence, and
stays loaded by default; the overlay shows Loading model until it is ready.
`idle_timeout_seconds` unloads it as for `voxtral-local`. `doctor` checks for a
supported GPU without loading the model.

Your vocabulary terms and replacement targets are given to the model as
spelling hints with each recording, entirely on your machine. They bias
recognition toward those spellings without forcing them. The draft shows the
model's current hypothesis, updated about once a second from roughly two
seconds into the recording; its last words may still change. At stop the
model's final transcript replaces the draft, like Muse and Inworld revisions.
With correction off, live typing applies these revisions with Backspaces.
Streaming uses about a fifth of real time on an RX 7900 XT. In the
[benchmark](benchmarks.md#speech-backends-without-correction), the spelling hints made
it the most accurate local backend.

The model detects the language itself and supports 30 languages, including
English, German, French, Spanish, Italian, Portuguese, Dutch, Russian,
Chinese, Japanese, and Korean.

## voxtral-local

Voxtral Mini Realtime 4B (Q4_K) through the Nix-built voxtral.cpp worker on
Vulkan, in the `#voxtral` package, for GPUs without ROCm support. Needs a
working Vulkan GPU driver and about 2.8 GiB VRAM. Tested on
NixOS with AMD RADV; NVIDIA is untested and there is no CPU fallback.

The model loads on first dictation and stays loaded by default; set
`idle_timeout_seconds` to unload it after an idle interval. The next
recording buffers speech in RAM while the model reloads, and the overlay shows
Loading model until it is ready. `doctor` checks for
a Vulkan device without loading the model.

The local model is natively multilingual: English, Chinese, Hindi, Spanish,
Arabic, French, Portuguese, Russian, German, Japanese, Korean, Italian, and
Dutch.

## voxtral-api

Mistral's hosted Voxtral realtime endpoint using model
`voxtral-mini-transcribe-realtime-2602` with a requested 480 ms streaming
delay. Audio is 16 kHz mono `pcm_s16le`; chunks default to 160 ms. Text
arrives as append-only deltas, like local inference, and can be typed live
with correction off.

- Signup and keys: create a key in the
  [Mistral console](https://console.mistral.ai/), then run
  `voxmasq backend configure voxtral-api`.
- Price: **$0.36 per hour** of audio input ($0.006 per minute), per the
  [model card](https://docs.mistral.ai/models/model-cards/voxtral-mini-transcribe-realtime-26-02)
  and [API pricing](https://mistral.ai/pricing/api/).
- Protocol: [realtime transcription docs](https://docs.mistral.ai/studio/audio/speech_to_text/realtime_transcription).
- Languages: natively multilingual with automatic language detection —
  Mistral names "English, Spanish, French, Portuguese, Hindi, German, Dutch,
  Italian, to name a few" in the
  [Voxtral announcement](https://mistral.ai/news/voxtral/). Voxmasq sends no
  language hint.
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
`doctor` reports the lookup as `model`. Batch models through the REST
endpoint are a possible follow-up.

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
