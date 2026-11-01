# Voxmasq agent guide

## Project

Voxmasq is a Linux streaming dictation app packaged with Nix. It has a `voxmasq`
CLI and a `voxmasq.service` systemd user service running `voxmasq daemon`.
The daemon captures audio through PipeWire and shows the backend's draft in a
layer-shell overlay. With correction on (default), nothing is typed while
recording: pi, Claude Code, or Codex patches the draft, finished sentences while you
speak and the rest after stop, then the final text is delivered once, copied to
the clipboard and pasted or typed through an existing Keymasq session, or
printed to stdout. Spoken instructions at the start
or end, such as "send", add Keymasq controls or choose paste, typing, or
clipboard only. Modifiers at the start, such as "translate to English", have
the correction model change the text itself. `voxmasq start --with NAME`
applies either without saying it, and `--correction` or `--no-correction`
overrides the correction pass, for one recording. With correction off, text is typed live through Keymasq or
printed to stdout as it is recognized. CLI recording
controls use a private Unix socket. The terminal demo shares the daemon's
recording pipeline.

## Backends

- `qwen-local`: Qwen3-ASR through Voxmasq's own llama.cpp worker on Vulkan,
  the default package's backend and the only local one. Its `model` setting
  picks 1.7B or 0.6B and `device` the GPU or the CPU, and `auto` takes 1.7B on
  a GPU and 0.6B on the CPU. The default package installs 1.7B, `#qwen-small`
  0.6B. The experimental `#qwen-cuda` package builds the same worker on
  llama.cpp's CUDA backend. ggml loads the GPU backend and the best CPU
  variant as shared libraries at runtime. Vocabulary terms are spelling hints.
  Nix supplies the worker, Mesa's Vulkan drivers, and the GGUF models.
- `voxtral-api`: hosted Voxtral Mini Transcribe Realtime 3 through Mistral,
  using an API key, on its global, EU, or US endpoint. Vocabulary terms are
  context-bias hints. The API-only
  Nix package has no local inference dependencies.
- `muse-api`: Meta Muse Voice Transcribe realtime, using a separate API key.
- `inworld-api`: Inworld STT-1 realtime with separate Basic credentials.
  Vocabulary terms are key-term hints.
- `vercel-api`: a streaming model through Vercel AI Gateway's beta WebSocket
  envelope, `microsoft/mai-transcribe-2-streaming` by default, using an AI
  Gateway key. Configuration checks the model in the public catalog.
- `openai-api`: OpenAI's GPT Live Transcribe in a Realtime transcription
  session, using an OpenAI API key. Vocabulary terms are keywords.
  Hosted backends capture audio while opening their per-recording session.
  Qwen, Muse, Inworld, Vercel, and OpenAI emit revisable transcript snapshots that
  replace the draft, or, when typing live, become ordered Backspace patches.

Backend descriptors and adapters provide a shared interface. Configuration uses
TOML with backend settings under `[backends.NAME]`, one
`instructions/NAME.toml` file per spoken instruction, and one
`modifiers/NAME.toml` file per modifier, a folder Voxmasq seeds with defaults
when missing. See `docs/architecture.md`
for lifecycle and protocol details.

## Code structure

- `voxmasq/cli.py`, `voxmasq/config.py`: CLI, setup, settings, and credentials.
- `voxmasq/daemon.py`, `voxmasq/watch.py`: control socket, recording lifecycle,
  and inotify reloading of spoken instruction files.
- `voxmasq/recording.py`, `voxmasq/audio.py`: recording pipeline and audio capture.
- `voxmasq/backends/`: backend registry and inference adapters; `qwen.py`
  drives the local worker over its private pipe protocol.
- `voxmasq/correction.py`, `voxmasq/pi_fast.ts`: correction sessions, patches,
  the shared Codex app server, and the pi priority-tier extension.
- `voxmasq/instructions.py`, `voxmasq/modifiers/`: built-in spoken
  instructions, modifier prompts, and edge matching; the default modifier
  files copied into a missing `modifiers` folder.
- `voxmasq/indicator.py`, `voxmasq/overlay.py`: overlay process control and the
  GTK 4 overlay.
- `voxmasq/output.py`: final delivery (stdout, clipboard, Keymasq paste or typing)
  and live typing with Backspace patches.
- `native/qwen/`: the Qwen streaming worker, built against pinned llama.cpp.
- `nix/`, `flake.nix`: runtime, model, packages, NixOS and Home Manager modules,
  development shell, and checks. `pyproject.toml` holds the version; the flake reads it
  and a test keeps `voxmasq/__init__.py` and `CHANGELOG.md` in step.
- `packaging/`: systemd user unit.
- `tests/`: pytest suite.
- `docs/`, `examples/`: architecture, usage, the correction pass, benchmarks,
  validation, and sample configuration. `docs/benchmarks/charts.py` redraws the
  benchmark charts in `docs/images` from the JSON beside it.

## Work rules

- Work in the current checkout and preserve unrelated local changes.
- Match surrounding code patterns and keep daemon operations async-friendly.
- Update behavior docs and examples when user-visible behavior changes.
- Run Python tools through `nix develop -c`.
- For code changes, run `nix flake check`, which runs Ruff and pytest.
  For packaging or native changes, also run `nix build . .#api .#qwen-cuda`.
- Keep verification proportional. Documentation-only edits need a diff review.
  Live inference and desktop checks are described in `docs/validation.md`.
- For speech samples, use `nix run .#tts -- "TEXT" -o FILE.wav` rather than
  another synthesizer. It speaks the text with local Qwen3-TTS in the user's
  cloned voice from `~/.local/share/voxmasq/tts-speaker[-LANG].wav` when
  present, and `--lang de` switches language. See "Generated speech" in
  `docs/validation.md`.
