# Changelog

## 0.2.1 - 2026-12-17

- `qwen-local` finishes dictations faster and uses less GPU compute without
  changing model files or VRAM usage. The worker now combines audio and text
  into one prefill batch, reuses its decoder batch, and skips redundant
  finalization passes when the last step already finished and no audio arrived
  after it. On AMD Vulkan GPUs that support FP16 without native BF16 (such as
  Vega, RDNA 1, RDNA 2, and RDNA 3), encoder weights convert to FP16 in memory
  at load, and AMD RDNA 3 GPUs with at least 32 compute units pick smaller
  Vulkan matmul tiles when default tiles would underfill the GPU.
- Home now guides setup and troubleshooting in one place. Try speech
  recognition before setting up a shortcut, see when Keymasq needs a device,
  and choose live typing or a correction model from your installed engines.

## 0.2.0 - 2026-12-12

- Native x86_64 DEB and RPM packages include the local worker and overlay
  and depend on Keymasq. See [installation instructions](docs/packages.md).
- `gemini-api` backend: Google's Gemini Transcribe Live 1 through the Gemini
  Live API, using a Gemini API key from Google AI Studio (about $0.38/hour).
  Voxmasq marks the whole recording as one turn, so the draft is a single
  revisable snapshot and the final transcript arrives about 0.1 to 0.7 seconds
  after stop. Up to 1,000 vocabulary terms are sent as custom vocabulary. On
  the 91-recording benchmark its drafts are the most accurate of any backend,
  3.5% WER and 81% fully right before correction, final 0.14 s after stop. The
  settings app lists Google alongside the other providers, and
  [Gemini with a Google AI subscription](docs/google-setup.md) walks through
  paying for it with a Google AI subscription's monthly credit.
  `mode = "smart"`, or the switch under **Transcription → Google**, opts into Google's
  Smart transcription, which cleans up the final transcript for live typing
  with correction off.
- `vercel-api` with Google's models (`google/gemini-transcribe-live-1` and
  `google/gemini-3.5-transcribe-live`) sends up to 1,000
  vocabulary terms as custom vocabulary and the whole recording as one turn,
  and `mode = "smart"` opts into Smart transcription, as for `gemini-api`. The
  settings app shows the Smart Transcription switch for Vercel while a Google
  model is chosen, and picking either sets 16 kHz.
- `vercel-api` delivers the final transcript about 0.2 seconds sooner. The
  gateway keeps the connection open after closing a session, and Voxmasq
  waited for it before taking the final transcript. The socket now closes in
  the background. On the benchmark, MAI-Transcribe-2's final draft arrives a
  median 0.26 s after stop instead of 0.42 s.
- The speech backend chart compares seven live drafts corrected with Sonnet
  5.5 and both one-pass backends, including time to finished text.

- On the Transcription page, click a provider’s name to expand its settings.
  Use the circle to select it. Both one-pass providers have their own model
  and speed settings. You can change Mistral’s region without re-entering a key.

- `openai-codex` uses the Codex CLI's ChatGPT login for one-pass dictation.
  It opens a thread while recording and sends one audio turn at stop.
  Transcription lists audio models and their speeds, including Ultrafast
  when available. Check with `voxmasq backend models openai-codex --json`.
  Standard is the default. Select Fast with
  `voxmasq backend configure openai-codex --set speed fast`.
  FFmpeg with libopus reduces the upload when available.

- The optional `openai-responses` backend streams audio to OpenAI’s Responses API
  and returns the finished text at stop. With correction enabled, the same
  request handles vocabulary and instructions. Choose Standard or Fast in
  Transcription or with `voxmasq backend configure openai-responses --set speed fast`.

- A service that systemd started before the compositor exported
  `WAYLAND_DISPLAY`, as at login, takes the user manager's display at its next
  recording, so the clipboard and the overlay work without a restart. When
  the clipboard still fails, paste and type delivery type the text through
  Keymasq instead of dropping the dictation. The overlay says Typed, clipboard
  failed, and a notification says the clipboard is unavailable.
- `voxmasq status` shows the Wayland display the daemon uses, or why it has
  none and how to import it, says when the last dictation failed, and reports
  what went wrong in a delivery that still arrived. A clipboard error names
  the cause, such as a missing `WAYLAND_DISPLAY`, instead of wl-copy's exit
  status. Failure notifications stay on screen for 10 seconds.
- GPT-6.1 Terra is the default correction model, `openai-codex/gpt-6.1-terra`
  through pi and `gpt-6.1-terra` through Codex, instead of GPT-6.1 Sol. On the
  benchmark it scored 88% fully right (2.4% WER) on the five-backend set and
  88% (2.3% WER) across all six active backends at a 1.0-second median on the
  Fast tier, the only tier Codex lists for it, so `speed = "ultrafast"` gets
  Fast with it. A model set in `config.toml` stays as it is.
- Benchmarks and charts are updated for all six active speech backends
  (including OpenAI GPT Live Transcribe and Inworld with vocabulary hints) and
  current correction models including GPT-6.1 Terra, GPT-6.2 Sol, DeepSeek
  V4.1 Flash on OpenRouter and TensorX EU, and Gemini 4 Neon.
- Settings app visual and UX polish: compact scrollable prompt field and
  explanatory subtitle in the instruction editor, readable link contrast in
  muted descriptions, no duplicate Keymasq banner on Home, model list before
  custom model entry in the picker, calmer Transcription action buttons,
  dimmed controls when correction is off, empty-key Save guard in provider
  setup, narrow-window alignment on Home, and accessibility tooltips.
- The microphone's level meter on Transcription keeps its place while it
  rests, empty and dimmed, so nothing below it moves. It keeps running while
  one of the app's own menus or dialogs is open, and stops a moment after
  another app takes the focus, the window is minimized, the page is hidden, or
  a dictation starts.
- The first run, Home, and the provider setup name a Vercel AI Gateway model
  as Transcription does, by its name in the gateway's catalog, and by its ID
  when the catalog cannot be read.
- The Keymasq banner wraps on a narrow window, with its buttons below the
  message.
- The settings app's Recognition page is now Transcription, also in the first
  run and on Home. The microphone comes first, with a live level meter read
  from a PipeWire stream of its own while the page is on screen and no
  dictation runs, and `voxmasq microphone level` shows the same. Every choice
  names its model: the local setups are Qwen3-ASR 1.7B or 0.6B on the GPU or
  the CPU, and each provider shows its model and whether a key is saved, as
  `voxmasq backend list` now does. Vercel AI Gateway's Model button picks one
  of the streaming models in its public catalog, which
  `voxmasq backend models vercel-api` lists. Each provider's menu opens its
  console and its section in the docs, changes its key, or removes it, as
  `voxmasq backend remove-key` does, which refuses the backend in use unless
  forced. A provider without a key opens one setup, the same as in the first
  run: its model, where it is hosted, the steps to get a key, and the key.
- The settings app's model and microphone pickers show the choice in full and
  open a dialog with search, the current choice checked, and a line about each
  choice. Model lists come from the engines instead of a fixed list: Codex's
  `model/list`, the models of providers pi can use, and the models Claude Code
  reports when it starts, its aliases for the newest models first. `voxmasq correction models` prints the same, and a
  model typed by hand or no longer listed is kept. Codex's Speed offers only
  the tiers the model has. Microphones show how they are connected or that
  they are virtual, their card or vendor, and the system default, as
  `voxmasq microphone list` now does.
- Check Correction is a step of its own on the Correction page. It shows how
  long the check took with which model, or the engine's error with what to do,
  as `voxmasq correction check` now also prints. Claude Code's errors, such as
  a missing login, reach the message instead of a generic failure.
- Voxmasq ships as an x86_64 AppImage, built in an Arch container with pinned
  AnyLinux helpers and verified before release. It bundles Python, the
  settings app with GTK 4 and libadwaita, the native overlay with Inter's font
  and the license files of its crates, the Vulkan worker, fontconfig, and the
  PipeWire, clipboard, and notification tools, and uses the host's graphics
  drivers and fonts. Opened without arguments, it starts the settings app,
  which offers to install it for the user without root, showing each step:
  the runtime in `~/.local/share/voxmasq/runtime`, the `voxmasq` command in
  `~/.local/bin`, a menu entry, and the user service, all through a stable
  wrapper. `--install` does the same in a terminal. The installed settings app
  checks for a release once a day and offers it on Home and in Updates, with
  its release notes. `--self-update` installs it after checking its signed
  manifest and SHA-256, and `--uninstall` keeps settings, credentials, and
  models unless given `--purge`. A `v*` tag publishes the AppImage, its
  manifest, and the signature to the release.
- `voxmasq push-to-talk refresh` points the push-to-talk superkey and the
  instructions' own keys that Voxmasq wrote for another installation at this
  one, keeping their names, and the AppImage installer runs it. `push-to-talk
  remove` removes the Voxmasq profile and the superkeys Voxmasq wrote, keeping
  what was changed in Keymasq or another profile uses.
- Programs that Voxmasq starts, such as pi, Claude Code, Codex, systemctl, and
  Keymasq's app, get the user's environment without what the AppImage set for
  its own Python and GTK. `VOXMASQ_TOOLS_DIR` names a directory of bundled
  `pw-record`, `pw-dump`, `wl-copy`, and `notify-send`.
- `scripts/build-native.sh` builds the worker and the overlay without Nix, for
  `scripts/check-arch.sh` and the AppImage alike.
- Arch Linux packages in the AUR: `voxmasq`, built from the release's source,
  and `voxmasq-bin`, from the release's prebuilt wheel and native tarball,
  which skips building the Vulkan worker. Both install the worker and overlay
  in `/usr/lib/voxmasq`, the user unit, the settings app's desktop entry, and
  the licenses of llama.cpp and the overlay's crates. Each `v*` tag attaches
  `voxmasq-VERSION-py3-none-any.whl` and
  `voxmasq-native-VERSION-x86_64.tar.zst` to its GitHub release and publishes
  both packages to the AUR.

- Settings saved while the local model is missing apply at once. Before, the
  daemon kept the previous settings until the model was downloaded.
- The settings app has the pages Correction, Instructions, Vocabulary, and
  Output. Correction turns the correction pass on or off, picks the engine,
  saying which are installed and where to get the others, the model, and the
  speed for OpenAI models, and checks that correction works. Instructions lists
  every instruction and edits one in a dialog, checked as the daemon checks the
  file before it is saved, tests a typed dictation, and gives an instruction a
  key of its own. Vocabulary edits terms and replacements, previews them on a
  sentence, and teaches a word by recording it. Output sets how the text goes
  in, the paste shortcut, the trailing space, the overlay, and notifications.
- `voxmasq instructions set`, `rename`, and `remove` edit one table of
  `instructions.toml` and keep the rest of the file, comments included.
  `voxmasq instructions key NAME` writes a Keymasq superkey that dictates with
  an instruction applied while held, and `--press` binds a key to it in the
  Voxmasq profile, next to push-to-talk.
- `voxmasq vocabulary term add` and `term remove` change the terms.
- `voxmasq output show` and `output set` show and change delivery, the
  overlay, and notifications.
- `health` reports for each correction engine whether its command is found.
- A paste shortcut must use modifiers Keymasq knows, `ctrl`, `shift`, `alt`, or
  `super` and their other names, and end with a key that is not one.

- The settings app, `voxmasq gui` or Voxmasq in the application menu, sets up
  and changes Voxmasq with GTK 4 and libadwaita. Its first run checks that
  Keymasq runs, chooses where speech is recognized, binds a push-to-talk key,
  starts the service, and lets you try a dictation without pasting it. Home
  shows the service, Keymasq, recognition, correction, and push-to-talk, with
  the action that fixes each, and the Transcription page switches setups,
  downloads and removes models, adds provider keys, and picks the
  microphone. It works without a running daemon and says when the running one
  is from another version.
- Push-to-talk is set up by pressing the key: `voxmasq push-to-talk set`, the
  settings app, and `voxmasq setup` bind the input you press, on any keyboard,
  mouse, or controller set up in Keymasq, to the Voxmasq superkey in a new
  Keymasq profile named Voxmasq, active in every app. A profile changed in
  Keymasq is never replaced. `voxmasq push-to-talk show` lists the bindings.
- `backend configure` and the settings app check a new API key with the
  provider, opening a session without audio, before saving it, and name the
  page where the provider issues keys.
- `voxmasq service start` starts the unit systemd has, enabling it when
  disabled, or installs this installation's unit. `voxmasq setup` uses it.
- The wheel installs the desktop entry `tools.keymasq.Voxmasq`, its icons, and
  AppStream data, and the Nix packages add `voxmasq-gui` with libadwaita.
- Voxmasq builds and runs without Nix. `pyproject.toml` has a setuptools
  build, so `python -m build` makes a wheel with the `voxmasq` command and the
  files it reads at runtime. `native/qwen` builds the worker with CMake,
  which downloads the llama.cpp archive pinned in
  `native/llama.cpp/source.json`, checks its SHA-256, and applies the patches
  listed there. The Nix packages use the same pin, wheel, and CMake build.
- The worker, its llama.cpp libraries, and the ggml backends install into
  `<prefix>/lib/voxmasq` with RUNPATH `$ORIGIN`, apart from any system
  llama.cpp. The worker loads ggml's backends from its own directory only, no
  longer from the working directory.
- Voxmasq finds the worker in that directory or on `PATH`, picks `qwen-local`
  as the default backend when the worker is installed and `voxtral-api`
  otherwise, and finds the overlay the same way. `VOXMASQ_QWEN_WORKER`,
  `VOXMASQ_DEFAULT_BACKEND`, `VOXMASQ_OVERLAY`, and `VOXMASQ_EXECUTABLE`
  override them.
- The recording overlay is a small Rust program in `native/overlay` instead of
  a resident Python and GTK 4 process. It draws on the CPU into shared memory,
  uses about 4 MB while visible instead of 57 to 81 MB plus 15 MB of GPU
  memory, and runs only from the start of a recording until its result fades
  out. An overlay that exits with an error, crashes, or closes before its
  recording ends hands over to notifications, and one still running 5 seconds
  after its recording is terminated.
- The overlay draws with Inter's variable font, from `InterVariable.ttf`
  beside it, or the system's Inter through fontconfig. Characters Inter lacks,
  such as Chinese or Japanese, use the font fontconfig picks for them.
  fontconfig is loaded only when needed. It builds with `cargo build --release
  --locked` and installs into `<prefix>/lib/voxmasq` beside the worker.
  The overlay needs no PyGObject, GTK, or gtk4-layer-shell, and the `overlay`
  extra is gone. PyGObject, GTK 4, and libadwaita remain for the settings app
  only.
- Only the pill style remains. `overlay.style` is accepted and ignored, so
  older files still load, and `voxmasq overlay` no longer takes `--style`. It
  previews at the configured position and margin, and `--state done` or
  `error` holds the outcome on screen.
- `voxmasq service install`, `uninstall`, and `status` write, remove, and show
  a systemd user unit for the `voxmasq` that runs them. Setup points there,
  and without an installed `voxmasq` the Keymasq superkey runs `voxmasq` from
  `PATH` instead of assuming `~/.nix-profile`.
- Voxmasq downloads the Qwen3-ASR models itself instead of Nix. `voxmasq
  model list`, `download`, `verify`, and `remove` manage them in
  `~/.local/share/voxmasq/models`, or under `XDG_DATA_HOME`, with `--json`
  output for scripts. Downloads come from Hugging Face at pinned revisions,
  check the free space first, resume after Ctrl+C or a lost connection, and
  install a model only once every file matched its pinned SHA-256. Only one
  process downloads or removes a model at a time, and `remove` refuses the
  model the settings use unless `--force`. `HF_ENDPOINT` names a mirror.
- Three setups replace picking `model` and `device` by hand:
  `large-gpu`, `small-gpu`, and `small-cpu`. `voxmasq setup` offers them for
  `qwen-local` and downloads the model needed, and `voxmasq model use SETUP`
  switches later.
- The service picks up a model downloaded or removed while it runs, without a
  restart. Errors about a missing model name the command that downloads it.
- No Nix package includes a model any more. The `#qwen-small`,
  `#qwen-model`, and `#qwen-model-small` outputs, the package's `withModels`,
  and the modules' `qwenModels` option are gone, and `VOXMASQ_QWEN_MODELS`
  remains only to point development and tests at another models folder.
- The control socket speaks a versioned protocol for the settings app and
  other clients, with `voxmasq/client.py` as its asyncio client. Every
  response carries the protocol version and errors carry a code, so a client
  tells a missing daemon, another version, and a refused command apart.
  `health` reports the backend, whether it is loaded, and the Qwen models
  installed, the correction engine and whether its command is found, the
  Keymasq session, the push-to-talk superkey, and the last reload of the
  configuration folder, naming a file that failed to load, including
  `vocabulary.toml`. `voxmasq status` shows it, and `doctor` uses the same
  checks.
- `voxmasq events` prints the daemon's event stream: states, drafts, results
  with the final text, the instructions heard and their slot values, and how
  the text was delivered, backend changes, and reloads. A subscriber that
  stops reading is dropped and never delays dictation.
- `voxmasq try` captures the next dictation, however it starts: the whole
  pipeline runs with the overlay, but the final text goes to `try` instead of
  Keymasq or stdout, with what delivery would have done.
- `voxmasq correct` takes `--with` and `--json`, reports the instructions it
  found with their phrases and slot values, runs in the daemon when one is
  running, and runs the engine also while correction is off.
  `voxmasq correction check` runs the engine once on a short draft.
- Nix files moved to `packaging/nix/` and the unit template to
  `packaging/systemd/`. `scripts/check-arch.sh` builds and checks Voxmasq from
  source in an Arch Linux container.

## 0.1.0 - 2026-10-09

First public release.

- Streaming dictation daemon and CLI over a private Unix socket, with
  `start`, `stop`, `toggle`, `cancel`, `status`, and `shutdown` controls, and
  a terminal demo that runs the same pipeline. The daemon logs the dictation
  backend and the correction engine and model at startup, after each
  configuration change, and with each recording.
- Local backend: `qwen-local`, Qwen3-ASR 1.7B through Voxmasq's own streaming
  worker on pinned llama.cpp, on Vulkan for AMD, Intel, and NVIDIA GPUs, in the
  default package, which carries Mesa's Vulkan drivers. An experimental
  `#qwen-cuda` package builds the worker on CUDA for NVIDIA GPUs. The model
  loads lazily in a few seconds, buffers speech while loading, and supports
  idle unloading. On slow GPUs its steps grow so the stream keeps up, and it
  never drops its context to re-anchor.
- `qwen-local` also runs Qwen3-ASR 0.6B, and on the CPU. The `model` and
  `device` settings choose them, and `auto` takes 1.7B on a GPU and 0.6B on
  the CPU when there is none. The `#qwen-small` package installs 0.6B instead
  of 1.7B, and the modules' `qwenModels` option or the package's `withModels`
  install both. The worker loads an AVX2 CPU backend at runtime where the
  processor has AVX2, and a baseline one otherwise, and `threads` sets its CPU
  threads. `doctor` reports the device and model it would load.
- Hosted backends: Mistral Voxtral Mini Transcribe Realtime 3, with the
  vocabulary as context bias and a choice of Mistral's global, EU, or US
  endpoint, Meta Muse Voice Transcribe,
  Inworld STT-1, and streaming models through Vercel AI Gateway,
  MAI-Transcribe-2 by default. Hosted backends capture during connection
  setup; Muse, Inworld, Vercel, and Qwen produce revisable drafts.
- `openai-api` backend: OpenAI's GPT Live Transcribe in a Realtime
  transcription session, with the vocabulary as keywords. In the benchmark
  its draft is level with MAI-Transcribe-2's and spells the most vocabulary
  terms of any backend. The API credits included with ChatGPT Pro and
  Business plans cover it.
- Correction pass through a warm pi session, GPT-6.1 Sol with low reasoning
  and the priority tier by default, Claude Code with Sonnet 5.5, or Codex,
  started with the recording. Codex runs as one app server that the service
  keeps between recordings, without the user's hooks, MCP servers, plugins,
  skills, or agent tools, and requests the Fast tier, or Ultrafast where the
  plan offers it. It corrects finished sentences while you speak, with
  every backend, and the rest after stop, so long dictations wait about as
  long as short ones; a revision that changes sent text corrects that chunk
  again. It sends draft text, not audio, applies exact-match patch edits, and
  falls back to the draft on failure or timeout. The prompt's
  fixed part comes first and pi keeps one session ID, so recordings share the
  provider's prompt cache. `speed = "fast"` adds the priority tier for OpenAI
  providers, and `speed = "ultrafast"` the ultrafast tier for GPT-6.1 Sol and
  GPT-6 Astra.
- With correction on, the final text is delivered once: copied to the
  clipboard and primary selection, then pasted through Keymasq 0.20.0 or
  newer, typed (`insert = "type"`), or only copied (`insert = "clipboard"`).
  With correction off, text is typed live, with ordered Backspace revisions
  for revisable backends.
- Instructions said at the start or end of a dictation wrap the text, change
  it, or both. "send" presses Enter, "type" types, and "copy" only copies.
  "translate to English", "clean up", "path", and "address" have the
  correction pass translate the text, turn it into clear prose, or write it
  as a file path or web address. Each is a `[NAME]` table in
  `instructions.toml`, which Voxmasq creates with these when it is missing. A
  table can hold
  phrases, which can have a `{slot}`, Keymasq controls before and after the
  text, for example to run a saved macro (Keymasq after 0.20.0), an insert
  mode, its own paste shortcut and settle wait, how long keys are held and the
  wait after each, for games that miss quick presses, a `prompt` for the model,
  `always` to apply it to every dictation, and `stream = false` to correct
  the whole dictation in one turn. One table can combine them, such as a party
  chat instruction that translates and sends. An instruction with
  `discard = true`, such as "scratch that" said at the end, drops the
  dictation: nothing is copied or sent, not even the keys of other
  instructions. Text a spoken prompt did not fully reach is only copied. Saved
  changes apply without a restart.
- `voxmasq start --with NAME` and `toggle --with NAME` apply instructions to
  one dictation as if said first, such as `--with type` or `--with clean-up`,
  `--with translate:language=English` fills a slot, and `--correction` or
  `--no-correction` turns the correction pass on or off for it. Chosen
  instructions also play their controls around live typing. Bind them in
  Keymasq profiles to choose per application.
- `voxmasq instructions list` shows every instruction with its phrases and
  what it does, and `voxmasq instructions restore` puts shipped ones back.
- `voxmasq correction show`, `set`, `on`, and `off` change the correction
  engine, model, reasoning level, speed, and timeout, `voxmasq settings`
  prints every setting in use with defaults marked, and `setup` asks for the
  correction engine. Commands that write `config.toml` keep its comments,
  order, and layout and write only what was chosen. A saved `config.toml`
  applies to the running service without a restart, and a change that leaves
  the backend alone keeps a loaded local model loaded.
- Click-through layer-shell overlay with a waveform, live draft words, and the
  result, in `pill`, `wave`, `orb`, or `caption` styles. Desktop notifications
  cover the rest.
- Vocabulary terms and replacements, with a guided trainer. Terms guide the
  correction pass, are spelling hints for `qwen-local`, and are key-term hints
  for `inworld-api`.
- Interactive setup that installs a Keymasq push-to-talk superkey, and
  `doctor` checks for tools, credentials, the GPU, the correction engine, the
  overlay, and Keymasq.
- Nix packages for Qwen (default) and hosted backends only, a
  systemd user service, NixOS and Home Manager modules, and prebuilt inference
  runtimes from the `nyrda.cachix.org` binary cache. Models come from Hugging
  Face with pinned checksums.
- `nix run .#tts` speaks text with Qwen3-TTS 1.7B on the pinned llama.cpp,
  optionally in a cloned voice, and writes WAV samples for `demo --sample`.
- Documentation of the correction pass, tier lists of the speech backends and
  correction models, and benchmarks of each, including transcribing while you
  speak against transcribing after you stop.
