# Changelog

## 0.1.0 - 2026-09-18

First public release.

- Streaming dictation daemon and CLI over a private Unix socket, with
  `start`, `stop`, `toggle`, `cancel`, `status`, and `shutdown` controls.
- Four selectable backends: local Voxtral Mini Realtime 4B (Q4_K, Vulkan),
  Mistral Voxtral realtime, Meta Muse Voice Transcribe, and Inworld STT-1.
- Hosted backends capture during connection setup; Muse and Inworld emit
  revisable transcripts played back through ordered Backspace corrections.
- Text output through an existing Keymasq session (0.20.0 or newer) with
  tracked, ordered playback, or stdout; automatic spacing between recordings.
- Interactive setup that installs a Keymasq push-to-talk superkey, per-backend
  configuration, and microphone selection validated against PipeWire sources.
- `doctor` checks tools, credentials, a Vulkan device for local inference, and
  Keymasq connectivity. It always prints its JSON report, even on failure,
  with an `error` field naming the problem.
- Vocabulary corrections with a guided trainer that reserves the daemon.
- Desktop notifications for listening, finishing, completion, cancellation,
  and errors with bounded expiry; disabled through
  `[notifications] enabled = false`.
- systemd user service, linked from the Nix profile, and Nix packages in full
  and API-only variants; the local model loads lazily and supports idle
  eviction.
- Prebuilt Vulkan runtime from the `nyrda.cachix.org` binary cache; the model
  still comes from Hugging Face with a pinned checksum.
- NixOS and Home Manager modules (`services.voxmasq.enable`) that install the
  package and user service declaratively.
- Guides for the CLI and service, Keymasq bindings, hosted backends (access,
  pricing, languages, privacy), vocabulary, troubleshooting, architecture,
  and validation, plus a security policy and bug report template.
