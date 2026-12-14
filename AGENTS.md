# Voxmasq agent guide

## Project

Voxmasq is a Linux streaming dictation app, shipped as an AppImage, packaged
with Nix, AUR, DEB and RPM packages, or built from source with CMake, Cargo, and
`python -m build`. It has a `voxmasq` CLI, a GTK 4 and libadwaita settings
app run as `voxmasq gui` with setup on Home, and a `voxmasq.service` systemd
user service running `voxmasq daemon`. The AppImage installs itself per user without root, from
its settings app or `--install`, and updates itself from signed releases.
Keymasq is required: it delivers the text and runs the push-to-talk key,
which Voxmasq binds in a Keymasq profile named Voxmasq.
The daemon captures audio through PipeWire and shows the backend's draft in a
layer-shell overlay, a small Rust program it starts for each recording. With
correction on (default), nothing is typed while recording: pi, Claude Code, or
Codex patches the draft, finished sentences while you speak and the rest after
stop, then the final text is delivered once, copied to
the clipboard and pasted or typed through an existing Keymasq session, or
printed to stdout. Instructions said at the start
or end wrap the text, change it, or both: "send" adds Keymasq controls, "type"
chooses paste, typing, or clipboard only, and one with a `prompt`, such as
"translate to English", has the correction model change the text itself.
`voxmasq start --with NAME` applies one without saying it, `always = true` in
its file applies it to every dictation, and `--correction` or `--no-correction`
overrides the correction pass, for one recording. With correction off, text is typed live through Keymasq or
printed to stdout as it is recognized. CLI recording
controls use a private Unix socket, whose versioned protocol also streams
events and captures dictations for trying them without delivery. The terminal demo shares the daemon's
recording pipeline.

## Backends

- `qwen-local`: Qwen3-ASR through Voxmasq's own llama.cpp worker on Vulkan,
  the default package's backend and the only local one. Its `model` setting
  picks 1.7B or 0.6B and `device` the GPU or the CPU, and `auto` takes 1.7B on
  a GPU and 0.6B on the CPU. No package includes a model: Voxmasq downloads
  them from Hugging Face at pinned revisions and SHA-256 hashes into
  `$XDG_DATA_HOME/voxmasq/models`, with `voxmasq model download`, `model use`,
  or `setup`, and the daemon notices models that arrive or go without a
  restart. Users choose one of three setups, the large model on the GPU or
  the small one on the GPU or the CPU. The experimental `#qwen-cuda` package builds the same worker on
  llama.cpp's CUDA backend. ggml loads the GPU backend and the best CPU
  variant as shared libraries at runtime. Vocabulary terms are spelling hints.
  CMake builds the worker against the llama.cpp pin in `native/llama.cpp/`,
  and Nix adds Mesa's Vulkan drivers.
- `voxtral-api`: hosted Voxtral Mini Transcribe Realtime 3 through Mistral,
  using an API key, on its global, EU, or US endpoint. Vocabulary terms are
  context-bias hints. The API-only
  Nix package has no local inference dependencies.
- `muse-api`: Meta Muse Voice Transcribe realtime, using a separate API key.
- `inworld-api`: Inworld STT-1 realtime with separate Basic credentials.
  Vocabulary terms are key-term hints.
- `vercel-api`: a streaming model through Vercel AI Gateway's beta WebSocket
  envelope, `microsoft/mai-transcribe-2-streaming` by default, using an AI
  Gateway key. Configuration checks the model in the public catalog. Google's
  models get vocabulary terms as custom vocabulary and the recording as one
  turn.
- `openai-api`: OpenAI's GPT Live Transcribe in a Realtime transcription
  session, using an OpenAI API key. Vocabulary terms are keywords.
- `gemini-api`: Google's Gemini Transcribe Live 1 through the Gemini Live API,
  using a Gemini API key, with the recording marked as one turn. Vocabulary
  terms are custom vocabulary.
- `openai-responses`: an audio model on the OpenAI Responses WebSocket. The backend
  uploads audio while recording and sends the prompt once for a final
  transcript at stop. With correction on it applies prompts in that request
  and Voxmasq checks spoken instructions locally before delivery.
- `openai-codex`: the same one-pass dictation through Codex's ChatGPT login.
  It prepares a thread and optionally encodes Opus while recording, then
  submits the complete audio at stop in one turn. Standard is the default.
  Settings list Codex models with audio input and the selected model’s speeds.
  Both one-pass backends default to `gpt-6.3-astra`.

  Hosted backends capture audio while opening their per-recording session.
  Qwen, Muse, Inworld, Vercel, OpenAI, and Gemini emit revisable transcript snapshots that
  replace the draft, or, when typing live, become ordered Backspace patches.

Backend descriptors and adapters provide a shared interface. Configuration uses
TOML with backend settings under `[backends.NAME]` in `config.toml`, and
one `[NAME]` table per instruction in `instructions.toml`, a file Voxmasq
seeds with the instructions it ships when missing. The daemon applies saved
changes to `config.toml` and `instructions.toml` without a restart, and CLI commands
that write `config.toml` keep its comments. See `docs/architecture.md`
for lifecycle and protocol details.

## Code structure

- `voxmasq/cli.py`, `voxmasq/config.py`: CLI, setup, settings, and credentials.
- `voxmasq/configure.py`, `voxmasq/firstrun.py`: the configuration changes the
  settings app makes and the CLI shares, such as keys checked with the
  provider and instructions edited one table at a time, and Home's setup
  decisions, such as what the service needs.
- `voxmasq/gui/`: the settings app. `state.py` is the store the pages read,
  kept current from the files, systemd, and one daemon subscription; `aio.py`
  runs asyncio on GLib's main loop; `strings.py` holds every text it shows;
  one module per page or dialog, `home.py` for the setup checklist, `picker.py`
  for the searchable model and microphone pickers, and
  `appimage.py` for the AppImage's install page and updates. Everything it
  does is also a CLI command.
- `voxmasq/appimage.py`: the AppImage launcher's interface as the settings app
  runs it, status and update parsing, the daily check, and release notes.
- `voxmasq/keymasq.py`: push-to-talk in Keymasq, the Voxmasq superkey and
  profile, instructions' own superkeys, pointing them at another installation
  or removing them, and capturing a pressed input through the Keymasq session
  socket.
- `voxmasq/daemon.py`, `voxmasq/watch.py`: control socket, recording lifecycle,
  event subscribers and capture, and inotify reloading of `config.toml`,
  `instructions.toml`, and the models folder.
- `voxmasq/client.py`, `voxmasq/health.py`: the control protocol's asyncio
  client, which the CLI and the settings app share, and the checks `doctor`
  and the daemon's `health` share.
- `voxmasq/recording.py`, `voxmasq/audio.py`: recording pipeline and audio capture.
- `voxmasq/backends/`: backend registry and inference adapters; `qwen.py`
  drives the local worker over its private pipe protocol.
- `voxmasq/models.py`, `voxmasq/model_cli.py`: the pinned Qwen3-ASR catalog
  and setups, and downloading, verifying, and removing models, called
  in-process by the CLI and the settings app, and `voxmasq model`.
- `voxmasq/correction.py`, `voxmasq/pi_fast.ts`: correction sessions, patches,
  the shared Codex app server, and the pi priority-tier extension.
- `voxmasq/engines.py`: the models each correction engine offers, asked of the
  engine, for `voxmasq correction models` and the settings app's model picker,
  and what to do about a failed check.
- `voxmasq/instructions.py`, `voxmasq/defaults/`: the model's prompt sections
  for instructions and edge matching, and the shipped instructions, one file
  each, that make up a missing `instructions.toml`.
- `voxmasq/indicator.py`: starts an overlay process for each recording and
  feeds it.
- `voxmasq/output.py`: final delivery (stdout, clipboard, Keymasq paste or typing)
  and live typing with Backspace patches.
- `voxmasq/wayland.py`: the daemon's Wayland display for the clipboard and the
  overlay, taken from the systemd user manager when the service started
  before the compositor exported it.
- `voxmasq/locations.py`, `voxmasq/service.py`: where the worker, the overlay,
  and `voxmasq` itself are installed, the default backend, and
  `voxmasq service`, which writes the systemd user unit.
- `native/qwen/`: the Qwen streaming worker and its CMake build, which installs
  it with its libraries into `<prefix>/lib/voxmasq`.
- `native/overlay/`: the recording overlay, a small Rust layer-shell client
  that draws on the CPU, built with `cargo build --release --locked` and
  installed into `<prefix>/lib/voxmasq` with Inter's font beside it.
- `native/llama.cpp/`: `source.json`, the llama.cpp archive, commit, SHA-256,
  and patch list that CMake and Nix both read, and `patches/`.
- `pyproject.toml`: the setuptools build of the Python package and its version.
  The flake reads it, and a test keeps `voxmasq/__init__.py` and
  `CHANGELOG.md` in step.
- `flake.nix`, `packaging/nix/`: Nix packages, runtime, NixOS and Home
  Manager modules, development shell, and checks.
- `packaging/desktop/`: the settings app's desktop entry and AppStream data,
  which the wheel installs with its icons from `voxmasq/gui/data/`.
- `packaging/systemd/`: the systemd user unit template, with `@executable@`
  for each packaging method to fill in. `voxmasq/service.py` holds the same
  unit, and a test keeps them equal.
- `packaging/appimage/`: the AppImage, built in an Arch container with pinned
  AnyLinux helpers, and its launcher, which installs it per user without root
  and updates it from signed GitHub release manifests. Its README documents
  the launcher's commands and output, which the settings app reads.
  `voxmasq/process.py` gives every program Voxmasq starts the host's
  environment without the AppImage's.
- `.github/workflows/`: `check.yml` runs the Nix checks, `appimage.yml`
  builds and verifies the AppImage and attaches it to the release of a `v*` tag,
  and `aur.yml` builds the AUR packages and, on a `v*` tag, attaches their
  release assets and publishes them to the AUR. `native-packages.yml` builds
  and tests DEB and RPM packages, signs tag releases and optionally submits
  a source RPM to COPR.
- `scripts/build-native.sh`: builds the worker and the overlay without Nix
  into a prefix, for `scripts/check-arch.sh` and the AppImage alike.
- `packaging/aur/`: the AUR packages `voxmasq`, built from the tag's source,
  and `voxmasq-bin`, from the release's wheel and native tarball, with
  `aur.sh`, which builds, checks, and publishes them, and a README for
  maintainers.
- `packaging/linux/`: shared offline build, container checks, signing and
  repository integration instructions for `packaging/debian/` and
  `packaging/rpm/`. See `docs/packages.md` for installation.
- `scripts/check-arch.sh`: the build from source and its checks in an Arch
  container.
- `scripts/docshots.py`: captures dark documentation screenshots of
  `voxmasq gui` into `docs/images/` on a hidden Hyprland workspace via
  `hyprmasq` using a deterministic fixture store.
- `scripts/latency.py`: the median and p90 of each step after stop, per
  setup, from the daemon's `done` lines in the journal.
- `scripts/release-attach.sh`: attaches files to a tag's GitHub release,
  creating it first, for every release job.
- `lab/nvidia/`: a NixOS test VM with one NVIDIA card, rented on Vast.ai, and
  the checks run on it, `check.sh` and `nvml.py`. `nvidia-ab` with
  `check-ab.sh` and `ab-report.py` measures a change against `main` on the same
  card, and `rent.sh` runs a whole rental unattended. Its README records the
  procedure and each run.
- `tests/`: pytest suite.
- `docs/`, `examples/`: architecture, usage, the correction pass, benchmarks,
  and sample configuration. `docs/benchmarks/charts.py` redraws the
  benchmark charts in `docs/images` from the JSON beside it.

## Work rules

- Work in the current checkout and preserve unrelated local changes.
- Match surrounding code patterns and keep daemon operations async-friendly.
- Update behavior docs and examples when user-visible behavior changes.
- Run Python and Rust tools through `nix develop -c`.
- For code changes, run `nix flake check`, which runs Ruff and pytest, and
  the overlay's Rust tests, rustfmt, and clippy. While working on the overlay,
  run `cargo test`, `cargo clippy -- -D warnings`, and `cargo fmt --check` in
  `native/overlay` through `nix develop -c`.
  For packaging or native changes, also run `nix build . .#api .#qwen-cuda`
  and `scripts/check-arch.sh`, the build without Nix. For AppImage or native
  changes, run `packaging/appimage/build-in-container.sh`, which builds and
  verifies the AppImage, and the isolated desktop checks in `CONTRIBUTING.md`.
- AppImage changes keep its guarantees: no step needs root, nothing written
  names a path in the AppImage's mount, an update is verified by signature and
  SHA-256 before it switches the runtime in one rename, uninstall keeps user
  data without `--purge`, host programs get `host_environment()`, no graphics
  driver is bundled, CI never publishes from a pull request, and every
  downloaded build input is pinned by checksum. The launcher's output is an
  interface: change `packaging/appimage/README.md` and `voxmasq/appimage.py`
  with it, and bump `assets/integration-version` for a new install layout.
- Test the AppImage on a desktop with a temporary `HOME` and XDG folders, a
  temporary bin folder, and a `systemctl` stand-in, never against the user's
  own `voxmasq.service`, `~/.local/bin/voxmasq`, settings, or Keymasq
  profiles.
- For changes to `packaging/aur/` or to what the packages install, build both
  packages with `packaging/aur/aur.sh` in an Arch container, see
  `packaging/aur/README.md`, and keep both PKGBUILDs' dependencies equal and
  their `pkgver` on the project version, which `tests/test_aur.py` checks. A
  new dependency in the README's runtime table goes into both PKGBUILDs.
  Never tag or publish to the AUR from a branch.
- Nix is one packaging method. Keep the app working without it: runtime
  lookups go through `voxmasq/locations.py`, and Nix-only wiring such as
  `VK_ADD_DRIVER_FILES` stays in the Nix wrapper.
- Keep verification proportional. Documentation-only edits need a diff review.
  Live inference and desktop checks are described in `CONTRIBUTING.md`.
- For speech samples, use `nix run .#tts -- "TEXT" -o FILE.wav` rather than
  another synthesizer. It speaks the text with local Qwen3-TTS in the user's
  cloned voice from `~/.local/share/voxmasq/tts-speaker[-LANG].wav` when
  present, and `--lang de` switches language. See `CONTRIBUTING.md`.
