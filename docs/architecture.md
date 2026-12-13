# Architecture

Voxmasq ships a CLI, a GTK 4 / libadwaita settings app, and a systemd user
service (`voxmasq daemon`) from one Python package, backed by two small native
binaries (`qwen-live-worker` in C++ and `voxmasq-overlay` in Rust). Keymasq
handles push-to-talk and text delivery.

```mermaid
flowchart LR
    CLI[CLI controls] -->|private Unix socket| Controller[Daemon]
    Capture[PipeWire capture] --> Controller
    Controller --> Qwen[Native Qwen worker]
    Controller --> API[Mistral realtime API]
    Controller --> Muse[Meta Muse realtime API]
    Controller --> Inworld[Inworld STT realtime API]
    Controller --> Vercel[Vercel AI Gateway streaming transcription]
    Controller --> OpenAI[OpenAI realtime transcription API]
    Controller --> Gemini[Gemini Live API]
    Controller --> OnePass[OpenAI Responses or Codex]
    OnePass --> Output
    OpenAI --> Draft
    Gemini --> Draft
    Inworld --> Draft
    Vercel --> Draft
    Muse --> Draft
    Qwen --> Draft[Draft transcript]
    API --> Draft
    Draft --> Overlay[Overlay process]
    Draft -->|correction on| Correction[pi, Claude Code, or Codex session]
    Correction --> Output[Final text output]
    Draft -->|correction off| Live[Live output]
    Output --> Clipboard[wl-copy clipboard]
    Output --> Keymasq[Existing Keymasq session]
    Live --> Keymasq
    Output --> Terminal[stdout]
    Live --> Terminal
```

All backends except `openai-codex` stream audio while you speak. With live drafts, capture,
recognition, correction session warm-up, and correction of
finished sentences overlap so stop waits only for the tail. With correction on
(default), nothing is typed during speech and final text is delivered once.
With correction off, text types as it arrives, at stop with one-pass models.
The daemon and `voxmasq demo` share the
same recording pipeline and a single-instance lock.

## Modules

| Area | Files | Responsibility |
| --- | --- | --- |
| CLI & config | `cli.py`, `config.py`, `configure.py`, `firstrun.py` | CLI commands, strict TOML/credential persistence, shared GUI/CLI edits, Home setup checks |
| Daemon & IPC | `daemon.py`, `client.py`, `watch.py`, `health.py` | Control socket, recording state machine, event stream, inotify reloads, shared `doctor`/`health` checks |
| Recording | `recording.py`, `audio.py`, `backends/` | Recording coordinator, 16/24 kHz PipeWire capture or WAV replay, backend registry and adapters |
| Local models | `models.py`, `model_cli.py`, `native/qwen/`, `native/llama.cpp/` | Pinned HF catalog, resumable SHA-256 downloads, C++ `qwen-live-worker`, pinned llama.cpp + patches |
| Correction | `correction.py`, `pi_fast.ts`, `engines.py`, `instructions.py`, `defaults/` | Warm `pi`/Claude/Codex sessions, patch/modifier engine, model discovery, shipped instructions |
| Output & UI | `output.py`, `indicator.py`, `native/overlay/`, `notifications.py`, `wayland.py` | Paste/type/live Backspace delivery, transient Rust Wayland overlay, `notify-send`, `WAYLAND_DISPLAY` lookup |
| Vocabulary | `vocabulary.py`, `vocabulary_cli.py`, `training.py` | Streaming phrase matcher, TOML rules, private daemon training sessions |
| Integration | `keymasq.py`, `locations.py`, `service.py`, `process.py`, `appimage.py`, `gui/` | Keymasq push-to-talk/own keys, binary/tool lookup, systemd unit, host env, AppImage launcher, GTK settings app |

## Backend interface

Each backend registers a descriptor (name, settings with defaults/choices,
credential flag, 60 s recording cap, finalization deadline: 30 s local / 60 s
hosted) and an adapter in `backends/__init__.py` (no external plugin loader).
Built-in backends: `qwen-local`, `voxtral-api`, `muse-api`, `inworld-api`,
`vercel-api`, `gemini-api`, `openai-api`, `openai-responses`, and `openai-codex`.

Both `openai-responses` and `openai-codex` set `one_pass` and have a
`model` setting that defaults to `gpt-6.3-astra`. Their `begin` receives the recording's
instruction catalog when correction is enabled. Both emit a single final
snapshot at stop. Local phrase checks and the usual delivery rules apply.

- `openai-responses` appends PCM to a Responses WebSocket buffer, waiting for each
  acknowledgment. At stop it sends the prompt and buffer reference together.
  Socket shutdown runs in the background after the result.
- `openai-codex` reuses a dedicated Codex app server. The picker filters
  `model/list` by `audio` in `inputModalities` and reads each model's service
  tiers. The recording server checks the model before starting a thread.
  A new ephemeral thread
  opens during capture without a warmup turn. FFmpeg optionally encodes Opus
  in memory. At stop the backend verifies ChatGPT authentication and sends
  one inline audio item. Cancellation interrupts an active turn. If the
  server stops responding, the next recording starts a fresh server.

| Method / property | Contract |
| --- | --- |
| `validate()` | Check local settings/dependencies without recording or paid inference |
| `prepare()` | Become ready (idempotent when already prepared) |
| `ready` | Whether preparation succeeded and the backend remains usable |
| `begin(emit)` | Start one session, emitting text deltas or revisable `Transcript(text, final)` snapshots |
| `send(pcm)` | Accept little-endian float PCM with backpressure |
| `finish()` | Flush once, complete the session, and return backend metrics |
| `cancel()` | End the session and discard remaining work |
| `close()` | Release connections, processes, and inference resources |

**To add a backend:** implement the adapter, register its descriptor in
`backends/__init__.py`, and add protocol/lifecycle tests. CLI discovery
(`backend set/configure`) and `[backends.NAME]` config follow automatically.

**Hosted API adapters** share WebSocket lifecycle, credential checks, PCM16
encoding, and opening-audio buffering (up to 60 s in RAM, ~3.7 MiB at 16 kHz /
~5.5 MiB at 24 kHz) while keeping no idle connections. `voxtral-api` emits
append-only deltas (16 kHz, 480 ms target delay, `context_bias` hints), while
`qwen-local`, `muse-api` (24/16 kHz), `inworld-api` (16 kHz, max 100 hints),
`vercel-api` (AI SDK streaming envelope, catalog-checked), `openai-api`
(24 kHz `gpt-live-transcribe`, `keywords` hints), and `gemini-api` (16 kHz
`gemini-transcribe-live-1`, one manually marked turn, `customVocabulary`
hints) emit revisable snapshots.

## Local inference and models

`qwen-local` runs `qwen-live-worker` (`native/qwen/`, built against pinned
llama.cpp using `libmtmd` + `libllama`, Vulkan by default or CUDA in
`#qwen-cuda`). ggml loads the GPU backend and the best CPU backend (AVX2+FMA or
baseline) as shared libraries from the worker directory only.

- **Streaming:** 8-second sliding encoder windows (up to 4 in context) with KV
  cache prefix reuse, keeping the last 5 tokens open for revision. Communicates
  over a private `qwen-1` pipe protocol (`P` partial snapshots, `F` final, `D`
  done, bulleted UTF-8 spelling hints per recording).
- **Vulkan tuning:** The encoder's own Vulkan device decides weight conversion
  from its reported capabilities. On AMD Vulkan devices with FP16 enabled and no
  native BF16 support (such as Vega, RDNA 1, RDNA 2, and RDNA 3, or any AMD
  device whose driver or build lacks BF16), the loader converts BF16 encoder
  weights to FP16 in memory without changing the model file. On AMD RDNA 3 and
  RDNA 3.5 GPUs with at least 32 compute units, Vulkan matrix multiplications
  across the worker (encoder and decoder) prefer smaller tiles when the default
  tiles would leave too few workgroups to keep the GPU busy. AMD GPUs with
  native BF16, Intel, NVIDIA, CUDA, and CPU keep original weight precision, and
  all other GPUs keep upstream Vulkan tile scheduling.
- **Lifecycle:** `--check-gpu` enumerates devices without loading weights. The
  worker loads lazily on first dictation, warms up on silence, stays loaded
  until `idle_timeout_seconds`, and is reaped on cancel, backend switch, or
  shutdown.
- **Model downloads (`models.py`):** pinned HF revisions and SHA-256 hashes for
  `1.7b` and `0.6b` stored in `$XDG_DATA_HOME/voxmasq/models`. Downloads take a
  per-model `flock`, verify free space (+100 MB), stream resumable `.part` files
  into `.NAME.download/`, verify SHA-256, and atomically rename into place. The
  daemon watches the folder via inotify and reloads `qwen-local` automatically.

## Correction pass

Each recording spawns or reuses an engine session in parallel with audio capture
(using `XDG_RUNTIME_DIR` as cwd): `pi` (RPC mode, fixed `--session-id` for
prompt cache reuse, `pi_fast.ts` for OpenAI priority/ultrafast tiers), `claude`
(`stream-json`, no tools/persistence), or a long-lived `codex app-server`
(ephemeral read-only threads, isolated `CODEX_HOME` symlinking `auth.json`,
stripped catalog per model, recycled every 100 threads, `serviceTiers`
negotiation).

- **Patch protocol:** system prompt starts with a >1,024-token cacheable prefix
  followed by vocabulary terms and instructions. Draft chunks go in `<draft>`
  and replies return exact-once `old -> new` edits in `<patch>` (length bounded
  to 0.5x–1.6x). Finished sentences stable for 2.5 s of audio are cut and
  corrected while speaking. Revisions from revisable backends drop affected
  chunks and recut.
- **Instructions & modifiers:** `<instructions>` lists matched edge commands
  with exact-match fallback. Instructions with a `prompt` (modifiers) accept
  whole-text `<text>` replies (0.25x–4x length), carry active modifiers forward
  via `<modifiers>`, and with `stream = false` send the full `<draft complete>`
  after stop. A missed spoken modifier falls back to clipboard-only delivery.
- **Failure safety:** timeouts or session errors keep already-corrected chunks
  and deliver the remaining draft unchanged, never failing the recording.
- **Timing after stop:** each recording's metrics hold `timeline`, the seconds
  after stop (the `stop` command, or capture ending at its limit) at which
  `audio_closed`, `draft_final`, `correction_sent`, `first_token`,
  `correction_done`, and `delivered` happened. `correction_sent` is the turn
  for the text left at stop, which waits for a turn still running or the
  warm-up (`correction_waited_for`). `first_token` is its first streamed
  reasoning or text, so hidden reasoning counts before it, and
  `correction_tokens` its `input` (including `cached`), `output`, and, where
  the engine reports it, `reasoning` tokens. Steps that did not happen are
  left out. The daemon logs each completed dictation as one self-contained
  `done` line with its models and per-step durations in milliseconds, which
  `scripts/latency.py` summarizes per setup with median and p90.

## Overlay and notifications

`indicator.py` spawns `voxmasq-overlay` (`native/overlay/`, pure Rust using
`smithay-client-toolkit`, `tiny-skia`, and `swash`, ~4 MB RAM, no GPU or
`libwayland-client`) per recording on the `wlr-layer-shell` overlay layer
(namespace `voxmasq`, non-focusable, click-through). The daemon feeds JSON lines
to stdin (states, 25 Hz levels, last 4,000 draft chars) without blocking and
closes stdin at completion so the overlay fades out and exits (5 s kill guard).

Font lookup order: `VOXMASQ_OVERLAY_FONT`, `InterVariable.ttf` beside the
binary (or `../lib/voxmasq`), fontconfig `Inter`, then fontconfig default
sans-serif (`libfontconfig.so.1` loaded via `dlopen` only when needed, compiled
in via `VOXMASQ_FONTCONFIG` on Nix).

`notifications.py` sends serialized async `notify-send` updates (2 s timeout,
5 min expiry, never containing transcript text). The overlay suppresses all
notifications except errors, and notifications take over if the overlay fails.

## Control protocol

The daemon listens on `$XDG_RUNTIME_DIR/voxmasq/control.sock` (dir `0700`,
socket `0600`) using newline-delimited JSON. `PROTOCOL = 1` in `client.py` is
sent on every request and returned on every response (checked once per
connection). Limits: 256 KiB request, 1 MiB response/event, 5 s read/write
timeout, `wait` timeout default 30 s (max 3,600 s).

Failed requests return `{"status": "error", "code": CODE, "message": TEXT, "protocol": 2}`
(or `"status": "timeout"` on wait expiry). Codes: `invalid`, `busy`, `backend`,
`config_path`, `capture_taken`, `protocol`, `timeout`, `failed`. `client.py`
maps these to `NotRunning`, `ProtocolMismatch`, `WaitTimeout`, and `Error`.

### Commands

| Command | Request fields | Response |
| --- | --- | --- |
| `status` | — | Daemon state (`starting`, `idle`, `connecting`, `recording`, `flushing`, `correcting`, `draining`, `switching`, `error`), `backend`, `last_result` metrics (no text), `capture`, `reload` |
| `health` | — | `status` plus `backend.models`, `correction` (and `engines`), `keymasq`, `superkey`, `display`, `config_path` |
| `start` | `with`, `correction`, `wait`, `timeout` | Status once accepted, or once capture is ready (`wait`) |
| `stop`, `cancel` | `wait`, `timeout` | Status once accepted or finished (`wait`) |
| `toggle` | `with`, `correction` | Behaves as `start` or `stop` (no-op while finishing) |
| `shutdown` | — | Status, then daemon exits |
| `correct` | `text`, `with`, `config_path` | Correction result (see below) |
| `backend` | `backend`, `config_path` | Selects/reloads backend, returns status |
| `configure` | `config`, `config_path`, `backend_name`, `restart` | Applies and saves config, returns status |
| `subscribe` | `capture` | `subscribed` event, then persistent event stream |
| `training` | `config_path` | Private persistent training session (raw in-memory text only) |

### Text correction

`correct` runs the configured engine on up to 16,384 characters (applying
vocabulary replacements first, even when correction is globally off) without
delivering output, bounded to `2 * timeout_seconds + 10 s`. It returns `text`,
`draft`, `instructions` (`name`, `source`, `phrase`, `slots`), `delivery`
(`output`, `mode`, `copy`, `keymasq`, `before`, `after`, `paste_shortcut`),
`discarded`, `engine`, `model`, `warm_seconds`, `metrics`, and `error`. Refused
with `busy` during dictation, training, backend switch, or another `correct`.

### Events

`subscribe` replies with `"event": "subscribed"` (the status object) and then
streams events on a non-blocking 256-event queue (new drafts coalesce, stalled
clients exceeding the queue or 5 s write timeout are dropped):

| Event | Fields |
| --- | --- |
| `state` | `state`, `recording_id`, `training`, `captured`, `error` |
| `draft` | `recording_id`, `captured`, `text` (full current draft) |
| `result` | `recording_id`, `status` (`completed`/`cancelled`/`failed`), `error`, `captured`, `text`, `draft`, `instructions`, `delivery`, `metrics` |
| `backend` | Updated `backend` status object |
| `reload` | Updated `reload` object (`ok`, `file`, `error`, `changed`, `at`) |
| `models` | `installed` list of Qwen model names |
| `capture` | `armed` boolean |
| `error` | `code`, `message` (for refused stream commands) |
| `closed` | `reason` (`shutdown` or `dropped`), `message` |

### Capture

A subscriber arms capture via `"capture": true` in `subscribe` or by sending
`{"command": "capture"}` / `{"command": "release"}` on the stream (one capturing
client at a time, else `capture_taken`). Dictations started while armed run the
full pipeline (overlay ends with `Captured`, delivery actions reported but not
executed) and send `draft` and full `result` only to the capturing client (other
subscribers get a summary `result` without text). A captured dictation never
delivers to Keymasq even if the client disconnects mid-recording.

## Settings app and configuration

`voxmasq gui` runs `Adw.Application` (`tools.keymasq.Voxmasq`) on PyGObject's
`GLibEventLoopPolicy`, sharing `client.py`, `configure.py`, `models.py`,
`keymasq.py`, and `vocabulary.py` with the CLI. `gui/state.py` keeps one
`subscribe` stream plus a 10 s Keymasq/systemd poll, runs file I/O in threads,
arms capture only when **Try it** is visible and focused, streams mic levels via
a non-blocking 50 ms `pw-record` stream, and captures push-to-talk inputs via
Keymasq's `capture_combo` in 5 s slices.

Config saves use `tomlkit` to preserve comments and layout. Missing
`instructions.toml` is atomically seeded from `voxmasq/defaults/`. The daemon
watches the config folder with inotify (0.1 s settle) to hot-reload settings and
instructions without restarting an unchanged local backend.

## Install layout

To build from source, run [`scripts/build-native.sh PREFIX`](../scripts/build-native.sh)
to build and install the C++ worker and Rust overlay. Install the Python
wheel into the same prefix.

Every packaging method builds three parts: the Python wheel (`pyproject.toml`),
`native/qwen` via CMake into `<prefix>/lib/voxmasq` (with `$ORIGIN` RUNPATH so
bundled `libllama`/`libmtmd`/`libggml` never clash with system libraries), and
`native/overlay` via `cargo build --release --locked` into
`<prefix>/lib/voxmasq/voxmasq-overlay`. Nix and the AppImage put
`InterVariable.ttf` beside it. Distribution packages use fontconfig.
`native/llama.cpp/source.json` pins the llama.cpp commit, archive SHA-256, and
patches for both CMake and Nix (`LLAMA_CPP_ARCHIVE` / `LLAMA_CPP_SOURCE_DIR`).

| Part | Lookup order (`locations.py`) |
| --- | --- |
| Qwen worker | `VOXMASQ_QWEN_WORKER`, then `lib/voxmasq/qwen-live-worker` under package prefix, `sys.prefix`, `~/.local`, `/usr/local`, `/usr`, then `PATH` |
| Default backend | `VOXMASQ_DEFAULT_BACKEND`, else `qwen-local` if worker is found, else `voxtral-api` |
| Qwen models | `VOXMASQ_QWEN_MODELS`, else `$XDG_DATA_HOME/voxmasq/models` (`~/.local/share/voxmasq/models`) |
| Overlay | `VOXMASQ_OVERLAY`, then `lib/voxmasq/voxmasq-overlay` under the same prefixes, then `PATH` |
| Settings app | `VOXMASQ_GUI`, else `python -m voxmasq.gui` |
| External tools (`pw-record`, `pw-dump`, `wl-copy`, `notify-send`) | `VOXMASQ_TOOLS_DIR`, else `PATH` |
| `voxmasq` executable (unit & superkeys) | `VOXMASQ_EXECUTABLE`, else invoking script (unless in `/nix/store`), else `voxmasq` on `PATH` |

- **Nix:** wraps binaries with store paths, `VK_ADD_DRIVER_FILES` (Mesa Vulkan),
  and bundled tools.
- **AUR, DEB and RPM:** install the wheel into system Python, worker/overlay into
  `/usr/lib/voxmasq`, and unit into `/usr/lib/systemd/user/voxmasq.service`.
- **AppImage:** bundles runtime, tools, and GTK, sets `VOXMASQ_LAUNCHER` and the
  overrides above (`VOXMASQ_EXECUTABLE` points to `~/.local/bin/voxmasq`), and
  uses `voxmasq.process.host_environment()` so spawned host programs never see
  AppImage library/Python variables.
