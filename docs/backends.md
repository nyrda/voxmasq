# Backends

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

## Overview

| Backend | Runs on | Audio | Credentials |
| --- | --- | --- | --- |
| `voxtral-local` | Your machine (full package only) | 16 kHz, 160 ms chunks by default | None |
| `voxtral-api` | Mistral's hosted Voxtral endpoint | 16 kHz, 160 ms chunks | Mistral API key |
| `muse-api` | Meta's Muse Voice Transcribe endpoint | 24 kHz, 80 ms chunks by default | Meta API key |
| `inworld-api` | Inworld's STT endpoint | 16 kHz, 80 ms chunks | Inworld Basic credentials |

The API-only (`#api`) package has no local model or inference runtime.
Switching from local to a hosted backend releases the local worker and its
GPU memory.

API keys are entered with a hidden prompt and stored in a private credential
file (`~/.config/voxmasq/credentials/BACKEND`, mode 600). `MISTRAL_API_KEY`,
`META_API_KEY`, and `INWORLD_API_KEY` override their backend's file when set
in the daemon's environment. Keep keys out of CLI arguments, TOML values, and
the repository.

Voxmasq sends no language or vocabulary hint to any hosted backend; language
handling is up to the provider. The only language list Voxmasq itself states
is the local model's below.

## voxtral-local

Voxtral Mini Realtime 4B (Q4_K) through the Nix-built voxtral.cpp worker on
Vulkan. Needs a working Vulkan GPU driver and about 2.8 GiB VRAM. Tested on
NixOS with AMD RADV; NVIDIA is untested and there is no CPU fallback.

The model loads on first dictation and stays loaded by default; set
`idle_timeout_seconds` to unload it after an idle interval. The next
recording buffers speech in RAM while the model reloads. `doctor` checks for
a Vulkan device without loading the model.

The local model is natively multilingual: English, Chinese, Hindi, Spanish,
Arabic, French, Portuguese, Russian, German, Japanese, Korean, Italian, and
Dutch.

## voxtral-api

Mistral's hosted Voxtral realtime endpoint using model
`voxtral-mini-transcribe-realtime-2602` with a requested 480 ms streaming
delay. Audio is 16 kHz mono; chunks default to 160 ms. Text arrives as
append-only deltas, like local inference.

- Access and keys: [Mistral console](https://console.mistral.ai/)
- Documentation: [Mistral docs](https://docs.mistral.ai/)
- Pricing and data terms change; check [Mistral pricing](https://mistral.ai/pricing)
  before use.
- Language coverage is defined by Mistral; Voxmasq sends no language hint.

## muse-api

Meta's Muse Voice Transcribe endpoint at `wss://api.meta.ai/v1/asr/realtime`
using model `muse-voice-transcribe-1.0` in push-to-talk mode with cumulative
partial transcripts. Capture defaults to 24 kHz in 80 ms chunks; 16 kHz and
160 ms chunks are also supported.

Muse emits revisable transcript snapshots. Voxmasq types partials immediately
and corrects them through ordered Backspace macros, so keep focus and the
cursor at the dictation's end until playback finishes. Stdout prints only the
final transcript.

- Access, pricing, language support, and data handling: see Meta's developer
  documentation for Muse Voice Transcribe. Terms change; confirm before use.
- Language coverage is defined by Meta; Voxmasq sends no language hint.

## inworld-api

Inworld STT-1 realtime at
`wss://api.inworld.ai/stt/v1/transcribe:streamBidirectional` using model
`inworld/inworld-stt-1`. Audio is 16 kHz mono with 80 ms chunks by default
(160 ms also supported). The client uses automatic turn detection within the
60-second recording limit; Stop sends `endTurn` and `closeStream`.

Inworld emits revisable snapshots with punctuation and segment revisions.
The same focus/cursor rule as Muse applies. Stdout prints only the final
transcript.

- Documentation:
  [Inworld streaming endpoint](https://docs.inworld.ai/api-reference/sttAPI/speechtotext/transcribe-stream-websocket)
  and [Inworld docs](https://docs.inworld.ai/).
- Access, pricing, language support, and data handling: see Inworld's
  documentation. Terms change; confirm before use.
- Language coverage is defined by Inworld; Voxmasq sends no language hint.
