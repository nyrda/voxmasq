# Backends

## Which backend to use

Seven backends show a live draft. Two return the finished text in one pass
with GPT-6.3 Astra by default. Compare [accuracy and wait after stop](benchmarks.md#speech-backends)
alongside cost and where your audio goes.

| Tier | Backend | Runs | Draft WER | Final WER / right | Draft / finished after stop | Price | Best for |
| --- | --- | --- | ---: | --- | ---: | --- | --- |
| **S** | [`gemini-api`](#gemini-api) (Transcribe Live 1) | Hosted | 3.5% | 2.4% / 89% | 0.14 / 0.82 s | $0.38/hr (Google AI credits) | Most accurate draft, fast and cheap |
| **S** | [`qwen-local`](#qwen-local) (1.7B GPU) | Local | 6.1% | 2.2% / 89% | 0.12 / 0.82 s | Local | Local GPU dictation |
| **S** | [`vercel-api`](#vercel-api) (MAI-Transcribe-2) | Hosted | 5.5% | 1.9% / 91% | 0.26 / 0.88 s | $0.54/hr (promo) | Fast draft and high accuracy |
| **S** | [`openai-api`](#openai-api) (GPT Live) | Hosted | 5.6% | 2.0% / 88% | 0.87 / 1.85 s | $1.02/hr (Pro credits) | Best custom term spelling (36/37) |
| **S** | [`openai-responses`](#openai-responses) (Astra Standard) | Hosted | — | 1.36% / 79 of 81 | — / 1.59 s | ~$6.40 per 1,000 | Lower API cost for one pass |
| **S** | [`openai-responses`](#openai-responses) (Astra Fast) | Hosted | — | 1.04% / 79 of 81 | — / 1.30 s | ~$12.81 per 1,000 | Shortest one-pass wait |
| **S** | [`openai-codex`](#openai-codex) (Astra Standard) | Hosted | — | 1.11% / 89 of 91 | — / 2.81 s | ChatGPT plan | One pass with your Codex login |
| **S** | [`openai-codex`](#openai-codex) (Astra Fast) | Hosted | — | 1.20% / 87 of 91 | — / 2.68 s | ChatGPT plan | Shorter wait through Codex |
| **A** | [`inworld-api`](#inworld-api) | Hosted | 6.2% | 1.7% / 93% | 2.23 / 3.25 s | $0.10–$0.15/hr | Best accuracy with Sonnet at low cost |
| **A** | [`muse-api`](#muse-api) | Hosted | 10.1% | 3.9% / 82% | 0.20 / 0.88 s | $0.18/hr | Fast hosted finalization and cheap |
| **A** | [`voxtral-api`](#voxtral-api) (Realtime 3) | Hosted | 6.3% | 2.4% / 85% | 1.32 / 2.30 s | $0.48/hr ($0.53 EU) | EU endpoint (`region = "eu"`) or live typing |
| **B** | [`qwen-local`](#qwen-local) (0.6B CPU) | Local | 9.7% | 4.5% / 85% | 0.51 / 1.21 s | Local | Local dictation without a GPU |

Live drafts use Sonnet 5.5 on 91 recordings. The CPU ran on a Ryzen 7 5800X3D.
Both one-pass backends default to Standard. Fast can use more of your ChatGPT
allowance or double the API cost. Median waits come from earlier runs with WAV
for Codex and prompt warmup for Responses (12 timed clips per speed).
Responses estimates exclude warmup and cover 1,000 dictations.

![Voxmasq settings app Transcription page showing microphone level, local Qwen3-ASR models, and hosted providers](images/settings-transcription.png)

Every package includes all eight hosted backends, while the API-only Nix package
(`#api`) omits the local worker. Switching away from `qwen-local` releases the
local worker and its GPU memory. Voxmasq sends no language hint to any hosted
backend, relying on each provider's auto-detection. Prices reflect the linked
pages when written and may change.

## Privacy

- **Local vs hosted audio.** `qwen-local` keeps all audio on your machine.
  `openai-codex` sends the whole recording through Codex at stop. Other
  hosted backends stream audio during dictation, buffering opening audio while
  connecting. Voxmasq keeps audio in memory. Live checks (such as
  `voxmasq demo --sample`) open real provider sessions and may bill.
- **Credentials.** API keys are entered via hidden prompt and stored in private
  `0600` files under `~/.config/voxmasq/credentials/` (named
  `BACKEND-UNIQUE_ID`), never in `config.toml` or CLI arguments. Environment
  variables (`MISTRAL_API_KEY`, `META_API_KEY`, `INWORLD_API_KEY`,
  `AI_GATEWAY_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`) override their backend's file in the
  daemon environment.
- **Vocabulary hints.** `voxtral-api`, `inworld-api`, `openai-api`, `gemini-api`, both
  one-pass backends, and `vercel-api` with Google's models receive your vocabulary terms and replacement
  targets with each recording.
- **Correction pass.** With one-pass dictation, OpenAI also receives the instruction names,
  phrases and prompts when correction is on. Other backends use a separate
  correction pass. When enabled (default),
  draft text, vocabulary terms/targets, and instruction phrases/prompts go to
  your correction provider through your own `pi`, Claude Code, or Codex login,
  even with `qwen-local` (no audio is sent). Set `enabled = false` under
  `[correction]` to keep local transcripts on your machine. See
  [the correction pass](correction.md).

## qwen-local

Local Qwen3-ASR streaming through Voxmasq's own `llama.cpp` worker (`libmtmd` +
`libllama`).

- **Model and audio:** Qwen3-ASR 1.7B or 0.6B, 16 kHz / 160 ms chunks, revisable
  snapshots updated roughly every second (leaving the last 5 tokens open and
  capping context at 32 s audio / 150 tokens).
- **Pricing:** Local (no API fee, runs on your GPU or CPU). No package bundles
  weights (2.8 GB for 1.7B, 1.2 GB for 0.6B).
- **Vocabulary hints:** Qwen uses your spelling hints locally (30/37 terms in
  the benchmark). With [correction](#privacy) enabled, Voxmasq also sends
  those terms and replacement targets to your correction provider.
- **Languages:** 30 languages with auto-detection (including English, German,
  French, Spanish, Italian, Portuguese, Dutch, Russian, Chinese, Japanese, and
  Korean).
- **Setup:** `voxmasq setup` or `voxmasq model use large-gpu` (`small-gpu`,
  `small-cpu`), or `voxmasq model download`.
- **Key notes:** Loads on first dictation in a few seconds (overlay shows
  `Loading model`) and stays resident (~0.5 GiB RAM) unless
  `idle_timeout_seconds` is set (reloads while buffering speech in RAM).
  `voxmasq doctor` reports the target model/device without loading. Tested on
  AMD RX 7900 XT, Steam Deck, AMD Radeon Vega iGPU, Intel Arc A770 and A310,
  and NVIDIA RTX 5060 Ti and RTX 4060 Ti (slower GPUs adapt step size automatically to keep up,
  see [local hardware benchmarks](benchmarks.md#local-hardware)). Nix packages
  bundle Mesa
  Vulkan drivers alongside system drivers, and NVIDIA's own driver serves
  Vulkan on NVIDIA. Experimental `#qwen-cuda` builds locally against CUDA
  (Turing / compute capability 7.5+, falls back to the default Vulkan build).
  With driver 595, both packages ran 1.7B and 0.6B on both cards, and 1.7B
  finished a median 0.06 s after stop with CUDA and 0.08 s with Vulkan on the
  RTX 5060 Ti, and 0.11 s and 0.15 s on the RTX 4060 Ti.
  See [lab/nvidia](../lab/nvidia/README.md).

### Models and devices

`model` (`auto`, `1.7b`, `0.6b`), `device` (`auto`, `gpu`, `cpu`), and `threads`
(default half of hardware threads) control execution. With both on `auto`,
Voxmasq picks **1.7B on a GPU** and **0.6B on the CPU** (1.7B on CPU must be set
explicitly). See [Qwen models](configuration.md#qwen-models).

| Setup | Model / device | Ready after stop (med / p90) | Memory | Notes |
| --- | --- | --- | --- | --- |
| `large-gpu` | 1.7B GPU | 0.09 / 0.16 s | 0.5 GB RAM, 2.8 GB VRAM | Default with a GPU (RX 7900 XT) |
| `small-gpu` | 0.6B GPU | 0.10 / 0.17 s | 0.3 GB RAM, 1.4 GB VRAM | For GPUs under ~3 GiB free VRAM |
| `small-cpu` | 0.6B CPU | 0.74 / 1.31 s | 1.5 GB RAM | Keeps up on 8-core CPUs (~3.5 cores busy) |
| Manual | 1.7B CPU | 2.60 / 3.92 s | 3.0 GB RAM | Slower than real time (1.24x), test with `voxmasq demo` |

0.6B is fast and lightweight but occasionally drifts English clips by non-native
speakers into German, which accounts for most of its higher WER.

## voxtral-api

Mistral's hosted Voxtral realtime endpoint over WebSocket.

- **Model and audio:** `voxtral-mini-transcribe-realtime-3` (public preview,
  480 ms requested streaming delay), 16 kHz mono PCM16, 160 ms chunks,
  append-only deltas ([docs](https://docs.mistral.ai/studio/audio/speech-to-text/transcribe-in-realtime)).
- **Pricing:** **$0.48/hour** ($0.008/min) global, 1.1x (**$0.53/hour**) on EU
  and US endpoints ([pricing](https://mistral.ai/pricing/api/),
  [model card](https://docs.mistral.ai/models/voxtral-mini-transcribe-realtime-3-0)).
- **Vocabulary hints:** Sent as `context_bias` (35/37 terms in benchmark). No
  hard count limit, though entries share the context window so keep lists
  focused. See [recognition hints](vocabulary.md#recognition-hints).
- **Languages:** 35+ with auto-detection ([announcement](https://mistral.ai/news/voxtral-3/)).
- **Setup:** Create a key in the [Mistral console](https://console.mistral.ai/),
  then run `voxmasq backend configure voxtral-api` (env: `MISTRAL_API_KEY`).
- **Key notes:** `region` selects `"global"` (`api.mistral.ai`, default), `"eu"`
  (`api.eu.mistral.ai`, EU/EFTA inference, 1.75 s median), or `"us"`
  (`api.us.mistral.ai`) with the same key ([regional inference](https://docs.mistral.ai/inference/regional-inference)).
  Append-only deltas make it well suited to live typing with correction off.

## muse-api

Meta's Muse Voice Transcribe realtime endpoint over
`wss://api.meta.ai/v1/asr/realtime`.

- **Model and audio:** `muse-voice-transcribe-1.0` in push-to-talk mode, 24 kHz
  / 80 ms chunks default (16 kHz and 160 ms supported), revisable snapshots
  ([guide](https://dev.meta.ai/docs/speech-to-text)).
- **Pricing:** **$0.18/hour**, billed per minute rounded down to whole seconds,
  with free starter credit for new accounts ([pricing](https://dev.meta.ai/docs/pricing-rate-limits)).
- **Vocabulary hints:** None.
- **Languages:** 25 languages with code-switching and auto-detection.
- **Setup:** Get a key at [dev.meta.ai](https://dev.meta.ai/), then run
  `voxmasq backend configure muse-api` (env: `META_API_KEY`).
- **Key notes:** Fastest hosted finalization (0.19 s median). With correction
  off, revisable snapshots type partials immediately and apply revisions via
  ordered Backspace macros, so keep focus and cursor at the end until playback
  finishes. Stdout prints only the final transcript.

## inworld-api

Inworld STT-1 bidirectional streaming over
`wss://api.inworld.ai/stt/v1/transcribe:streamBidirectional`.

- **Model and audio:** `inworld/inworld-stt-1`, 16 kHz mono, 80 ms chunks
  default (160 ms supported), revisable snapshots. Stop sends `closeStream` to
  finalize pending audio ([endpoint docs](https://docs.inworld.ai/api-reference/sttAPI/speechtotext/transcribe-stream-websocket)).
- **Pricing:** **$0.15/hour** On-Demand, **$0.10/hour** on Creator, Builder,
  Developer, and Growth plans ([pricing](https://inworld.ai/pricing)).
- **Vocabulary hints:** Sent as key terms (`prompts`, 27/37 terms in benchmark),
  up to 100 hints with a restricted character set. See
  [recognition hints](vocabulary.md#recognition-hints).
- **Languages:** 30 languages with auto-detection ([languages](https://docs.inworld.ai/stt/languages)).
- **Setup:** Create Basic / Base64 credentials with STT access in the
  [Inworld portal](https://docs.inworld.ai/administration/api-keys), then run
  `voxmasq backend configure inworld-api` (env: `INWORLD_API_KEY`).
- **Key notes:** Achieved the highest corrected accuracy in the benchmark
  (1.5% WER / 93% right with Terra, 1.3% / 96% with GPT-6.2 Sol), at the cost
  of a ~2.3 s wait after stop. Follows the same live-typing focus rule as
  `muse-api`.

## vercel-api

Streaming transcription through [Vercel AI Gateway](https://vercel.com/docs/ai-gateway)
over `wss://ai-gateway.vercel.sh/v4/ai/transcription-model` (beta AI SDK
envelope, may change without notice).

- **Model and audio:** Defaults to `microsoft/mai-transcribe-2-streaming`, 16 kHz
  / 80 ms chunks default (`chunk_ms` 80 or 160), revisable snapshots.
- **Pricing:** Varies by model in the [catalog](https://vercel.com/ai-gateway/models)
  (Vercel passes provider rates through without markup):
  `microsoft/mai-transcribe-2-streaming` **$0.54/h** ($0.009/min, introductory
  rate through December 2026), `spacexai/grok-stt` $0.10/h,
  `google/gemini-transcribe-live-1` $0.38/h, `google/gemini-3.5-transcribe-live`
  $0.54/h, `openai/gpt-realtime-whisper` $1.02/h.
- **Vocabulary hints:** Google's models (`google/…`) take up to 1,000 terms as
  custom vocabulary, the same as [`gemini-api`](#gemini-api). Beyond that, the
  first 1,000 are used and the rest are skipped with a one-time warning, because
  Google refuses the whole session for more. Other models take no hints:
  MAI's streaming session refuses phrase lists through the gateway.
- **Google's models:** Voxmasq sends them the recording as one turn, so pauses
  do not end it early, and `mode = "smart"` opts into Smart transcription as for
  [`gemini-api`](#gemini-api), with the same caveat about spoken instructions.
  `mode` has no effect on other models. Both take 16 kHz only.
- **Languages:** Automatic detection per chosen model.
- **Setup:** Create an AI Gateway key in the Vercel dashboard, then run
  `voxmasq backend configure vercel-api` (env: `AI_GATEWAY_API_KEY`). List
  available streaming models with `voxmasq backend models vercel-api`.
- **Key notes:** Only models tagged `websocket-transcription` in the
  [model catalog](https://ai-gateway.vercel.sh/v1/models) work (`configure` and
  `setup` reject batch models, `doctor` checks `model`). Set `sample_rate` to a
  rate the model accepts: `microsoft/mai-transcribe-2-streaming` (16 or 24 kHz),
  `openai/gpt-realtime-whisper` (24 kHz), `spacexai/grok-stt` (16 kHz), and
  Google's models (16 kHz). Picking a model in the settings app sets the rate.
  Gateway warnings appear in result metrics as `provider_warnings`.
  MAI is marked zero data retention and no training in the catalog, though audio
  transits both Vercel and the model provider.

## openai-codex

Select **OpenAI via Codex** in Transcription or run `voxmasq backend set openai-codex`.
This uses your ChatGPT plan through an installed Codex CLI with audio input.
Run `codex login` with ChatGPT first. The login
must be in Codex's file store so Voxmasq can start an isolated app server.
For a CLI outside the service's PATH, use
`voxmasq backend configure openai-codex --set command /absolute/path/to/codex`.

Voxmasq opens a fresh ephemeral thread at key-down, checks the ChatGPT login
again before sending audio and uses one turn at stop. It never switches
to the API backend. Plan limits apply. The model receives spelling hints and,
with correction enabled, your instruction phrases and prompts. The same
delivery checks and correction switch as [openai-responses](#openai-responses) apply.

Expand **Transcription → OpenAI via Codex → Model** to choose a model that
Codex lists with audio input for your login. The default is GPT-6.3 Astra.
**Speed** shows the choices for the selected model. Reopen the provider row
to refresh the list. The CLI uses the same configured Codex executable and
can list models and speeds without starting an inference turn.

```sh
voxmasq backend models openai-codex --json
voxmasq backend configure openai-codex --set model gpt-6.3-astra
```

Standard is the default. Choose a speed under **Speed** or run
`voxmasq backend configure openai-codex --set speed fast`. Fast and Ultrafast
can use more of your ChatGPT allowance. When Codex offers Ultrafast for this
model, you can select it or use `--set speed ultrafast`. If a saved tier is
unavailable, Voxmasq falls back from Ultrafast to Fast to Standard without
changing the preference. The API backend and text correction engine have
separate speed settings.

Voxmasq encodes speech in memory while you speak when the host has
`ffmpeg` with libopus. Otherwise it sends an uncompressed WAV. There is no
live draft. Upload time after stop depends on recording length and bandwidth.

## openai-responses

Choose **OpenAI Responses** in Transcription or run
`voxmasq backend configure openai-responses` with an [OpenAI API key](https://platform.openai.com/api-keys)
that has access to your model. The default is
[GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra).
Use **Model → Other model ID** or `voxmasq backend configure openai-responses --set model ID`
for a compatible Responses model that accepts audio and returns text.
The picker lists the default and your configured ID. Codex access is separate.
After configuring it in the CLI, run `voxmasq backend set openai-responses` to select it.
The key file is separate from GPT Live Transcribe's. Both accept `OPENAI_API_KEY`.

Voxmasq opens a [Responses WebSocket](https://developers.openai.com/api/docs/guides/websocket-mode)
when recording starts and uploads 16 kHz mono PCM16 audio
into a temporary buffer. The overlay shows the waveform while you speak.
After stop, one request produces the text and identifies spoken instructions.
Voxmasq checks their configured phrases against the text before applying
delivery controls. A failed request delivers nothing. There is no live draft
to fall back to.

With correction on, the model applies prompts, including `--with` and always-on
modifiers. No separate correction engine runs for dictation. With correction
off, the transcript arrives at stop and spoken instructions remain text.
Text-only correction checks and vocabulary suggestions still use your configured
engine. Audio and spelling hints go to OpenAI in both modes. Requests use
`store=false`. See [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data).

The default is Standard with low reasoning effort. Select Fast under
**Transcription → OpenAI Responses → Speed** or run
`voxmasq backend configure openai-responses --set speed fast` for priority processing.
[API pricing](https://developers.openai.com/api/docs/pricing) is token-based.
For GPT-6.3 Astra, Standard short-context input costs $8 per million tokens, including audio at
20 billed tokens per second. Output costs $40 per million tokens. Fast costs
twice as much. The prompt, including hints and instructions, is sent once at stop.
See the [speech backend comparison](benchmarks.md#speech-backends) for measured
latency and estimated per-dictation costs.
Eligible subscribers can [claim API credits](https://help.openai.com/en/articles/20001626-api-credits-benefit-for-eligible-chatgpt-subscriptions)
for a linked API organization.

## openai-api

OpenAI's GPT Live Transcribe in a Realtime transcription session over
`wss://api.openai.com/v1/realtime?intent=transcription`.

- **Model and audio:** `gpt-live-transcribe`, 24 kHz mono PCM16 only, 80 ms
  chunks default (160 ms supported), revisable snapshots with turn detection off
  and a single commit at stop ([realtime guide](https://developers.openai.com/api/docs/guides/realtime-transcription)).
- **Pricing:** **$1.02/hour** ($0.017/min, [pricing](https://developers.openai.com/api/docs/pricing)).
  Monthly API credits from ChatGPT Pro and eligible Business plans cover
  Realtime usage (claim under ChatGPT Settings -> Billing,
  [details](https://help.openai.com/en/articles/20001626-api-credits-benefit-for-eligible-chatgpt-subscriptions)).
- **Vocabulary hints:** Sent as keywords (36/37 terms in benchmark, highest of
  all backends). Hints containing `<` or `>` are skipped because OpenAI rejects
  the whole session for them. See [recognition hints](vocabulary.md#recognition-hints).
- **Languages:** Automatic detection.
- **Setup:** Create a key on the [API keys page](https://platform.openai.com/api-keys),
  then run `voxmasq backend configure openai-api` (env: `OPENAI_API_KEY`).
- **Key notes:** Recordings under 100 ms end empty (OpenAI rejects shorter
  commits). Rejected keys, exhausted quota/spend limits, and rate limits are
  reported by error code. OpenAI does not train on API data by default and keeps
  abuse logs up to 30 days (ZDR requires approval, see
  [your data](https://developers.openai.com/api/docs/guides/your-data)).

## gemini-api

Google's Gemini Transcribe Live 1 over the Gemini Live API
(`wss://generativelanguage.googleapis.com/ws/…BidiGenerateContent`,
[live transcription guide](https://aistudio.google.com/docs/live-api/live-transcribe)).

- **Model and audio:** `gemini-transcribe-live-1`, 16 kHz mono PCM16, 100 ms
  chunks default (`chunk_ms` 80, 100, or 160). Google's speech detection is off.
  Voxmasq marks the whole recording as one turn, so pauses do not split the
  single revisable draft, and the final transcript arrives when the turn ends
  at stop.
- **Pricing:** About **$0.38/hour** ($0.0038/min of audio plus $0.0026/min of
  text, [model page](https://aistudio.google.com/docs/models/gemini-transcribe-live-1)).
  Google AI subscriptions include a monthly credit of $10 to $100 that pays
  for it, see [Gemini with a Google AI subscription](google-setup.md).
- **Vocabulary hints:** Sent as custom vocabulary, up to 1,000 terms. Beyond
  that, the first 1,000 are used and the rest are skipped with a one-time
  warning, because Google refuses the whole session for more. See [recognition hints](vocabulary.md#recognition-hints).
- **Languages:** 88 languages with automatic detection, including language
  switching within a recording.
- **Smart mode:** `mode = "smart"`, or the **Smart Transcription** switch
  under **Transcription → Google**, has Google
  clean up the final transcript for live typing with correction off. It
  removes fillers and false starts, applies spoken self-corrections such as
  "no wait, Friday", and formats numbers and lists. The draft typed while you
  speak stays literal, and at stop Voxmasq backspaces to the first change and
  types the cleaned text. Caveat: Google treats spoken instructions such as
  "send" or "type out" as edits and removes them, so leave the default
  `"verbatim"` with correction on. On the benchmark, smart drafts corrected by
  Sonnet 5.5 were fully right in 80% of dictations against 89% for verbatim.
- **Setup:** Create a key in [Google AI Studio](https://aistudio.google.com/api-keys),
  then run `voxmasq backend configure gemini-api` (env: `GEMINI_API_KEY`).
  [Gemini with a Google AI subscription](google-setup.md) walks through
  using the subscription's monthly credit, with a spend cap.
- **Key notes:** The key is sent in a request header, never in the URL. Google
  closes the socket when it rejects a key or vocabulary list, or when a quota
  or spend cap is reached. Voxmasq identifies the cause from the close reason
  without showing the raw text. The final transcript ends the turn whenever it arrives, and a silent recording ends empty after a one-second wait for it. When the
  final transcript is much shorter than the draft (which Gemini can produce if
  a recording repeats itself), Voxmasq keeps the draft and logs that it did so.
  On the free tier, Google may use what you send to improve its products. On
  the paid tier, it does not.
