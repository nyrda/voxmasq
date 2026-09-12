# Changelog

## Unreleased

- `doctor` always prints its JSON report, even on failure, with a
  `configuration` check and an `error` field naming the problem.
- Service setup links the unit from the Nix profile by default.
- New troubleshooting and hosted-backend guides (access, per-hour pricing,
  supported languages, privacy); `nix run` trial documented; README limits
  section; Nix-is-the-installer stance.
- Security policy, bug report template, voxtral.cpp fork note, and a
  validation summary framing recorded results as historical measurements.
- Looping demo video (`assets/demo.webm`): real Neovim dictation across all
  three recorded backends, cropped to the text area with title cards.

## 0.1.0

First public release.

- Streaming dictation daemon and CLI over a private Unix socket, with
  `start`, `stop`, `toggle`, `cancel`, `status`, and `shutdown` controls.
- Four selectable backends: local Voxtral Mini Realtime 4B (Q4_K, Vulkan),
  Mistral Voxtral realtime, Meta Muse Voice Transcribe, and Inworld STT-1.
- Hosted backends capture during connection setup; Muse and Inworld emit
  revisable transcripts played back through ordered Backspace corrections.
- Text output through an existing Keymasq session with tracked, ordered
  playback, or stdout; automatic spacing between recordings.
- Interactive setup, per-backend configuration, microphone selection validated
  against PipeWire sources, and a `doctor` check covering tools, credentials,
  a Vulkan device for local inference, and Keymasq connectivity.
- Vocabulary corrections with a guided trainer that reserves the daemon.
- Desktop notifications for listening, finishing, completion, cancellation,
  and errors with bounded expiry; disabled through
  `[notifications] enabled = false`.
- systemd user service and Nix packages in full and API-only variants; the
  local model loads lazily and supports idle eviction.
