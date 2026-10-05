# Changelog

## Unreleased

- `vercel-api` backend: streaming transcription through Vercel AI Gateway's
  beta WebSocket protocol with an AI Gateway key (`AI_GATEWAY_API_KEY` or a
  credential file). `model` defaults to `microsoft/mai-transcribe-2-streaming`;
  other models tagged for streaming in the gateway catalog also work, at 16 or
  24 kHz. Configuration and `doctor` look the model up in the catalog and
  reject batch-only models. Deltas, partial, and final parts build a revisable
  draft, like Muse and Inworld. Gateway warnings appear in the result metrics
  as `provider_warnings`.
- Spoken instructions at the start or end of a dictation, with correction on.
  The correction model reports which configured phrases were addressed to
  Voxmasq; they are removed from the text and add Keymasq controls before or
  after it, or choose the insert mode. Built in: "send" presses Enter, "type"
  or "type out" types, and "copy" or "to clipboard" only copies; a `paste`
  instruction is off by default. Define more as `instructions/NAME.toml` files
  next to `config.toml`, with `say`, `at`, `before`, `after`, and `insert`,
  for example `<macro:NAME>` to run a saved Keymasq macro (Keymasq after
  0.20.0). The daemon watches the folder and applies saved changes without a
  restart; an invalid file keeps the previous instructions. Without a usable
  model answer, phrases are matched exactly. After a paste, Voxmasq waits
  `paste_settle_ms` (150) before the controls that follow, so "send" does not
  beat the pasted text. The overlay result and metrics list applied
  instructions. See `docs/instructions.md`.
- `terms` in `vocabulary.toml`: names you often say, passed as spelling hints
  to the correction pass and `qwen-local`, while replacements still always
  apply. `vocabulary list` shows them, and CLI edits keep them.
- While a local model loads for the first dictation, the overlay shows
  Loading model instead of Listening or Finishing.
- `insert = "clipboard"` under `[keymasq]` only copies the final text and sends
  nothing to Keymasq; the overlay shows Copied.
- Optional `qwen-local` backend in the new `#qwen` package: Qwen3-ASR 1.7B
  through a pinned, patched qwen-asr runtime on ROCm for wave32 AMD GPUs,
  using about 2.8 GiB VRAM and, once loaded, about 0.3 GiB of RAM. Vocabulary
  terms and replacement targets are passed as spelling hints, the draft shows
  the revisable hypothesis about once a second, and `doctor` checks for a ROCm
  GPU. When the model recites the hint list after short speech, the recitation
  is removed. The default package is unchanged.
- With correction on, the new default, dictation is no longer typed while you
  speak. The backend's text is a draft shown in an overlay; after stop, the
  final text is delivered once, and Muse and Inworld revisions update only the
  draft. With `[correction] enabled = false` or `demo --no-correction`, text is
  typed or printed live as before, including Backspace revisions. The
  vocabulary trainer never runs correction.
- Correction pass after stop through a warm pi (default, GPT-6 Sol with the
  priority tier) or Claude Code session started with the recording. It sends
  the draft text, not audio, applies exact-match patch edits, corrects Voxtral
  drafts in sentence batches while you speak, and falls back to the draft on
  failure or timeout. Configured under `[correction]`; new `correcting` state
  and correction metrics.
- With correction on, Keymasq output copies the final text to the clipboard
  and primary selection with the bundled `wl-clipboard`, then pastes with
  Shift+Insert by default. New `[keymasq]` settings `insert` (`paste` or
  `type`) and `paste_shortcut`. If Keymasq is unavailable, the error says the
  text is on the clipboard. Stdout prints the final text once.
- Click-through layer-shell overlay, `voxmasq-overlay`, with a waveform, live
  draft words, and the result, in `pill`, `wave`, `orb`, or `caption` styles.
  Configured under `[overlay]`. While it runs, it replaces all but error
  notifications.
- `voxmasq correct TEXT` and `voxmasq overlay` commands, `demo --no-correction`,
  a `Draft:` line in the demo, and `doctor` checks for the correction engine,
  `wl-copy`, and the overlay.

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
