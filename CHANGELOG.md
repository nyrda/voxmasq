# Changelog

## Unreleased

- The correction prompt is now cacheable. Its fixed part, with common
  developer terms and example patches, comes first and is over the providers'
  1024-token caching minimum; the user's terms and spoken instructions follow.
  pi uses a fixed session ID, so recordings share the provider's prompt cache.
  With GPT-6.1 Sol, a recording that hits the cache costs about 60% less; one
  after the cache expires costs about 15% more. Latency is unchanged.
- `fast = true` now adds the priority service tier only for pi's OpenAI
  providers. Anthropic models through pi rejected every correction with it.
- `inworld-api` sends vocabulary terms and replacement targets as key-term
  hints, skipping terms with characters Inworld rejects and capping the list
  at 100.
- `inworld-api` stops with `closeStream` alone. The extra `endTurn` before it
  could finalize an empty turn that Inworld filled with invented text, or with
  the hints.
- Correction runs while you speak, with every backend, so long dictations
  wait at stop about as long as short ones. A finished sentence is sent once
  the draft up to it has stood unchanged for 2.5 seconds of audio, whenever the
  session has no turn running; a revision that changes sent text drops that
  chunk and corrects it again. `correction.batch_seconds` no longer has an
  effect and can be removed. A rejected reply now keeps only its own chunk as
  drafted. Result metrics add `correction_early_chunks` and
  `correction_discarded_chunks`.

## 0.1.0 - 2026-10-06

First public release.

- Streaming dictation daemon and CLI over a private Unix socket, with
  `start`, `stop`, `toggle`, `cancel`, `status`, and `shutdown` controls, and
  a terminal demo that runs the same pipeline.
- Local backends: `qwen-local`, Qwen3-ASR 1.7B through a pinned, patched
  qwen-asr runtime on ROCm for AMD RDNA 3 or newer GPUs, in the default
  package; and `voxtral-local`, Voxtral Mini Realtime 4B Q4_K through a pinned,
  patched voxtral.cpp on Vulkan, in the `#voxtral` package. An experimental
  `#qwen-cuda` package builds `qwen-local` for NVIDIA GPUs. Local models load
  lazily, buffer speech while loading, and support idle unloading.
- Hosted backends: Mistral Voxtral realtime, Meta Muse Voice Transcribe,
  Inworld STT-1, and streaming models through Vercel AI Gateway,
  MAI-Transcribe-2 by default. Hosted backends capture during connection
  setup; Muse, Inworld, Vercel, and Qwen produce revisable drafts.
- Correction pass after stop through a warm pi session, GPT-6.1 Sol with low
  reasoning and the priority tier by default, or Claude Code, started with the
  recording. It sends draft text, not audio, applies exact-match
  patch edits, corrects Voxtral drafts in sentence batches while you speak,
  and falls back to the draft on failure or timeout.
- With correction on, the final text is delivered once: copied to the
  clipboard and primary selection, then pasted through Keymasq 0.20.0 or
  newer, typed (`insert = "type"`), or only copied (`insert = "clipboard"`).
  With correction off, text is typed live, with ordered Backspace revisions
  for revisable backends.
- Spoken instructions at the start or end of a dictation: "send" presses
  Enter, "type" types, and "copy" only copies. Define more as
  `instructions/NAME.toml` files, for example to run a saved Keymasq macro
  (Keymasq after 0.20.0). Saved files apply without a restart.
- Click-through layer-shell overlay with a waveform, live draft words, and the
  result, in `pill`, `wave`, `orb`, or `caption` styles. Desktop notifications
  cover the rest.
- Vocabulary terms and replacements, with a guided trainer. Terms guide the
  correction pass and are spelling hints for `qwen-local`.
- Interactive setup that installs a Keymasq push-to-talk superkey, and
  `doctor` checks for tools, credentials, the GPU, the correction engine, the
  overlay, and Keymasq.
- Nix packages for Qwen (default), Voxtral, and hosted backends only, a
  systemd user service, NixOS and Home Manager modules, and prebuilt inference
  runtimes from the `nyrda.cachix.org` binary cache. Models come from Hugging
  Face with pinned checksums.
