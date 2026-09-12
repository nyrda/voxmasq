# Architecture

Voxmasq has a CLI and a systemd user service. The service runs `voxmasq daemon`;
both use the same Python package. Backend-specific inference lives behind a small
adapter interface. Keymasq is an optional output adapter, not a configuration
integration.

```mermaid
flowchart LR
    CLI[CLI controls] -->|private Unix socket| Controller[Daemon]
    Capture[PipeWire capture] --> Controller
    Controller --> Local[Native Voxtral worker]
    Controller --> API[Mistral realtime API]
    Controller --> Muse[Meta Muse realtime API]
    Controller --> Inworld[Inworld STT realtime API]
    Inworld --> Output
    Muse --> Output
    Local --> Output[Text output]
    API --> Output
    Output --> Keymasq[Existing Keymasq session]
    Output --> Terminal[stdout]
```

## Responsibilities

- `cli.py` parses commands and provides the interactive configuration and demo.
- `config.py` validates and atomically saves Voxmasq settings and private credentials.
- `daemon.py` owns the control socket, selected backend, and recording state.
- `recording.py` coordinates capture, backend, text output, flush, and cancellation.
- `audio.py` captures 16 or 24 kHz mono float PCM or replays a WAV with sample-count pacing.
- `backends/` contains descriptors and independently imported inference adapters.
- `vocabulary.py` handles TOML corrections and streaming phrase matching.
- `vocabulary_cli.py` provides mapping commands and the terminal trainer.
- `training.py` owns private training recordings on the daemon connection.
- `notifications.py` sends optional desktop state notifications asynchronously.
- `output.py` sends literal text to stdout or one tracked Keymasq connection.
- `native/` contains the worker and maintained patches to pinned voxtral.cpp.
- `nix/` pins the native runtime, model, and optional test sample.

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
external plugin loader. Built-in backends are `voxtral-local`, `voxtral-api`, `muse-api`, and `inworld-api`.

## Local inference

The Nix package builds pinned voxtral.cpp against its pinned ggml Vulkan backend.
The pinned Q4_K GGUF is fetched and hash-checked automatically. Model weights stay
quantized; small model tensors, activations, and caches retain their normal
floating-point formats. The worker requires a Vulkan device and has no automatic
CPU or higher-precision model fallback.

`vulkan-cache.patch` replaces CPU memory accesses against device cache storage
with backend-safe operations. `streaming.patch` adds incremental encoder and
decoder state, convolution overlap, completed-STFT-frame handling, and graph-error
checks. The encoder retains its 750-frame attention window. The live decoder has
1024 cache positions, sufficient for 60 seconds plus model padding.

Local `transcription_delay_ms` defaults to 480 and accepts multiples of 80 from
80 through 1200, plus 2400. The worker uses the selected delay for the decoder's
time embedding, live prompt length, initial audio threshold, and final padding.
Audio chunks remain independently configurable. Lower delay trades recognition
accuracy for earlier output; it does not specify recording-to-screen latency.

A `--check-vulkan` worker mode enumerates devices and exits without loading the
model; `doctor` uses it for local-backend checks. Daemon startup and backend
selection validate local dependencies without starting
a worker or allocating model VRAM. First dictation uses the same capture and reload
path as an evicted backend. The worker stays loaded between completed recordings
by default. The local
`idle_timeout_seconds` setting unloads it after an idle interval; zero disables
unloading. The timer starts when recording/output completion returns the daemon to idle. Eviction and recording start share the control lock.
An unloaded backend remains idle with `ready: false` and reloads on the next start.
Cancelling reaps the worker to isolate pending native work.
Switching to the API or shutting down reaps the worker and releases its GPU memory.

The private pipe protocol starts with a version handshake. Each event contains
its tag, recording ID, and payload. Text bytes pass through an incremental UTF-8
decoder. Audio acknowledgements report processed samples; the controller waits
for each packet's acknowledgement. EOF, truncated packets, invalid IDs, and native
errors fail the recording. The native process is owned by the daemon, never shared
with unrelated clients.

## Hosted inference

Hosted adapters share WebSocket lifecycle, credential validation, PCM16 conversion,
and capture buffering. Their authentication, audio messages, and transcript
protocols remain separate.

Mistral uses a bearer HTTP header, JSON/base64 audio at 16 kHz, and incremental
text deltas. It requests a 480 ms target delay. Finish sends flush/end in order
and ignores the duplicate final transcript.

Muse uses `wss://api.meta.ai/v1/asr/realtime`, authenticates in its first JSON
message, and sends binary PCM16 audio. It selects `muse-voice-transcribe-1.0`
in push-to-talk mode with cumulative partial transcripts. Capture defaults to
24 kHz with 80 ms chunks; 16 kHz and 160 ms chunks are also configurable.
Complete transcript versions carry revisions to the output layer.
Finish sends `endStream` and waits for the final transcript.

Inworld uses `inworld/inworld-stt-1` with Basic authentication and JSON/base64
PCM16 at 16 kHz. Chunk size defaults to 80 ms and also accepts 160 ms. It uses
automatic turn detection. Finalized segments become the prefix for later partials,
within the same 60-second recording. Stop sends `endTurn` and `closeStream`,
then waits for the final transcript and stream usage/completion event.
The client does not force fixed-duration transcript splits.

Muse and Inworld send `Transcript(text, final)` snapshots. Recording recomputes
vocabulary replacements from each snapshot. Output compares the current target
with its last completed version, then sends one ordered `type_text` macro with
Backspaces and the escaped replacement suffix. Repeat controls are split at
100 presses. Updates arriving during playback coalesce; failed or uncertain
playback is never retried. The target is bounded to 16,384 characters. Character
metrics describe the resulting transcript, not all characters retyped.
Stdout emits only the final snapshot, without terminal editing escape sequences.
The training sink replaces its in-memory transcript on each revision.

All hosted adapters validate credentials without opening a connection. Each recording
starts capture alongside connection setup, then sends the buffered opening audio
as soon as the session is ready. Idle mode has no connection and sends no silence.
These adapters start no local inference worker and never fall back to another
backend.

## States and limits

States are `starting`, `idle`, `connecting`, `recording`, `flushing`, `draining`,
`switching`, and `error`. Capture readiness changes the state to recording, even if backend setup is
still running. Stop while connecting cancels startup before capture is ready. Stop during capture closes it, flushes
recognition, and drains output. Repeated starts/stops are idempotent where
applicable; starts while finishing fail as busy. Toggle while finishing is a no-op.

Live capture normally buffers about five seconds of audio. An unprepared local
backend with `capture_during_prepare`, or an API with `capture_during_begin`,
starts capture alongside setup and buffers up to the 60-second recording limit.
This takes about 3.7 MiB at 16 kHz or 5.5 MiB at 24 kHz. Stop closes capture and
later transcribes the buffered audio once setup completes. Cancellation discards
it and closes capture and the connection or worker. Audio remains in RAM only.
Overflow fails explicitly. Sample replay uses backpressure at the same queue.
Local packets are acknowledged after processing; API socket writes use transport
backpressure.
Output buffering is capped at 16,384 pending characters. Ordered Keymasq playback
has no artificial duration deadline, but the pending-text bound still applies.

Local finalization has a 30-second deadline; API finalization has 60 seconds.
Control-client waiting is independent and does not cancel a recording on timeout.
A failure closes capture and cancels owned pending output without replaying text.
The daemon remains available for status and recovery. An unusable local backend
requires selecting a backend again; ordinary cancellation allows the next start.

All descriptors limit recording to 60 seconds. The limit performs a
normal stop/flush. Inworld can finalize speech segments during capture through
its automatic turn detection. Longer local recordings require a
validated decoder cache change and are not enabled by configuration alone.

## Configuration ownership

Only explicit Voxmasq configuration commands write its TOML/credential files.
Backend changes persist and apply to the running idle daemon. Configuration is
strictly validated.
Keymasq configuration and lifecycle are entirely user-owned.

## Notifications

The daemon uses the Nix-packaged `notify-send` to display recording state.
Listening begins at capture readiness; Finishing covers recognition flush and
output drain. Completion, cancellation, and errors replace that notification
with a brief result. The terminal demo uses its existing terminal status output.

`[notifications] enabled = false` disables desktop notifications. Delivery is
serialized using the returned notification ID, with pending updates coalesced
when the notification service is slow. Calls have a two-second timeout and
failures do not interrupt recording. Notifications contain only fixed status
messages. Ongoing states carry a five-minute expiry so a killed daemon cannot
leave a permanent notification; other visibility details are controlled by the
desktop service.

## Vocabulary and training

Normal recordings load a vocabulary snapshot from beside the selected config,
then apply a streaming matcher before the output adapter. The matcher buffers
possible phrase prefixes and flushes at normal completion. Cancellation drops
pending corrections. File reads run outside the event loop; CLI mutations use a
file lock and atomic replacement.

Training uses a private persistent control connection. The daemon reserves normal
recording/configuration controls for its lifetime and reuses the existing backend
and capture pipeline. A bounded in-memory output adapter collects raw recognition;
no Keymasq connection is opened and no replacements are applied. Transcript results
are returned only to the owning connection, never in status or normal logs.
Disconnect and service shutdown cancel the owned recording and release capture.
The CLI keeps marked examples in memory and saves only confirmed mapping pairs.
