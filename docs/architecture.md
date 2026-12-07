# Architecture

Voxmasq has a CLI, a settings app, and a systemd user service. The service runs
`voxmasq daemon`; all three use the same Python package. Backend-specific
inference lives behind a small adapter interface. Keymasq delivers the text and
runs the push-to-talk key; Voxmasq writes only its own superkey and profile
there.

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
    OpenAI --> Draft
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

Every backend streams: audio goes to the model as it is captured, and text
comes back while you speak. Recording, recognition, and the correction
session's startup and finished sentences' correction overlap, so stop leaves
only the recognition tail and the correction of the last sentences. Batch-only models are not supported, because they would
add their whole processing time after stop.

The backend produces a draft while you speak, shown in the overlay. With
correction on, the default, the draft is never sent to the focused application.
The correction pass patches finished sentences while you speak and the rest
after stop, and the final text is delivered once. With correction off, text is
delivered live as it is recognized.
Vocabulary training collects raw text in memory and never corrects it.

## Responsibilities

- `cli.py` parses commands and provides the interactive configuration and demo.
- `config.py` validates and atomically saves Voxmasq settings and private credentials.
- `daemon.py` owns the control socket, selected backend, recording state, and event subscribers.
- `client.py` is the control protocol's client, which the CLI and the settings app use.
- `configure.py` holds the configuration changes the settings app makes and the CLI shares: keys checked with the provider and saved privately, and selections.
- `firstrun.py` decides what the first run suggests, whether recognition can run, and what the service needs.
- `gui/` is the settings app, see [settings app](#settings-app).
- `health.py` holds the checks `doctor` and the daemon's `health` share: Keymasq, the correction engine, and the superkey.
- `watch.py` reads inotify events for a folder and reports changes once saves settle.
- `recording.py` coordinates capture, backend, draft, correction, output, flush, and cancellation.
- `audio.py` captures 16 or 24 kHz mono float PCM or replays a WAV with sample-count pacing.
- `backends/` contains descriptors and independently imported inference adapters.
- `vocabulary.py` handles TOML corrections and streaming phrase matching.
- `vocabulary_cli.py` provides mapping commands and the terminal trainer.
- `training.py` owns private training recordings on the daemon connection.
- `notifications.py` sends optional desktop state notifications asynchronously.
- `correction.py` runs the warm pi, Claude Code, or Codex session and applies its patches, or its whole-text replies while an instruction's prompt applies.
- `instructions.py` holds the prompt sections for instructions and the edge matching that removes their phrases from the text.
- `defaults/` holds the instructions Voxmasq ships, one file each, which become the tables of a new `instructions.toml`.
- `pi_fast.ts` is a pi extension that requests OpenAI's priority or ultrafast service tier for OpenAI models.
- `indicator.py` starts an overlay process for each recording and sends it state, levels, and draft text.
- `keymasq.py` sets up push-to-talk in Keymasq: the Voxmasq superkey and profile, the inputs bound to it, and capturing a pressed input through the Keymasq session.
- `process.py` reaps child processes and holds the single-instance lock.
- `models.py` holds the pinned Qwen3-ASR catalog and the setups offered to users, and downloads, verifies, and removes models, and `model_cli.py` is `voxmasq model`.
- `locations.py` finds the Qwen worker, the overlay, and the installed `voxmasq` for every packaging method, and picks the default backend.
- `service.py` writes, removes, and reports the systemd user unit for `voxmasq service`.
- `output.py` delivers the final text once (`Output`: stdout, the clipboard only, or clipboard plus Keymasq paste or typing with instruction controls) or types it live (`LiveOutput`), each through one tracked Keymasq connection. When the clipboard fails, paste and type delivery type the text instead and report a `delivery_warning` in the dictation's result.
- `wayland.py` finds the Wayland display for the clipboard and the overlay. Before each recording and for `health`, the daemon keeps its `WAYLAND_DISPLAY` while that socket exists, and otherwise takes the systemd user manager's, since a service can start before the compositor exports it.
- `native/qwen/` contains the Qwen worker and its CMake build, and `native/llama.cpp/` the llama.cpp pin and patches it builds against.
- `native/overlay/` contains the recording overlay, a Rust program built with Cargo.
- `packaging/systemd/` holds the user unit template, and `packaging/nix/` the Nix runtimes, NixOS and Home Manager modules, and test tools that `flake.nix` uses.

The daemon and demo use the same recording function. A private single-instance
lock prevents duplicate daemons or a concurrent demo loading a second model.
Control commands remain responsive while inference and output run asynchronously.

## Backend interface

A descriptor declares the backend name, description, settings, recording limit,
and finalization deadline. Settings declare their type through a default value,
optional allowed choices, and whether configuration requires private credentials.
The CLI discovers its setup fields from the descriptor.

An adapter implements:

| Method/property | Contract |
| --- | --- |
| `validate()` | Check local configuration/dependencies without recording or paid inference |
| `prepare()` | Become ready; idempotent when already prepared |
| `ready` | Whether preparation succeeded and the backend remains usable |
| `begin(emit)` | Begin one session, emitting text deltas or complete `Transcript` versions through the callback |
| `send(pcm)` | Accept little-endian float PCM with backpressure |
| `finish()` | Flush once, complete the session, return backend metrics |
| `cancel()` | End the session and discard remaining work |
| `close()` | Release connections/processes and all inference resources |

To add a backend, add its adapter and descriptor in `backends/__init__.py`, plus
protocol and lifecycle tests. CLI syntax remains `backend set NAME` and
`backend configure NAME`, with settings under `[backends.NAME]`. There is no
external plugin loader. Built-in backends are `qwen-local`, `voxtral-api`, `muse-api`, `inworld-api`, `vercel-api`, and `openai-api`.

## Local inference

`qwen-local` runs `qwen-live-worker`, Voxmasq's C++ worker in `native/qwen/`,
built against pinned llama.cpp: libmtmd runs the Qwen3-ASR audio encoder and
libllama the decoder. The default package builds llama.cpp's Vulkan backend,
and `#qwen-cuda` its CUDA backend. ggml loads the GPU backend and one of its
CPU backends as shared libraries at startup, from the worker's own directory
only. The build makes two CPU backends, one for AVX2 and FMA and a baseline
for processors without, and ggml picks the one the processor supports.

### Models

`models.py` holds the catalog: for `1.7b` and `0.6b`, the Hugging Face
repository and pinned revision, and each file's name, size, and SHA-256, the
Q8_0 decoder GGUF and the bf16 `mmproj-*` encoder GGUF. It also lists the
three setups offered to users, `large-gpu`, `small-gpu`, and `small-cpu`, as
`model` and `device` settings, and finds the models `auto` may pick. The CLI
calls it in-process, and so does the settings app, whether or not the daemon
runs.

Models live in `$XDG_DATA_HOME/voxmasq/models`, one folder per model named as
the `model` setting. `VOXMASQ_QWEN_MODELS` replaces that folder for
development and tests. A model counts as installed when its folder exists,
and only complete, verified folders are ever given that name:

1. A download takes the lock `.NAME.lock` with `flock`, so a second download,
   check, or removal of the same model fails with `Busy`, also from another
   process.
2. It checks the free space for the bytes still missing plus 100 MB.
3. Each file streams into `.NAME.download/FILE.part` through `urllib`, which
   follows Hugging Face's redirect and honors proxy variables. An existing
   part is hashed first and resumed with a `Range` request. A server that
   answers with the whole file restarts the part.
4. A file whose SHA-256 differs is deleted and the download fails. A matching
   one is synced and renamed to `FILE`, so a later run skips it.
5. Once every file matched, `.NAME.download` is renamed to `NAME`.

Cancelling through a `threading.Event`, or by cancelling `download_async`'s
task, stops at the next read and keeps the part. Progress events carry the
phase, the file, and the bytes done and in total over the whole model, at
most ten a second. `remove` renames the model's folder to a hidden name
before deleting it, and refuses a model the configuration may load unless
forced.

The daemon watches the models folder with inotify, ignoring hidden names, so
it sees only the renames into and out of place. When the installed models
differ from what the backend last validated, it recreates qwen-local once
idle: a missing model that arrived ends the error state, `auto` picks again,
and a removed model in use sets the error state at once. The backend also
picks again before loading the worker when its chosen model's folder is
gone. Settings saved while the model is missing still apply: the backend
stays in the error state and says which model to download, and the reload
counts as loaded.

### The worker

The worker takes `--device gpu` or `--device cpu`, `--threads N`, and the
model folder. On the GPU it picks the first discrete GPU, or else an
integrated one, and runs the decoder and encoder on that device only. On the
CPU it loads no layer or buffer onto a GPU. Without `--device cpu`, a missing
GPU is an error rather than a fallback. The Python backend resolves `auto`
before the first load, with the worker's `--check-gpu` mode when `device` is
not `cpu`, and keeps the choice while the backend lives.

Mesa only loads into a process whose glibc is at least as new as its own. The
Nix wrapper adds Mesa's Vulkan drivers from the package's nixpkgs through
`VK_ADD_DRIVER_FILES`, so a system Mesa newer than the package cannot leave the
worker without a device. The system's drivers still load, and llama.cpp keeps
one device per GPU.

The streaming method follows antirez's qwen-asr. The encoder attends within
8-second windows: completed windows are encoded once and cached, the partial
one is encoded again each step, and at most four windows stay in context. Each
step builds the chat template around the audio rows, the spelling-hint prompt,
and the decoded text without its last five tokens, which stay open for
revision. Positions the KV cache shares with the previous step are kept, so
usually only the partial window and the text are prefilled. The KV cache is
sized from these limits and the prompt, 768 positions without hints. Commits,
the overlap check, repetition suppression, and recovery resets follow qwen-asr,
with three differences. The worker never re-anchors periodically, which dropped
the cached audio and lost or repeated text. A step that decodes fewer tokens
than it rolled back keeps the committed text instead of emitting its end
again. The final step always commits, where a recovery reset would discard
its text.

A step encodes whole seconds, at least one and at most one 8-second window. It
takes every whole second that arrived while the previous step ran, so a fast
GPU updates every second, and on a slow one steps grow until each fits in the
audio it consumes. Only the last step of a recording can end mid-second;
silence pads it.

A `--check-gpu` worker mode enumerates devices and exits without loading the
model. `doctor` runs the same resolution and reports the device and model.
Daemon startup and backend selection validate local dependencies, the worker
and the chosen model's folder, without starting
a worker or allocating model VRAM. First dictation uses the same capture and reload
path as an evicted backend. After loading, the worker warms up on one to eight
seconds of silence, so the first recording meets no uncompiled shapes. The CPU
compiles no shaders, so it warms up on one second only. The
worker stays loaded between completed recordings by default. The local
`idle_timeout_seconds` setting unloads it after an idle interval; zero disables
unloading. The timer starts when recording/output completion returns the daemon to idle. Eviction and recording start share the control lock.
An unloaded backend remains idle with backend status `unloaded` and reloads on the next start.
Cancelling reaps the worker to isolate pending native work.
Switching to the API or shutting down reaps the worker and releases its GPU memory.

The private pipe protocol starts with the `qwen-1` handshake. Each event
contains its tag, recording ID, and payload. A recording reset carries a
length-prefixed UTF-8 prompt with spelling hints from the vocabulary terms and
replacement targets, one bulleted hint per line under a header; a
comma-separated list made the model recite it when speech began with the first
hint, and English sentences made it translate German speech. Audio is
acknowledged as soon as it is appended to the worker's live buffer; a stream
thread transcribes it step by step. After each step the worker sends the whole
current hypothesis, committed text plus the unfixed tail, as a `P` event,
which the adapter emits as a revisable snapshot. Flush sends the final
transcript as an `F` event before `D`, emitted as the final snapshot. A failed
stream is reported as an error event at the next audio packet, which fails the
recording. EOF, truncated packets, invalid IDs, and native errors fail the
recording. The native process is owned by the daemon, never shared with
unrelated clients.

## Install layout

Every packaging method builds the same three parts: the Python package from
`pyproject.toml` with `python -m build`, the worker with CMake from
`native/qwen`, and the overlay with Cargo from `native/overlay`.

`native/llama.cpp/source.json` pins llama.cpp: the archive URL, its commit,
the archive's SHA-256, and the patches to apply, in order, from
`native/llama.cpp/patches/`. CMake downloads the archive, checks its hash, and
applies the patches. Nix reads the same file, fetches the archive with the same
hash, and passes it to CMake as `LLAMA_CPP_ARCHIVE`, so the hash and patches
have one source. `LLAMA_CPP_SOURCE_DIR` builds an existing llama.cpp tree
instead, without the patches. To move the pin, change `rev`, `url`, and
`sha256` together and check that the patches still apply.

`cmake --install BUILD --component worker` puts the worker, `libllama`,
`libmtmd`, `libggml`, `libggml-base`, and the ggml backend modules in
`<prefix>/lib/voxmasq`, set by `VOXMASQ_PRIVATE_DIR`. Nothing goes to the shared
library directory, so a distribution's llama.cpp package cannot clash with
them. Every file has the RUNPATH `$ORIGIN` and no build path, so the directory
works from any prefix and after moving it. The Nix runtime uses the same
layout and adds `bin/qwen-live-worker` as a link.

The overlay is one Rust binary. `native/overlay/Cargo.lock` pins every crate,
so `cargo build --release --locked` builds the same program everywhere, and a
packager who runs `cargo fetch --locked` first can build with `--offline`.
The binary goes to `<prefix>/lib/voxmasq/voxmasq-overlay`, beside the worker,
as it is a helper the daemon starts and not a command for users. Its font goes
beside it as `InterVariable.ttf`, with `LICENSE.Inter.txt`, or comes from the
system's Inter package through fontconfig, see [overlay](#overlay). The Nix
overlay package uses the same layout and adds `bin/voxmasq-overlay` as a link.

| Packaging | The overlay's runtime needs |
| --- | --- |
| Nix | Nothing outside the package: Inter's file is installed beside the binary, and fontconfig's path is compiled in |
| Arch Linux, AUR | `glibc` and `fontconfig`, with `inter-font` optional. Without it, the overlay uses fontconfig's default sans-serif font, so another font must be installed. Linking Inter as `/usr/lib/voxmasq/InterVariable.ttf` skips fontconfig until a draft has a character Inter lacks |
| AppImage | Nothing outside the AppImage: the bundled C library and loader, Inter's file and license beside the binary, and the bundled fontconfig for characters Inter lacks, which reads the host's `/etc/fonts` and finds the host's fonts |

The overlay needs no `libwayland-client`, `libxkbcommon`, or GPU library.

Voxmasq finds its parts in this order:

| Part | Lookup |
| --- | --- |
| Qwen worker | `VOXMASQ_QWEN_WORKER`, then `lib/voxmasq/qwen-live-worker` under the Python package's prefix, `sys.prefix`, the user base `~/.local`, `/usr/local`, and `/usr`, then `PATH` |
| Default backend | `VOXMASQ_DEFAULT_BACKEND`, then `qwen-local` when the worker is found, else `voxtral-api` |
| Qwen models | `VOXMASQ_QWEN_MODELS`, then `$XDG_DATA_HOME/voxmasq/models`, `~/.local/share/voxmasq/models` by default |
| Overlay | `VOXMASQ_OVERLAY`, then `lib/voxmasq/voxmasq-overlay` under the same prefixes as the worker, then `PATH` |
| Settings app | `VOXMASQ_GUI`, an executable, else `python -m voxmasq.gui` with the CLI's interpreter |
| `pw-record`, `pw-dump`, `wl-copy`, `notify-send` | The program in `VOXMASQ_TOOLS_DIR`, where an installation bundles them, else `PATH` |
| `voxmasq` itself, for the service and the Keymasq superkey | `VOXMASQ_EXECUTABLE`, then the script that started the command unless it is in the Nix store, then `voxmasq` on `PATH` |

The Python package's prefix is the directory above `lib/pythonX.Y/site-packages`,
so a wheel and a worker installed with the same prefix, such as `/usr`, a venv,
or `~/.local`, find each other. The default backend depends on the worker only,
not on installed models, which the user can add later.

The AUR packages in `packaging/aur/` install this layout into `/usr`: the
wheel into the system's Python, the worker and the overlay into
`/usr/lib/voxmasq`, and the unit as `/usr/lib/systemd/user/voxmasq.service`.
`voxmasq` builds all three from the tag's source, and `voxmasq-bin` installs
the release's wheel and the native tarball made from that build, see
[AUR packages](../packaging/aur/README.md).

The Nix wrapper defaults `VOXMASQ_QWEN_WORKER` and `VOXMASQ_OVERLAY` to store
paths, which the environment can override, keeps the API package on `voxtral-api` by default, adds Mesa's drivers through
`VK_ADD_DRIVER_FILES`, and puts PipeWire's tools, `notify-send`, and `wl-copy`
on `PATH`. Other packages depend on those tools instead.

The AppImage bundles Python, GTK, libadwaita, the worker, the overlay, and
those tools, and runs each on its own loader and libc. Its launcher points
`VOXMASQ_QWEN_WORKER`, `VOXMASQ_OVERLAY`, `VOXMASQ_GUI`, and
`VOXMASQ_TOOLS_DIR` into the runtime, and `VOXMASQ_EXECUTABLE` at the installed
`~/.local/bin/voxmasq` wrapper, so the service and the superkeys never name a
path inside it. `VOXMASQ_LAUNCHER` tells the settings app the command that
installs and updates it (`voxmasq/appimage.py`). Its Python and GTK need
variables such as `PYTHONHOME` and `GI_TYPELIB_PATH` that would break programs
from the host, so Voxmasq starts every program with
`voxmasq.process.host_environment()`, which removes what points into the
runtime. See [packaging/appimage](../packaging/appimage/README.md) for its
build, install layout, and updates.

## Hosted inference

Hosted adapters share WebSocket lifecycle, credential validation, PCM16 conversion,
and capture buffering. Their authentication, audio messages, and transcript
protocols remain separate.

Mistral uses a bearer HTTP header, JSON/base64 audio at 16 kHz, and incremental
text deltas. It requests a 480 ms target delay and sends the vocabulary hints as
`context_bias` in the same `session.update`, which Mistral fixes once audio
starts. Finish sends flush/end in order and ignores the duplicate final
transcript.

Muse uses `wss://api.meta.ai/v1/asr/realtime`, authenticates in its first JSON
message, and sends binary PCM16 audio. It selects `muse-voice-transcribe-1.0`
in push-to-talk mode with cumulative partial transcripts. Capture defaults to
24 kHz with 80 ms chunks; 16 kHz and 160 ms chunks are also configurable.
Complete transcript versions carry revisions to the draft.
Finish sends `endStream` and waits for the final transcript.

Inworld uses `inworld/inworld-stt-1` with Basic authentication and JSON/base64
PCM16 at 16 kHz. Chunk size defaults to 80 ms and also accepts 160 ms. It uses
automatic turn detection. Vocabulary terms, then replacement targets, are sent
as `prompts` in `transcribeConfig`, skipping characters Inworld rejects and
capped at 100. Finalized segments become the prefix for later partials,
within the same 60-second recording. Stop sends only `closeStream`, which
finalizes pending audio; an `endTurn` before it would finalize an empty turn
that Inworld may fill with invented text or the prompts. It then waits for the
final transcript and stream usage/completion event.
The client does not force fixed-duration transcript splits.

Vercel AI Gateway uses the AI SDK's experimental transcription-stream envelope
at `wss://ai-gateway.vercel.sh/v4/ai/transcription-model?ai-model-id=MODEL`.
The key goes in the `ai-gateway-auth.KEY` subprotocol and the bearer header,
as the SDK sends both. The first frame is `transcription-stream.start` with
the PCM rate, 16 kHz by default or 24 kHz; audio follows in binary frames of
at most 8 KiB, and stop sends `transcription-stream.audio-done`. Rejected
upgrades and `error` parts are reported by their error type only. Server parts
build the draft independently of the model: final segments are joined with a
space, deltas append to the current segment, and partial text is its
provisional tail; when a delta confirms the start of the partial text, that
part moves to the deltas without changing the draft. A partial that a delta
does not extend is dropped. Leading whitespace is removed. The `finish` part
is the final snapshot; a close without it is an error. Unknown parts are
ignored. The gateway leaves TCP open after its closing handshake, so this
adapter waits at most 0.2 seconds for the close. `check()` looks the model up
in the public catalog for configuration and `doctor`, without opening a
session.

OpenAI uses `wss://api.openai.com/v1/realtime?intent=transcription` with a
bearer header. After `session.created` it sends one `session.update` for a
`transcription` session: 24 kHz `audio/pcm`, model `gpt-live-transcribe`, the
vocabulary hints as `keywords`, and `turn_detection: null`. It waits for
`session.updated`, so a rejected session fails the start. Audio goes as
base64 PCM16 in `input_audio_buffer.append` events. Transcript deltas, which
arrive while audio streams, build the draft without leading whitespace. Stop
sends one `input_audio_buffer.commit` and waits for the `completed`
transcript, the final snapshot. A recording under 100 ms finishes empty
without a commit, which OpenAI would reject. A rejected upgrade, `error`, and
`failed` events are reported by HTTP status or error code only. OpenAI takes
about two seconds to finish its closing handshake, so the adapter waits at
most 0.2 seconds for the close.

`qwen-local`, Muse, Inworld, Vercel, and OpenAI send `Transcript(text, final)` snapshots. Recording recomputes
vocabulary replacements from each snapshot and replaces the draft with the
result. With correction on, revisions only update the draft and the overlay;
nothing is typed or erased in the focused application.

With live typing, output compares the current target with its last completed
version, then sends one ordered `type_text` macro with Backspaces and the
escaped replacement suffix. Repeat controls are split at 100 presses. Updates
arriving during playback coalesce; failed or uncertain playback is never
retried. The target is bounded to 16,384 characters. Character metrics describe
the resulting transcript, not all characters retyped. Stdout emits only the
final snapshot, without terminal editing escape sequences. The training sink
replaces its in-memory transcript on each revision.

All hosted adapters validate credentials without opening a connection. Each recording
starts capture alongside connection setup, then sends the buffered opening audio
as soon as the session is ready. Idle mode has no connection and sends no silence.
These adapters start no local inference worker and never fall back to another
backend.

## States and limits

States are `starting`, `idle`, `connecting`, `recording`, `flushing`, `correcting`,
`draining`, `switching`, and `error`. Capture readiness changes the state to recording, even if backend setup is
still running. Stop while connecting cancels startup before capture is ready. Stop during capture closes it, flushes
recognition, and drains output. With correction on, `correcting` runs between
`flushing` and `draining`, and the final text is delivered while `draining`.
With live typing, `draining` waits for typed output to finish. Repeated starts/stops are idempotent where
applicable; starts while finishing fail as busy. Toggle while finishing, which
covers `flushing`, `correcting`, and `draining`, is a no-op.

Live capture normally buffers about five seconds of audio. An unprepared local
backend with `capture_during_prepare`, or an API with `capture_during_begin`,
starts capture alongside setup and buffers up to the 60-second recording limit.
This takes about 3.7 MiB at 16 kHz or 5.5 MiB at 24 kHz. Stop closes capture and
later transcribes the buffered audio once setup completes. Cancellation discards
it and closes capture and the connection or worker. Audio remains in RAM only.
Overflow fails explicitly. Sample replay uses backpressure at the same queue.
Local packets are acknowledged after processing; API socket writes use transport
backpressure.
With correction on, output sends at most one request per recording, and none
in clipboard mode. Live output
buffering is capped at 16,384 pending characters. Ordered Keymasq playback has
no artificial duration deadline, but the pending-text bound still applies.

Local finalization has a 30-second deadline; API finalization has 60 seconds.
Control-client waiting is independent and does not cancel a recording on timeout.
A failure closes capture and cancels owned pending output without replaying text.
A correction failure is not a recording failure; the draft is delivered instead.
The daemon remains available for status and recovery. An unusable local backend
requires selecting a backend again; ordinary cancellation allows the next start.

All descriptors limit recording to 60 seconds. The limit performs a
normal stop/flush. Inworld can finalize speech segments during capture through
its automatic turn detection. The local worker's context slides, but longer
local recordings are not validated and not enabled by configuration.

## Control protocol

The daemon listens on `$XDG_RUNTIME_DIR/voxmasq/control.sock`. The directory
is created with mode 0700 and the socket with mode 0600, so only the user's
own processes connect. A client sends one JSON object on one line. Most
commands get one response line, and the daemon closes the connection.
`subscribe` and `training` keep it open and stream events, one JSON object per
line. `voxmasq/client.py` implements the client side in plain asyncio and is
what the CLI uses.

### Versioning

`PROTOCOL` in `client.py` is the protocol version, currently 1. It is raised
whenever a request, response, or event changes shape. Every request from
`client.py` carries `"protocol": 1`. The daemon refuses a request that names
another version with code `protocol`, and accepts a request without one, as a
shell script might send. The version is checked once per connection, so
commands sent later on a stream need none. Every response, the `subscribed` reply, and
training's `session` event carry the daemon's `protocol`. A client treats a
missing or different value as a mismatch, so a settings app from another
install says so instead of misreading the daemon. `version` in status is the
daemon's package version, for display only.

### Errors and timeouts

A refused or failed command answers
`{"status": "error", "code": CODE, "message": TEXT, "protocol": 1}`:

| Code | Meaning |
| --- | --- |
| `invalid` | The request is malformed, or a value in it is not accepted, such as an unknown instruction |
| `busy` | A dictation, training session, backend switch, or other text correction is running |
| `backend` | The backend is in its error state, and selecting it again recovers it |
| `config_path` | The request names another configuration file than the daemon's |
| `capture_taken` | Another client captures dictations already |
| `protocol` | The request names another protocol version |
| `timeout` | Waiting ended before the operation did, which may still complete |
| `failed` | Anything else, with the message saying what |

A `wait` that runs out answers `"status": "timeout"` with code `timeout`. The
daemon waits at most 5 seconds for the request line and for each response
write. `wait` takes `timeout` seconds, 30 by default and at most 3,600, and
never cancels the recording. `client.py` gives up connecting after 2 seconds
and waits for a response 5 seconds longer than the daemon's own limit, at
least 95 seconds, or an hour and 10 seconds for `correct`. Requests are
limited to 256 KiB, response and event lines to 1 MiB on the client.

`client.py` raises `NotRunning` when no daemon listens, `ProtocolMismatch` for
another version, `WaitTimeout` for a wait that ran out, and `Error` with the
daemon's `code` for everything else. `NotRunning` and `ProtocolMismatch` are
`Error`s too, with codes `not_running` and `protocol`.

### Commands

| Command | Fields | Response |
| --- | --- | --- |
| `status` | | The status object |
| `health` | | The status object with `correction`, `keymasq`, `superkey`, `config_path`, and the Qwen models in `backend` |
| `start` | `with`, `correction`, `wait`, `timeout` | The status object once accepted, or with `wait` once capture is ready |
| `stop`, `cancel` | `wait`, `timeout` | The status object, with `wait` once the dictation ended |
| `toggle` | `with`, `correction` | As `start` or `stop` |
| `shutdown` | | The status object, then the daemon exits |
| `correct` | `text`, `with`, `config_path` | The correction result |
| `backend` | `backend`, `config_path` | Selects and reloads a backend, then the status object |
| `configure` | `config`, `config_path`, `backend_name`, `restart` | Applies and saves a configuration, then the status object |
| `subscribe` | `capture` | The `subscribed` event, then the event stream |
| `training` | `config_path` | The private training session, see [vocabulary and training](#vocabulary-and-training) |

`with` is a list of instruction names, each optionally with slot values as
`NAME:SLOT=VALUE`, as `voxmasq start --with` takes them. `correction` is
`true` or `false` and overrides the correction pass for one dictation.

The status object:

```json
{
  "status": "ok", "protocol": 1, "version": "0.1.0",
  "state": "idle", "error": null, "output": "keymasq", "training": false,
  "backend": {"name": "qwen-local", "status": "unloaded", "ready": false, "error": null},
  "recording_id": null, "last_result": null, "capture": false,
  "reload": {"ok": true, "file": null, "error": null, "changed": [], "at": 1795000000.0}
}
```

`backend.status` is `ready`, `loading` while the daemon starts, switches, or
a dictation loads the model, `unloaded` until the first dictation loads a
local model or after the idle timeout, or `error` with `backend.error`. The
top-level `error` is the last dictation's or backend's error. `last_result`
holds the last dictation's metrics without its text. `capture` says whether a
client captures dictations. `reload` is the last time the configuration
folder was read: `ok`, or the `file` that failed, `config.toml`,
`instructions.toml`, or `vocabulary.toml`, with the `error`, `changed`, which
lists `settings` or `instructions` when they changed, and `at` in seconds
since the epoch, null before the first read.

`health` adds the checks `doctor` runs too:

```json
{
  "backend": {"name": "qwen-local", "status": "ready", "ready": true, "error": null,
              "model_installed": true,
              "models": [{"name": "1.7b", "label": "Qwen3-ASR 1.7B", "size": 2810000000,
                          "installed": true, "downloaded": 2810000000, "in_use": true,
                          "path": "/home/user/.local/share/voxmasq/models/1.7b"}]},
  "correction": {"enabled": true, "engine": "pi", "model": "openai-codex/gpt-6.1-terra",
                 "command": "pi", "found": true, "path": "/usr/bin/pi", "error": null,
                 "engines": {"pi": {"command": "pi", "found": true, "path": "/usr/bin/pi"},
                             "claude": {"command": "claude", "found": false, "path": null},
                             "codex": {"command": "codex", "found": true,
                                       "path": "/usr/bin/codex"}}},
  "keymasq": {"needed": true, "socket": "/run/user/1000/keymasq/session.sock",
              "reachable": true, "connected": true, "version": null, "error": null},
  "superkey": {"path": "/home/user/.config/keymasq/superkeys/voxmasq.toml", "installed": true},
  "config_path": "/home/user/.config/voxmasq/config.toml"
}
```

`backend.models` lists every Qwen model as `voxmasq model list --json` does:
whether it is `installed`, the bytes `downloaded` of a partial download, and
whether the settings may load it (`in_use`). `backend.model_installed` says
whether `qwen-local` has a model it may load, and is null for a hosted
backend. Downloads themselves run in the settings app through
`voxmasq/models.py`, not over the socket. `correction` describes the configured engine
also while the pass is off, with `found` telling whether its command is on the
daemon's `PATH`, and `engines` says the same of each engine, the one in use by
its configured `command`. `keymasq` asks the Keymasq session for its status, within 2
seconds, and reads only whether keymasqd is connected and its `version` when
Keymasq reports one. `needed` is false when delivery does not use Keymasq,
with stdout output or clipboard-only insertion. `superkey` reports whether the
push-to-talk superkey file exists. `display` is the Wayland display the daemon's
clipboard and overlay use, whether its socket exists (`connected`), the
`error` with what to do when it does not, and whether the configuration
`needed` it, for the overlay or the clipboard after correction. `voxmasq push-to-talk show` and the settings
app read Keymasq's profiles directly to inspect which inputs are bound to it.

### Text correction

`correct` runs the correction pass with instruction matching on `text`, at
most 16,384 characters, as if it were the draft of a dictation that just
stopped, with the instructions in `with` chosen. Vocabulary replacements apply
first. It runs the configured engine even while the correction pass is off,
so the engine can be checked before turning it on, and it delivers nothing.
The engine's provider receives the text. The daemon refuses it with `busy`
during a dictation, training, a backend switch, or another text correction. A
dictation started while it runs is not delayed, and the two run side by side.
A Codex correction uses the daemon's running app server, as a dictation
would. While it runs, saved settings wait to apply until it finishes, and
`backend` or `configure` is refused with `busy`, so a changed engine cannot
stop the app server it uses. pi and Claude Code start a session for the request, as every dictation
does, and read the provider's cached prompt while it is warm. The daemon
bounds the request at twice the correction's `timeout_seconds` plus 10
seconds.

```json
{
  "status": "ok", "protocol": 1,
  "text": "Ich bin um fünf da.", "draft": "translate to German I'll be there at five",
  "instructions": [{"name": "translate", "source": "spoken",
                    "phrase": "translate to German", "slots": {"language": "German"}}],
  "delivery": {"output": "keymasq", "mode": "paste", "copy": true, "keymasq": true,
               "before": "", "after": "", "paste_shortcut": "shift+insert"},
  "discarded": false, "engine": "pi", "model": "openai-codex/gpt-6.1-terra",
  "warm_seconds": 1.2, "metrics": {"correction_seconds": 0.9, "correction_chunks": 1},
  "error": null
}
```

`instructions` lists the instructions that applied, in the order they act:
`source` is `always`, `chosen` with the slot values given, or `spoken` with
the `phrase` as it reads in the text and the words said for its slots.
`delivery` is what delivery would do: `mode` is `paste`, `type`, `clipboard`,
`controls` for instruction keys without text, `stdout`, or `none`, `copy`
whether the text goes to the clipboard, `keymasq` whether a Keymasq request is
sent, and `before` and `after` the instructions' controls that request plays,
empty for clipboard-only delivery. `error` is the
correction error, as `correction_error` in a dictation's metrics, and null on
success. `metrics` are the correction metrics of a dictation.

### Events

`subscribe` answers with the status object as `"event": "subscribed"`, then
streams events:

| Event | Fields |
| --- | --- |
| `state` | `state`, `recording_id`, `training`, `captured`, `error` |
| `draft` | `recording_id`, `captured`, `text`: the whole current draft |
| `result` | `recording_id`, `status`, `error`, `captured`, `text`, `draft`, `instructions`, `delivery`, `metrics` |
| `backend` | The status object's `backend`, when it changes |
| `reload` | The status object's `reload`, after each read of the configuration folder |
| `models` | `installed`, the names of the installed Qwen models, when a download or removal changed them |
| `capture` | `armed`, when any client arms or disarms capture, and in reply to this client's own requests |
| `error` | `code`, `message`, in reply to a refused request on the stream |
| `closed` | `reason`, `shutdown` or `dropped`, and `message`, the last line before the daemon closes the stream |

A `result` follows every dictation, also a cancelled or failed one. `status`
is `completed`, `cancelled`, or `failed` with `error`. `text` is the final
text with instructions removed, `draft` the draft it came from, and
`instructions` as for `correct`. Both are null when the dictation ended
before recognition finished. `delivery` adds `captured` and `delivered`,
whether text or controls went out, which is false when the plan sends
nothing, as after a discard. A dictation typed live, with correction off, has
`"live": true` there, and its `text` is what was typed. `metrics` are the
metrics of `last_result`. Training sends `state` events but never its text.

Draft and result text go to every subscriber, since only the user's own
processes can connect, the same trust as the clipboard. A captured
dictation's drafts and full result go only to the capturing client, and other
subscribers get a `result` with only its `recording_id`, `status`, `error`,
and `captured`, so a client knows its own captured result by its `text`
field.

Publishing never waits for a subscriber. Each has a queue of 256 events, in
which a new draft replaces a queued draft of the same dictation. A subscriber
whose queue fills, or whose socket accepts no write for 5 seconds, is
dropped: its connection is closed and nothing waits for it, so a stalled
client never delays recording, correction, or delivery. On shutdown each
subscriber gets `closed` with reason `shutdown`. Disconnecting ends the
subscription and any capture it holds.

### Capture

Capture lets the settings app try dictation without delivering it. A
subscriber arms capture with `"capture": true` in `subscribe`, or later by
sending `{"command": "capture"}` on the stream, and disarms it with
`{"command": "release"}`. Each answers with a `capture` event, or an `error`
event with code `capture_taken` when another client holds it. In `subscribe`
itself a taken capture is an error response, and the stream does not open.
Only one client captures at a time.

While capture is armed, every dictation that starts, by `voxmasq start`, the
push-to-talk superkey, or `toggle`, runs the whole pipeline: the overlay,
vocabulary, correction, and instructions. Its final text goes to the capturing
client in the `result` event and nowhere else: nothing is printed, copied, or
sent to Keymasq. The overlay ends with Captured. Instructions that only act on
delivery, such as send, type, copy, or a discard, are reported in
`instructions` and `delivery` as what would have happened, and not carried out.
A discard reports `discarded` in the metrics and an empty text. A prompt, such
as translate, changes the text as usual, because that is the correction pass.
With correction off, the text is collected instead of typed live.

Capture applies to dictations that start while it is armed, and stays with a
dictation once it started. A dictation already running when capture is armed
is delivered as usual. One that started captured is never delivered, also
when its client disconnects or disarms before it ends. Its drafts and text
then go to no one, and every subscriber gets the summary `result`. Capture ends when the client disarms it or its connection closes,
including when the daemon drops it as a stalled subscriber.

## Configuration ownership

Only explicit Voxmasq configuration commands and the settings app write its
TOML/credential files.
Changes persist and apply to the running idle daemon. Configuration is
strictly validated. `config.toml` and `vocabulary.toml` are written through
tomlkit: the file is parsed, only the keys that differ are set or removed, and
the result is written back, so comments, order, and layout survive. A new key
goes after its table's last value and the comments right below it, and a new
table after its siblings, both before the blank line and comments that lead
into the next table. Top-level settings at their default and empty tables are
not written. A file that tomlkit cannot parse is left unchanged and the
command fails.

Instructions are tables in `instructions.toml` next to `config.toml`, one
`[NAME]` each. An instruction wraps the text with `before`, `after`, and the
insert settings, changes it with a `prompt`, or does both. The one file write
outside configuration commands seeds that file: when it does not exist,
reading the configuration writes the shipped instructions from
`voxmasq/defaults/`, each with the comment above its values, to a hidden file
and links it into place, so it never appears half written and an existing
file is never replaced. The file is private, not read-only like the Nix
store. If it cannot be created, the shipped instructions apply directly.
`voxmasq instructions restore` edits the file through tomlkit: a named table
is replaced where it stands, keeping the comments that lead into the next
table, and missing ones are appended. It writes nothing when the result would
be invalid or the file is not valid TOML.

The daemon watches the configuration folder and its parent through inotify,
so the folder can be created, removed, or replaced by a symlink, and a
removed `instructions.toml` is seeded again. Once events on a visible `.toml`
file settle for 0.1 seconds, it reads `config.toml` and `instructions.toml`
under the daemon lock. `vocabulary.toml` changes nothing there, since each
recording reads it. Instructions replace those in its configuration object at
once, so a running recording keeps the ones it started with. Changed settings
wait until no recording, training, or backend switch is running and are then
applied like a configuration command, without saving. The backend is closed
and created again only when its name or options changed or it had failed, so
another correction model or microphone keeps a loaded local model. The same
holds for configuration commands, except that `backend set` and `setup` ask
for the backend to be loaded again. The
daemon's own saves are recognized as holding the configuration in use and
change nothing. An invalid file keeps what was in use. A notification reports
a change or a failure. Everything is also read once when the watches are in
place, without a notification, to catch edits made while the daemon
started. If watching fails, for example at the inotify watch limit, a
notification says so and dictation continues without reloading.
Keymasq configuration and lifecycle are entirely user-owned.

## Correction pass

`[correction]` selects an engine, `pi` by default, `claude`, or `codex`. None is
packaged; the configured `command`, by default the engine name, must be on the
daemon's `PATH` and already logged in. Recording starts one session per
recording, in parallel with capture:

- pi: `pi --mode rpc --no-session --session-id voxmasq-correction --no-tools ...`
  with the configured model and thinking level. pi keys the provider's prompt
  cache by session ID, so the fixed ID lets every recording reuse the cached
  prompt; `--no-session` still keeps no history on disk. With `speed = "fast"`
  or `"ultrafast"` it loads `pi_fast.ts`, which adds the tier from
  `VOXMASQ_SERVICE_TIER`, `priority` or `ultrafast`, to requests for
  pi's `openai` and `openai-codex` providers. Other providers, such as
  Anthropic, reject that value, so their requests pass unchanged.
- Claude Code: `claude -p --input-format stream-json --output-format stream-json`
  with no tools, no session persistence, and the configured model and effort.
- Codex: an ephemeral thread on `codex app-server`, which speaks JSON-RPC over
  stdio. The system prompt replaces Codex's base instructions, and each turn
  sets the configured reasoning effort. Unlike the other engines, the process
  outlives the recording; see below.

All receive a system prompt that starts with fixed text: the rules, common
developer terms, and example patches. It is over 1024 tokens, the minimum
providers cache, and ends with the parts users change: known terms, which are
vocabulary replacement targets and terms, and the instructions. A
short warm-up turn follows, so process startup, login, and connection setup
overlap speaking. While the provider's cache is warm, for a few minutes after
a request, both turns read the fixed prefix from it. The process runs in a new
session with `XDG_RUNTIME_DIR` as its working directory and stderr discarded.

Only text is sent. Each request holds one draft chunk in `<draft></draft>`; the
model replies with `old -> new` lines inside `<patch></patch>`. An edit applies
only when its old text occurs exactly once in the chunk. Other edits are skipped
and counted. A reply without a patch, or one that leaves the chunk under half
or over 1.6 times its length, is rejected.

Chunks are cut while recording, for every backend. Recording passes the
corrector each draft version and each audio chunk with the seconds of audio
sent so far, so pauses count. A sentence end, `.`, `?`, `!`, or `…` followed by
whitespace or the end of the draft, is stable once the draft up to it has stood
unchanged for 2.5 seconds of audio. In live MAI-Transcribe-2 traces no text
older than 2.1 seconds was revised. Whenever the session has no turn running,
the stable text up to its last sentence end becomes the next chunk, so chunks
grow when the model is slower than speech, and at most one turn is running at
stop. At stop the remainder follows as the last chunk, so long dictations wait
about as long as short ones.

Revisable backends can still change text that was cut: qwen-local keeps its
last five tokens open, so a full stop at the end of a paused draft can change
when speech resumes, and Muse and Inworld are unmeasured. A revision drops the
chunk it changed and the later ones, and the text is cut again from there.
Text appended right after a chunk's mark, as when `3.` becomes `3.14`, counts
as a revision of that chunk. The final draft is checked the same way. A chunk
dropped while the session is still starting is never sent. A turn already sent finishes first, its reply is
ignored, and its draft stays in the conversation as context.
Corrected chunks replace their text in the final draft; the whitespace between
chunks stays.

With instructions that have phrases, the system prompt also lists each
one's name, edge, and phrases. After the patch,
every reply lists the instructions it heard as `name: phrase` lines inside
`<instructions></instructions>`. Start instructions are taken from the first
chunk's reply and end instructions from the last chunk's. Voxmasq removes a
reported phrase only when its words, ignoring case and punctuation, sit at that
edge of the corrected text, in spoken order. A reply without a usable list, a
failed chunk, or a phrase that does not match falls back to exact matching of
the configured phrases at that edge, longest phrase first. The model can only
choose configured instructions; their controls come from the configuration,
and the dictated text stays escaped or pasted. A `{word}` in the phrase of an
instruction with a `prompt` matches any one word in exact matching. Without a
prompt it is a literal word.

An instruction with a `prompt` changes the text. The model's prompt and
`correction.py` call it a modifier. Modifiers follow the other instructions
in the system prompt, each with its phrases, whether it always applies, and
its prompt, which overrides the fixed rules. They are start phrases: the
model lists them in the same instruction list, and they are removed from the
text like start instructions. A modifier applies to a chunk when it always
applies or the first chunk's reply listed it. The first chunk's own reply
counts for that chunk. Later chunks name the first chunk's modifiers as
`name: phrase` lines in `<modifiers></modifiers>` before the draft, rather
than relying on the model to remember them. While one applies, the model may
reply with the whole changed chunk in `<text></text>` instead of a patch,
keeping instruction phrases at the edges. Such a reply is accepted only while
a modifier applies, and only when its UTF-8 length is a quarter to four times
the chunk's. Otherwise it is rejected like a reply without a patch. While a
spoken or chosen modifier applies, a patch is rejected too, since the prompt
needs the whole text. With only always-on modifiers a patch is accepted. A
modifier with `stream = false` stops early cuts, from the start when it
always applies, or once the first chunk's reply lists it. In that case the
chunks already sent are dropped at stop, and the whole draft goes as one
chunk in `<draft complete></draft>`. Start instructions heard before are kept
if its reply leaves them out of its list. The text is delivered to the
clipboard only when a spoken modifier may have missed part of it: correction
failed in any chunk after the model reported one or exact matching found
one, or exact matching found one the model never reported, which it therefore
never applied. Always-on modifiers never cause this. It counts as a
correction error, so results report `correction_error` and `voxmasq correct`
exits with status 1. The same instruction's `before`, `after`, and insert
settings act on delivery like any other's.

### Codex app server

The daemon starts one `codex app-server` when it starts or its configuration
selects Codex, and stops it on shutdown or when another engine is selected.
`voxmasq correct` starts and stops its own. Each recording opens a thread with
`thread/start` (`ephemeral`, sandbox `read-only`, approval `never`), sends its
turns with `turn/start`, and takes the last `agentMessage` item before
`turn/completed`. Closing the session interrupts a running turn and
unsubscribes. Requests from the server, such as approvals or questions, are
answered with an error. After 100 threads the server is restarted between
recordings, since each finished thread leaves a few megabytes behind. If it
exits, the next recording starts a new one.

Codex reads its home's global `AGENTS.md`, hooks, and configuration with no
setting to skip them, so the server runs with `CODEX_HOME` set to
`codex-home` in Voxmasq's runtime directory, which holds only a symlink to the
user's `auth.json`. Codex rewrites that file in place, so token refreshes reach
the user's login. A login kept in the keyring or encrypted storage is keyed by
the home's path, so without an `auth.json` the server uses the user's home, and
its global `AGENTS.md` still applies. Either way the server starts with `-c`
overrides that turn off hooks, the `notify` command, plugins, apps, skills
instructions, memories, the shell and other agent features, web search,
project `AGENTS.md` files, the permission and environment context, and each MCP
server named in the home's `config.toml`. Feature names go through `-c features.NAME=false`,
which Codex accepts with a warning when a name is unknown. The model catalog,
not the configuration, gives current models multi-agent and code-mode tools,
so Voxmasq copies the model's entry from `$CODEX_HOME/models_cache.json` without
them into `codex-models.json` in its runtime directory and passes it as
`model_catalog_json`. This cut GPT-6.1 Sol requests from about 5,600 to 1,900
input tokens. Without a cached entry, or if Codex rejects the copy, the server
runs with its own catalog.

`speed` chooses the service tier. Codex silently runs a tier the account does
not have at standard speed, so after `initialize` Voxmasq reads the model's
`serviceTiers` from `model/list` and requests the first it offers: for
`ultrafast` the `ultrafast` tier, else `priority`; for `fast`, `priority`; for
`standard`, `default`, which also overrides a `service_tier` in the user's
Codex configuration. The tier `thread/start` reports is the result's
`correction_tier`.

Output combines the instructions: every `before` in spoken order, the pasted or
typed text, then every `after`, in one tracked, ordered request. After a paste
shortcut it waits `paste_settle_ms` before `after` controls, since applications
read pasted text asynchronously. The last
instruction that sets `paste_shortcut` or `paste_settle_ms` overrides the
`[keymasq]` value. The last
instruction that sets `insert` chooses paste, type, or clipboard; clipboard sends
nothing to Keymasq. A dictation of only instructions sends just their controls
and leaves the clipboard unchanged. Instructions with `always = true` and
those chosen at start count as said first, in that order, and one that is
also spoken applies once. A spoken instruction with `discard = true` drops
the text and every instruction, so nothing is copied or sent, and the result
metrics add `discarded`. Result metrics add `instructions`, the names of the
spoken instructions in spoken order, and `insert`, the mode used for nonempty
text.

Stop enters `correcting` and waits up to `timeout_seconds` for all chunks.
On timeout or error, corrected chunks are kept and the rest stay as drafted.
A rejected reply keeps only its own chunk as drafted; a failed session keeps
every chunk it has not answered. Result metrics include `correction_seconds`,
`correction_chunks`, `correction_early_chunks` (cut while recording),
`correction_discarded_chunks` (dropped by revisions), `correction_edits`,
`correction_skipped_edits`, `correction_rewritten_chunks` (whole-text replies
under a prompt), `correction_tier` (Codex), and `correction_error`. The session is closed
after every recording, including cancellation. Training and empty recordings
skip correction.

With `enabled = false`, no session starts, the `correcting` state is skipped,
and output switches to live typing.

## Settings app

`voxmasq gui` replaces itself with the settings app, `python -m voxmasq.gui`
or the `VOXMASQ_GUI` program, passing on the `voxmasq` it found as
`VOXMASQ_EXECUTABLE` so the app installs the service and the superkey for it.
The Nix packages run it as `voxmasq-gui`, a Python with PyGObject wrapped with
GTK's environment, as the overlay is. The wheel installs the desktop entry,
the icons, and the AppStream file under its prefix's `share`, and the package
carries the stylesheet and icons it loads itself.

It is an `Adw.Application` with the ID `tools.keymasq.Voxmasq`, so GApplication
keeps one instance and a second start presents its window. PyGObject's
`GLibEventLoopPolicy` makes GTK's main loop asyncio's loop, so signal handlers
start tasks and the app uses `client.py` and `models.download_async` as the CLI
does. Nothing blocks the main loop: file reads and writes run in threads, and
`systemctl` and `pw-dump` as subprocesses.

`gui/state.py` holds a `Store` that the pages read and listen to. It reads the
configuration, the service's state from `service.status()`, the push-to-talk
bindings, and the models, and the daemon's `health`, or runs the same Keymasq
and correction checks itself when no daemon answers. It keeps one `subscribe`
stream open, reconnecting every two seconds while the daemon is away, reads
everything again on `backend`, `reload`, and `models` events, and checks
Keymasq and systemd every ten seconds, which send no events. "Try it" arms
capture on that stream while it is on screen. Downloads run as tasks of the
store, so they continue while the user moves between pages and steps, and the
setup they were started for is selected when the model is installed.

The pages write the configuration through `configure.py` and `config.save`,
keys to `credentials/BACKEND` with mode 0600, and push-to-talk through
`keymasq.py`; the daemon notices the files. `firstrun.service` turns the
daemon's answer and systemd's report into one of: running, running outside
the service, running from another installation's unit, starting, stopped,
failed, missing, from another version, from another installation, or without
systemd, with the fix, if any: `install`, `start`, or `restart`. A daemon of
another protocol version is one from before an upgrade. "Try it" arms capture
only while it shows in the focused window, since capture also takes dictations
started by the push-to-talk key in other applications.

A key is checked before anything is saved: the backend opens a session as a
dictation does and closes it without audio. Providers that refuse a key at the
WebSocket upgrade or confirm the session answer at once; Inworld refuses one
with an error frame about a second later, so its check waits five seconds. The
key is written to a hidden file in `credentials/` first, `config.toml` is
saved, and only then does the file replace `credentials/BACKEND`, so a
configuration that cannot be saved leaves the key in use as it was. A key
file that `backend configure` staged as `BACKEND-UUID` is removed once
unused.

### Pages

Transcription shows the microphone first, with its level, then the setups on
this computer and the providers, each named by its model. Model names, consoles,
and key pages come from the backend descriptors, `model_name`, `console_url`,
and `key_url`, and links to the docs from `doclinks.py`, which builds each from
one base URL. The level comes from `audio.levels`, a `pw-record` stream of 50 ms
frames at 16 kHz, each turned into its peak on a scale from -50 dB to full scale.
PipeWire mixes the stream beside any other, so it never takes the microphone
from a dictation. The page runs it only while it is mapped, the app has the
focus, and the store's `dictating` is false, which `state` events set from
`connecting` until `draining` ends, and cancels it otherwise, which ends
`pw-record`. `widgets.AppFocus` decides the focus: one of the application's
windows is active and not suspended, or the focus is in a popover of one,
since popovers are surfaces of their own on Wayland and some compositors take
the window's activation while one shows. That popover closing, as the
compositor closes a menu when another app takes the focus, is checked again.
A loss counts after 400 ms, so a brief flip neither stops nor restarts the
stream. The meter is always shown,
so the rows below never move, and rests empty and dimmed while it is stopped
and after a stream failed, until the page shows again. Vercel AI Gateway's
model picker lists the catalog's streaming models by
`vercel.streaming_models`, keeping only their ID and name. The store keeps
their names, so every page names a model other than the default the same
way. It reads the catalog once in the background when a page first asks for
such a model's name, and the pages show the ID until then or when it cannot
be read. The picker reads the catalog again when it opens, or shares a read
that runs.

Correction, Instructions, Vocabulary, and Output follow Home and Transcription.
Each page reads the store and writes through the same functions as the CLI
command its table in [the CLI docs](cli.md#settings-app) names, in a thread:
`configure.change_correction` and `change_output` for `config.toml`,
`configure.save_instruction`, `rename_instruction`, and `remove_instruction`
for `instructions.toml`, `vocabulary.update` and `set_terms` for
`vocabulary.toml`, and `keymasq.set_instruction_key` for an own key. The store
runs one write at a time and reads everything again after it. Correction's
check and the instruction test send `correct` to the daemon and, without one,
run the same correction in a thread with its own event loop. Teach a word holds
a `training` session through `client.training` while its dialog is open.

`instructions.toml` is edited one table at a time under a lock file beside it.
The instructions with the change are checked as the daemon checks the file,
then tomlkit sets or removes only the keys that differ in that table, or adds a
new table at the end. A rename changes the table's header line in place, and a
delete removes the table with the comment right above it and keeps the blank
lines and comments that lead into the next one. The text is parsed again and
must read back as exactly the instructions expected, in order, before it
replaces the file, or nothing is written. The editor passes the table as
it read it, so a table changed in the file meanwhile is not overwritten.

An own key is a superkey that runs `voxmasq start --with NAME` and
`voxmasq stop --wait`, with the slot values as `NAME:SLOT=VALUE`. Voxmasq
recognizes the superkeys that dictate with an instruction by their commands,
from any installation of `voxmasq`, and counts one as its own only while it
holds exactly what Voxmasq writes, at `superkeys/voxmasq_NAME.toml` or under
the name it kept through a rename while another profile ran it. The Voxmasq
profile binds inputs to the push-to-talk superkey and to own keys. It counts as
Voxmasq's while every mapping in it runs one of those superkeys, each from one
input, and it holds nothing else. One input runs one superkey, and a profile
left without mappings is removed. A superkey that another profile runs, in a
mapping or a combo, is never deleted, so an instruction whose key one runs is
not deleted either.

### Push-to-talk capture

A Keymasq profile binds a device's button by the id in the device's hardware
file, so the input must be pressed on a device set up in Keymasq. The session's
`capture_combo` listens on every such device at once, without grabbing devices
that Keymasq does not grab already or stopping the user's profiles, and returns
the inputs pressed once all are released. It needs the name of an existing
profile, any of the user's, which it does not change. Voxmasq asks for 5
seconds at a time and asks again, since the session waits for keymasqd no longer
than 10 seconds, and a capture left behind keeps taking presses on grabbed
devices until it ends. A capture that ran out reports only an error message,
so an error that took the whole time counts as no press. The pressed
`{hardware_id, source, evdev}` becomes the hardware file's button with that
evdev name, preferring the one on the same source interface, as Keymasq's
daemon matches events. A combination, a scroll wheel, or an input no hardware
file lists is refused.

## Overlay

`indicator.py` starts `voxmasq-overlay` when a recording starts, or when it
connects, at the path `locations.py` finds. The daemon writes JSON lines to its
stdin: state changes, microphone levels at 25 Hz, the last 4,000 characters of
the draft, and whether a local model is still loading for this recording.
Writes never block, and updates are dropped if the overlay stalls. Once the
recording has its outcome, or is cancelled, the daemon closes stdin. The
overlay then fades out the outcome, or hides at once, and exits, so nothing
runs between recordings. A new recording that starts during the fade-out
replaces the old overlay. The daemon terminates an overlay still running 5
seconds after its stdin closed, such as one stuck on a compositor that stopped
answering, and any overlay still running when the daemon stops.

The overlay is a small Rust program in `native/overlay`. It speaks Wayland
directly through smithay-client-toolkit's pure Rust client, draws each frame on
the CPU with tiny-skia into shared memory, and shapes and rasterizes text with
swash. It links only the C library, loads no GPU drivers, toolkit, or
`libwayland-client`, and uses about 4 MB of memory while visible. It draws on
the compositor's frame callbacks, at the output's integer or fractional scale,
with a 100 ms timer so fades and exits still happen when the compositor sends
no frames.

Text is drawn in Inter's variable font, which the overlay maps from the first
of these places that holds a readable font:

1. the file `VOXMASQ_OVERLAY_FONT` names, for tests and development,
2. `InterVariable.ttf` beside the program, where Nix and the AppImage install
   it with its license, and where a distribution package can link its own copy,
   or in `../lib/voxmasq` from the program, for one installed in `<prefix>/bin`,
3. the `Inter Variable` or `Inter` family through fontconfig, as a
   distribution's Inter package installs it,
4. fontconfig's default sans-serif font.

Without any of them, the overlay exits with an error and notifications take
over. fontconfig is loaded with `dlopen` as `libfontconfig.so.1`, never
linked, and only when the first two places hold no font or a draft has a
character the font lacks, such as Chinese or Japanese. Those characters are
drawn with the font fontconfig picks for them, which takes a few MB more.
Chinese and Japanese drafts are split per character, so a revision that adds
characters does not restart the ones already shown. The Nix build compiles in
its own fontconfig's path through `VOXMASQ_FONTCONFIG`, as a store library is
not on the loader's path.

Its surface is a layer surface with namespace `voxmasq`, on the overlay
layer, with keyboard mode none and an empty input region. It never takes focus
and passes clicks through. It needs a compositor with wlr-layer-shell, such as
Hyprland, Sway, niri, or KDE. GNOME does not support it. It shows a waveform
and a short ticker of the latest draft words, or Loading model while a local
model loads for the first dictation, then Correcting, then a green
Pasted, Typed (also after live typing), Copied, or Done, followed by applied
instructions such as · guild, send, or an amber notice such as Pasted
uncorrected, Typed, clipboard failed, or Copied to clipboard, and fades out.

`[overlay]` sets `enabled`, `position` (`bottom` or `top`), and `margin` in
pixels. `style` is accepted and ignored, so older files still load. Without
`WAYLAND_DISPLAY` or the program, or if it fails to start, exits with an
error, or dies from a signal Voxmasq did not send, the overlay stays off until
the daemon restarts, the overlay settings change, or the daemon finds its
display for a later recording, and notifications take over. An overlay that exits on its own before its recording ends, as when the
compositor closes its surface because its output went away, hands over to
notifications for the rest of that recording only. Overlay failures never
affect dictation. Training does not show the overlay.

## Notifications

The daemon uses `notify-send` to display recording state.
Listening begins at capture readiness; Finishing covers recognition flush,
correction, and output. Completion, cancellation, and errors replace that
notification with a brief result. While the overlay is running, it replaces
the listening, finishing, finished, and cancelled notifications; errors still
appear. The terminal demo prints states to the terminal and sends no notifications.

`[notifications] enabled = false` disables desktop notifications. Delivery is
serialized using the returned notification ID, with pending updates coalesced
when the notification service is slow. Calls have a two-second timeout and
failures do not interrupt recording. Notifications contain only fixed status
messages. Ongoing states carry a five-minute expiry so a killed daemon cannot
leave a permanent notification; other visibility details are controlled by the
desktop service.

## Vocabulary and training

Normal recordings load a vocabulary snapshot from beside the selected config,
then apply a streaming matcher to the draft before correction. Its terms and
replacement targets are the spelling hints for recognition and correction. The
matcher buffers possible phrase prefixes and flushes at normal completion. Cancellation drops
pending corrections. File reads run outside the event loop; CLI mutations use a
file lock and atomic replacement.

Training uses a private persistent control connection, the `training` command. The daemon reserves normal
recording/configuration controls for its lifetime and reuses the existing backend
and capture pipeline. A bounded in-memory output adapter collects raw recognition;
no Keymasq connection is opened and no replacements are applied. Transcript results
are returned only to the owning connection, never in status or normal logs.
Disconnect and service shutdown cancel the owned recording and release capture.
The CLI keeps marked examples in memory and saves only confirmed mapping pairs.
