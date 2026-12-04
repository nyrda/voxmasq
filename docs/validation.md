# Validation

Short version: `nix flake check` is the gate. It runs Ruff and the full
pytest suite with fake inference and socket peers, so no GPU, microphone,
Keymasq session, correction engine, or API credentials are needed.
`nix build . .#api .#qwen-cuda` verifies the packages. For host checks, replay the
pinned sample with `voxmasq demo --sample` and run `voxmasq doctor` for tools,
credentials, the GPU, the correction engine, the overlay, and Keymasq.

Timing notes that apply to every number below: paced replay includes the
sample's opening speech before the first word is recognized, so first-text
times are not word-to-screen latency. `--fast` measures throughput, not live
dictation. Results use one 11-second speech fixture unless stated otherwise,
and are individual host measurements, not guarantees across GPUs, drivers,
networks, or speech.

The [recorded results](#recorded-results) are historical measurements on the
stated host and dates. The per-run [benchmark files](benchmarks) retain raw
events and timings for inspection. Accuracy of the speech backends and the
correction pass is in [benchmarks](benchmarks.md).

## Automated checks

```sh
nix flake check
nix build . .#api .#qwen-cuda
scripts/check-arch.sh
```

`scripts/check-arch.sh` builds without Nix in a plain Arch Linux container
with podman: the worker with CMake from the pinned llama.cpp, the overlay with
Cargo offline after `cargo fetch --locked`, and the wheel with
`python -m build`, all installed into `/usr`. It runs the overlay's Rust tests,
and checks the CLI, that
the worker and its libraries stay in `/usr/lib/voxmasq` with RUNPATH `$ORIGIN`,
that Python finds the worker and the overlay there and picks `qwen-local`,
that the overlay links only the C library, finds Inter through fontconfig or
beside itself without loading fontconfig, and fails with a message without a
font or a Wayland display, that `--check-gpu` loads
the CPU backend from the installed and a moved directory and fails cleanly
without a GPU, and runs the pytest suite against the installed package.
`scripts/check-arch.sh --overlay` then shows the overlay from the container on
the host's Wayland desktop for 20 seconds.

For changes to the AUR packages, `packaging/aur/aur.sh container build`
builds `voxmasq` from a tarball of the checkout, the release assets from it,
and `voxmasq-bin` from those, runs namcap on both, and installs and tries each
in an Arch container, as the AUR workflow does on pull requests, see
[AUR packages](../packaging/aur/README.md).

The automated tests cover configuration, private credentials, API streaming,
clipboard copy with tracked Keymasq paste or typing, live typing with Backspace
revisions, literal text, disconnect without replay, recording controls, backend switching, sample tails, recording
limits, and notifications. They also cover lazy startup, idle eviction,
buffering or cancelling audio during model loading, correction patches, batching,
and fallback to the draft. Model downloads run against a local HTTP server:
resuming, a server that ignores ranges, checksum mismatches, cancelling,
two downloads of one model, too little disk space, refusing to remove the
model in use, and the daemon loading a model downloaded or removed while it
runs. Tests use fake inference and socket peers, and stub
`pi`, `claude`, `wl-copy`, and the overlay with commands that fail; no API
key, model, GPU, microphone, engine login, or desktop session is required.

## Host checks

`qwen-local` needs a downloaded model. To check the download and the model
without touching your own settings, models, or running service, give the
commands their own folders:

```sh
scratch=$(mktemp -d)
export XDG_CONFIG_HOME=$scratch/config XDG_DATA_HOME=$scratch/data
export XDG_RUNTIME_DIR=$scratch/run
mkdir -p "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"
nix run . -- model download 0.6b
nix run . -- model verify 0.6b
nix run . -- backend configure qwen-local --set model 0.6b --set device cpu
```

Ctrl+C during the download, then running it again, checks resuming. Without
these variables the commands use your models in `~/.local/share/voxmasq/models`.

Local sample replay exercises the same pipeline as the daemon:

```sh
nix build .#sample --out-link result-sample
nix run . -- demo --sample ./result-sample
nix run . -- demo --sample ./result-sample --fast
```

`--fast` measures throughput. Its first-text timing is not live dictation latency.
Paced sample replay includes the time occupied by the speech before the first
word is recognized. It is not a word-to-screen latency measurement.

To see each streaming step of `qwen-local`, set `QWEN_LLAMA_TRACE=1` for the
demo. The worker then logs llama.cpp's messages and one JSON line per step on
stderr: audio position, step length, encoder, prefill, and decode times, and
how many cached positions were reused. Use a temporary config with correction
off, and stop the service first or set a temporary `XDG_RUNTIME_DIR`:

```sh
trace_dir=$(mktemp -d)
nix build .#sample --out-link "$trace_dir/sample.wav"
printf 'backend = "qwen-local"\noutput = "stdout"\n[correction]\nenabled = false\n' \
  > "$trace_dir/config.toml"
QWEN_LLAMA_TRACE=1 XDG_RUNTIME_DIR="$trace_dir" nix run . -- \
  --config "$trace_dir/config.toml" demo --sample "$trace_dir/sample.wav"
```

Compare transcripts as well as timing. One familiar sample cannot establish
accuracy on ordinary dictation, accents, names, or technical vocabulary.

For microphone and daemon controls:

```sh
voxmasq daemon --output stdout
# In another terminal:
voxmasq start --wait
voxmasq stop --wait
voxmasq start --wait
voxmasq cancel --wait
voxmasq status --json
voxmasq shutdown
```

Verify the microphone closes on stop/cancel, the local worker survives a completed
recording, and switching to the API reaps it. Repeat the test through the systemd
user service.

For the correction pass, run it once outside a recording, then compare draft
and final text in the demo. Both send text to the engine's provider:

```sh
voxmasq correct "the pipe wire source is set in voxmask config"
voxmasq demo --seconds 10
voxmasq demo --seconds 10 --no-correction
```

`correct` prints the result and a JSON report with `warm_seconds` and
`correction_seconds`. The demo prints `Draft: ...` on stderr and the final
text on stdout; with `--no-correction` it prints text live. Stop the service
first; the demo shares its lock.

For the overlay, run `voxmasq overlay` on the target compositor, also at a
fractional scale. Check that it appears at the configured edge, animates, never takes
focus, and lets clicks through to the window below. Then dictate through the
service: the overlay should show levels and draft words, then Correcting, then
Pasted, and fade out. With the engine command renamed or logged out, it should
end with an amber Pasted uncorrected. Cancel should hide it without pasting.
Between recordings, no `voxmasq-overlay` process should be running. To check
the overlay's handover, point `VOXMASQ_OVERLAY_FONT` at a missing file for the
service: dictation should continue with notifications, and the log should say
`Voxmasq: overlay failed; notifications take over`.

For pasting, dictate into a dedicated focused text field, a terminal, and a
terminal-based editor. Check that the pasted text matches the final text, that
the clipboard and primary selection hold the same text with its trailing space,
and that nothing arrived while speaking. Repeat with `insert = "type"`. With
Keymasq stopped, the recording should fail with a clipboard notice and the text
should still paste manually. Focus is user-controlled.

For live typing, set `enabled = false` under `[correction]` and restart the
service. Use a dedicated focused text field and check that Keymasq emitted text
matches what the field consumed, that text arrives while speaking, and that the
overlay ends with Typed. With `qwen-local`, Muse, Inworld, Vercel, or OpenAI, check that Backspace revisions
leave the same text as the final transcript. The clipboard should be unchanged.

For the settings app, run it and a second daemon with folders of their own, so
neither touches your settings, models, service, or Keymasq profiles. Keep the
Wayland display, the session bus, and PipeWire, and point Voxmasq at your
Keymasq session:

```sh
scratch=$(mktemp -d)
export XDG_CONFIG_HOME=$scratch/config XDG_DATA_HOME=$scratch/data
export XDG_STATE_HOME=$scratch/state XDG_RUNTIME_DIR=$scratch/run
export WAYLAND_DISPLAY=/run/user/$UID/wayland-1 PIPEWIRE_RUNTIME_DIR=/run/user/$UID
mkdir -p "$XDG_RUNTIME_DIR" "$XDG_CONFIG_HOME/voxmasq" && chmod 700 "$XDG_RUNTIME_DIR"
printf '[keymasq]\nsession_socket = "/run/user/%s/keymasq/session.sock"\n' "$UID" \
  > "$XDG_CONFIG_HOME/voxmasq/config.toml"
nix run . -- daemon &
dbus-run-session -- nix run . -- gui --setup
```

`dbus-run-session` gives the app a session bus of its own, so a settings
window you have open does not take over the request with your real settings.
`ADW_DEBUG_COLOR_SCHEME=prefer-light` or `prefer-dark` picks the colour scheme.
Walk the first run, then check on Home that stopping the daemon, a Keymasq
socket that does not answer, and an invalid `config.toml` each show their state
and fix. On Transcription, pick a setup whose model is missing, cancel and resume
the download, and check that the setup is selected once it is installed. A
captured dictation in "Try it" must show the draft and the final text and paste
nothing: dictate with its Hold to Talk button or `voxmasq start` and `stop` from
the same environment, since your push-to-talk key runs your real Voxmasq. With
`pw-loopback`, generated speech played into a virtual source works as the
microphone. Push-to-talk capture listens on your real devices
through Keymasq, so press a key there only on purpose; copy
`~/.config/keymasq/hardware` and `profiles` into the scratch folder so the
profile Voxmasq writes stays there.

On Correction, check that an engine missing from `PATH` shows How to install,
and run Check correction with the daemon and without it. On Instructions, edit
a shipped instruction and check with `git diff --no-index` against a copy that
only its table changed, make a phrase collide with another instruction and
check that Save shows the error and writes nothing, create, rename, and delete
one, and type a dictation into Test. Create an own key with a slot value and
check `superkeys/voxmasq_NAME.toml` in the scratch folder. On Vocabulary, add
and remove a term and a replacement and check that the file keeps its
comments, and teach a word with generated speech through `pw-loopback`, as
`vocabulary teach` would. On Output, change the paste shortcut by pressing it.
Check every page at 360 pixels wide too.

A live API check is an explicit paid operation using the configured account:

```sh
nix run .#api -- demo --sample ./result-sample --fast
```

## AppImage

`packaging/appimage/build-in-container.sh` builds the AppImage in a fresh Arch
container and runs `verify-appimage.sh`, which includes an install, update
check, and uninstall as an unprivileged user. On a desktop, test it without
touching your own installation: give it a temporary `HOME` and XDG folders,
`VOXMASQ_APPIMAGE_BIN_DIR` in that home, and a `systemctl` stand-in early on
`PATH` that only logs. Then start the AppImage without arguments: the settings
app opens on its install page, and Install shows each step and opens the
installed settings. Check `--appimage-status`, `voxmasq --version` through the
wrapper,
`~/.local/share/voxmasq/runtime/current/bin/qwen-live-worker --check-gpu`, and
`voxmasq overlay`, which `hyprctl layers` lists as `voxmasq`. For a dictation,
run the installed `voxmasq daemon` with its own `XDG_RUNTIME_DIR`, an absolute
`WAYLAND_DISPLAY`, and `PIPEWIRE_RUNTIME_DIR` set to the real runtime folder,
and play a `nix run .#tts` sample into a PipeWire virtual microphone. A draft
with Chinese or Japanese characters shows them in the overlay through a host
font. To test
`--self-update`, build two versions with `VOXMASQ_APPIMAGE_SIGNING_KEY` set to
a throwaway public key, serve a manifest signed with it as described in
[packaging/appimage](../packaging/appimage/README.md#update-signing), and point
`VOXMASQ_APPIMAGE_UPDATE_BASE_URL` at it. The settings app's Updates dialog
and Home show the same update when the check runs from that environment. Run the AppImage with
`APPIMAGE_EXTRACT_AND_RUN=1` in containers of other distributions to check that
it starts.

## Generated speech

`nix run .#tts` speaks any text with Qwen3-TTS 1.7B, run by `llama-tts` from the
same pinned llama.cpp as the worker, and writes mono 16-bit WAV for
`demo --sample`. Use it for test phrases, spoken instructions, vocabulary, and
languages that the pinned sample does not cover, instead of improvising a
speech synthesizer. The first run builds `llama-tts` and fetches 2.3 GB of
weights:

```sh
nix run .#tts -- "Open Keymasq on the second monitor, then send it." -o speech.wav
nix run . -- demo --sample speech.wav --no-correction
nix run .#tts -- --lang de "Öffne das Terminal und schicken." -o de.wav
nix run .#tts -- --rate 24000 "Muse expects 24 kHz by default." -o muse.wav
```

The text can also come from standard input. A clip takes about half its length
to generate on a Vulkan GPU and about its length on CPU only. The default seed
makes runs repeat the same speech on one device, and `--seed` varies the
delivery.

`--speaker FILE` clones the voice of a recording, wav or mp3. Without it, the
tool clones `VOXMASQ_TTS_SPEAKER`, then the first of
`~/.local/share/voxmasq/tts-speaker-LANG.wav` for the `--lang` code and
`~/.local/share/voxmasq/tts-speaker.wav` that exists, and otherwise uses the
model's own voice. To test with your own voice, record ten to thirty seconds of
ordinary speech once, and per language if your voice differs between them:

```sh
mkdir -p ~/.local/share/voxmasq
pw-record --rate 16000 --channels 1 ~/.local/share/voxmasq/tts-speaker.wav
pw-record --rate 16000 --channels 1 ~/.local/share/voxmasq/tts-speaker-de.wav
```

Generated speech is cleaner than a microphone in a room, and a cloned voice
approximates accent and pitch rather than reproducing them. It complements
recordings of real dictation and does not replace them. Keep personal speaker
recordings out of the repository.

## qwen-local on CUDA

The `#qwen-cuda` package builds the same worker with llama.cpp's CUDA backend,
which llama.cpp verifies on NVIDIA hardware. The package itself is untested on
NVIDIA GPUs. It also cannot be checked through ZLUDA on an AMD GPU: ZLUDA
compiles PTX, and needs llama.cpp built for architecture 86 with cuBLAS for
every matrix multiplication (`GGML_CUDA_FORCE_CUBLAS`) and flash attention
off, while the package ships architecture 75 PTX. Such a build, outside the
package, transcribed a 50-second German clip with one word written
differently from Vulkan, "erst mal" for "erstmal", and spent about 60 seconds
compiling PTX on its first start. `QWEN_LLAMA_FLASH_ATTN=0`
turns flash attention off in the worker.

## qwen-local on the CPU

`doctor` shows the device and model `qwen-local` would load. Hiding every
Vulkan driver checks what happens without a GPU, and `demo` runs it:

```sh
VK_LOADER_DRIVERS_DISABLE='*' voxmasq doctor
VK_LOADER_DRIVERS_DISABLE='*' voxmasq demo --sample "$(nix build .#sample --print-out-paths)"
```

With `device = "cpu"` and a GPU present, the worker should hold no VRAM. On
amdgpu, the `drm-resident-vram` lines in `/proc/PID/fdinfo/*` of the
`qwen-live-worker` process stay at 0. The daemon logs the model and device
when the worker loads, such as `Qwen3-ASR 0.6B loaded on the CPU in 1.5s`.

## Recorded results

What follows are historical measurements, kept so later changes can be
compared against the same fixture and host. They are not performance
guarantees. Results before October 20, 2026 used earlier local workers:
voxtral.cpp for the removed `voxtral-local`, and antirez's qwen-asr on ROCm for
`qwen-local`.

### qwen-local 0.6B and the CPU, October 31, 2026

Host: x86_64 NixOS, AMD Ryzen 7 5800X3D and RX 7900 XT, while a game used
about five cores. The worker loaded its Vulkan backend and the `haswell` CPU
backend, AVX2. Packages then included their models, the default package 1.7B
only. `doctor` on the packages:

| Package | Setting | GPU | `doctor` |
| --- | --- | --- | --- |
| default | auto | Visible | `gpu`, `1.7b` |
| 0.6B only | auto | Visible | `gpu`, `0.6b` |
| both models | auto | Hidden | `cpu`, `0.6b`, with the worker's device list on stderr |
| default | auto | Hidden | Fails: the CPU needs Qwen3-ASR 0.6B |
| default | `device = "cpu"` | Visible | Fails: the CPU needs Qwen3-ASR 0.6B |
| default | `device = "cpu"`, `model = "1.7b"` | Visible | `cpu`, `1.7b` |
| default | `device = "gpu"` | Hidden | Fails: No supported GPU available |

The packaged demo, correction off, on the public 11-second sample:

| Package and device | Ready | Paced: first text | Paced: compute | Worker VRAM |
| --- | --- | --- | --- | --- |
| default, 1.7B on the GPU | 3.1 s | 1.21 s | 1.42 s | 2.8 GB |
| both models, 0.6B, GPU hidden | 1.6 s | 1.35 s | 5.67 s | None |
| both models, 0.6B, `device = "cpu"` | 1.4 s | 1.35 s | 5.57 s | 0 |

Each gave the expected transcript. The 91-recording run is in
[benchmarks](benchmarks.md#qwen-local-06b-and-the-cpu).

### qwen-local on llama.cpp, October 20, 2026

Host: x86_64 NixOS, AMD RX 7900 XT with the package's Mesa 26.2.2 RADV driver,
the system's Mesa 26.2.4 failing to load against the package's older glibc.
The packaged demo, correction off, on the public 11-second sample:

| Worker | Ready | Paced: first text | Paced: compute | Fast: compute |
| --- | --- | --- | --- | --- |
| qwen-asr on ROCm | 3.7 s, 16.6 s on first start | 1.23 s | 1.83 s | |
| llama.cpp on Vulkan | 2.8 s | 1.20 s | 1.26 s | 0.34 s |

Both gave the expected transcript, the same in every run. Before the fix that
keeps committed text when a step decodes fewer tokens than it rolled back, the
llama.cpp worker wrote "your country your country" in paced replay; qwen-asr
has the same commit logic, and its numerics avoided the case on this sample.
`doctor` reported the GPU through the package's drivers. After nixpkgs moved
to Mesa 26.2.5 and glibc 2.44, the system's Mesa loaded as well, llama.cpp
still listed one device, and both replays gave the same transcripts.

Five cccbench streams, played in real time in 100 ms packets, compare the
llama.cpp worker with and without this fix, both without the periodic
re-anchor. Re-anchoring every 45 chunks, as qwen-asr does, had repeated or
lost a sentence on `eng-1215-1386`.

| Stream | WER before | WER with the fix | Text |
| --- | --- | --- | --- |
| `deu-1440-0874`, 50 s | 8.4% | 8.4% | Identical |
| `eng-1215-1386`, 48 s | 2.5% | 2.5% | Identical |
| `deu-1562-0602`, 47 s | 2.0% | 2.0% | Identical |
| 4 German clips joined, 3.2 min | 5.5% | 5.4% | One repeated "die" gone |
| 6 English clips joined, 4.9 min | 1.5% | 1.5% | Identical |

With the fix, compute took 0.13 to 0.14 of the audio's duration, draft
updates lagged a median 0.13 to 0.14 seconds, the final text followed stop
after 0.10 to 0.17 seconds, and the worker held 2.9 to 3.0 GiB of VRAM and
0.15 GiB of resident RAM.

Host: x86_64 NixOS, AMD RX 7900 XT, RADV. September 7, 2026.

Incremental inference was checked against complete-recording inference for 11-
and 30-second samples. Both transcripts matched, including repeated recordings. A 60-second repeated sample completed without cache overflow and held
worker VRAM at about 2.84 GiB. Paced 11-second replay with 160 ms chunks produced
first text at about 1.31 seconds and flushed in about 0.17 seconds. Cached startup
was about 1.2 seconds.

Packaged pipeline measurements:

- Local packaged worker startup was 1.31 seconds. The 11-second sample completed
  in 1.66 seconds with unpaced input and produced the expected transcript.
- The packaged API-only app completed the same unpaced sample in 3.21 seconds,
  producing 108 characters through 26 deltas without a duplicate final transcript.
- Packaged daemon start/stop controls worked with PipeWire capture. Switching from
  local to API removed the native worker process.
- The packaged systemd unit started successfully as a temporary user service.
  Backend switching, recording readiness, cancellation, and service shutdown
  completed; no microphone or native worker remained afterward.
- Inspection of the API package closure found no local model, ggml, native
  inference worker, PyTorch, or ROCm dependency.

After installation into the user's Nix profile, both backends passed live typing
checks against the running Keymasq session. A temporary PipeWire source replayed
the public 11-second sample into the systemd daemon. A focused terminal captured
the resulting keystrokes: all 109 reported local characters and all 108 API
characters arrived, including the complete final sentence. First text appeared
at 1.53 seconds locally and 1.93 seconds through the API, including sample lead-in.

The installed service also passed backend switching, Yeti microphone startup,
cancellation, stop, and restart checks. Direct child-process inspection confirmed
that switching to the API and cancelling released the local worker, cancellation
closed microphone capture, and stopping the service reaped its worker. The later
lazy-startup check confirmed that restarting the service leaves it idle with no
worker, no GPU descriptors, and about 23 MiB of resident RAM. The installed
terminal demo transcribed the unpaced sample in 1.64 seconds after model loading.

Idle eviction and first-recording startup were tested with a temporary PipeWire
source and the real Vulkan worker. Capture started in about 0.10 seconds while
the model was still loading. The complete public speech sample, including its
opening words, was preserved. Stop during reload completed transcription; cancel
during reload reaped both capture and inference processes. Desktop notification
delivery and replacement were also verified against the host notification service.

These are individual measurements, not guarantees across GPUs, drivers, networks,
or speech. The first Nix build/download is separate from cached model startup.
Manual evaluation of accented speech and application-specific typing remains part
of using the app, even when protocol and regression tests pass.

### Configurable local delay, September 11, 2026

RX 7900 XT with RADV, Q4_K, four CPU threads, and 160 ms audio chunks. Three
paced replays of the same 11-second sample per setting, with the worker prepared
before timing and retained between repeats. The recording pipeline collected
text in memory without sending keystrokes to the desktop or applying vocabulary
corrections. Times include the sample's opening speech and exclude model loading.

| Model delay | Median first text | First-text range | Transcript |
| --- | --- | --- | --- |
| 480 ms | 1.310 s | 1.309–1.317 s | Identical across all runs |
| 320 ms | 1.150 s | 1.150–1.151 s | Identical across all runs |
| 240 ms | 1.145 s | 1.144–1.145 s | Identical across all runs |

All nine transcripts contained the same 109 characters and matched the sample's
22 reference words after ignoring case and punctuation. This narrow fixture
does not establish that lower delay preserves accuracy on other speech.

Both lower settings emitted the first word in the same audio chunk. Across all
26 matching text events, the mean advance relative to 480 ms was 148 ms at
320 ms and 235 ms at 240 ms, using each event's median timestamp across repeats.
These are changes in output timing, not absolute word-to-screen latency.

Unpaced smoke checks at 80, 1200, and 2400 ms also produced the same transcript.
Short 40 ms and empty recordings flushed successfully at 80 and 2400 ms, followed
by successful recording resets. The maximum 2400 ms delay also completed a
60-second repeated sample without cache overflow. Unpaced timing is not a live
latency measurement.

### Mistral API comparison, September 11, 2026

Three paid, paced replays of the same 11-second sample through the existing API
adapter, requesting a 480 ms streaming delay and sending 160 ms audio chunks.
Each recording opened a new WebSocket session, as the daemon normally does.
Text was collected in memory without desktop typing or vocabulary corrections.
The local figures below are the warm-worker measurements above.

| Backend and delay | Median first text from pipeline start | Range |
| --- | --- | --- |
| Local, 480 ms | 1.310 s | 1.309–1.317 s |
| Local, 320 ms | 1.150 s | 1.150–1.151 s |
| Local, 240 ms | 1.145 s | 1.144–1.145 s |
| Mistral API, 480 ms target | 1.658 s | 1.657–1.737 s |

API connection/session setup before capture took a median 287 ms, ranging from
278 to 327 ms. First text measured from capture readiness took a median 1.379 s,
ranging from 1.370 to 1.411 s. Thus the first-text advantage of a warm local
worker includes avoiding session setup. Cold local loading is excluded from
this table. These are host/network observations, not provider latency guarantees.

All API runs produced the same 108 characters and the same 22 reference words
as local inference. The local transcript differs only by a leading space.
API finish, including completion and connection cleanup, took 1.321–1.456 s
after the final audio packet; median total pipeline duration was 12.650 s.

For ongoing output, each reference word was aligned to the event containing its
last letter, ignoring punctuation and case. Averaging the 22 per-word median
timestamp differences, API output arrived 348 ms later than local at 480 ms,
501 ms later than local at 320 ms, and 588 ms later than local at 240 ms.
After subtracting each API run's capture startup time, those gaps were 53 ms,
205 ms, and 293 ms respectively. These compare delivery of matching text and
do not measure absolute delay from the end of a spoken word to the screen.

### Muse Voice Transcribe API, September 11, 2026

Three paid, paced replays of the same 11-second sample using
`muse-voice-transcribe-1.0` through `wss://api.meta.ai/v1/asr/realtime`.
A standalone benchmark sent mono PCM16 at 16 kHz in 160 ms chunks, opening a
new session for each run. It used `PUSH_TO_TALK` with `CUMULATIVE` partials,
no language or vocabulary bias, and sent `endStream` after the last packet.
Audio pacing began after session acknowledgement, matching the Mistral adapter's
setup-before-capture behavior. No desktop keystrokes were sent.

| Measurement | Median | Range |
| --- | --- | --- |
| First partial text from test start | 2.417 s | 2.347–3.220 s |
| Connection and session setup | 1.041 s | 0.936–1.773 s |
| First partial text from audio streaming start | 1.447 s | 1.306–1.481 s |
| Final transcript after the last audio packet | 0.193 s | 0.181–0.211 s |

For comparison, Mistral's median first text was 1.658 s including setup and
1.379 s excluding setup. The prepared local worker at 240 ms produced first
text at 1.145 s. Muse's slower observed start was largely session setup; these
three runs do not establish a stable network latency distribution.

All Muse transcripts matched the same 22 reference words, with punctuation
differences from Voxtral. Muse emitted 18–22 nonempty partial transcript events
per run before one final transcript. Each partial extended the previous text
without revisions in this sample. The API nevertheless marked these events
`final: false`; the first `final: true` event arrived after `endStream`.
This distinction matters for a future backend because Voxmasq currently appends
typed text without revising it. No Muse backend or installed configuration was
added by this benchmark, and the temporary API credential was removed afterward.

### Controlled Muse chunk-size and input-rate comparison

September 11, 2026. This follow-up tests the original 160 ms / 16 kHz choice
against 80 ms chunks and Muse's 24 kHz input path. It uses a two-by-two comparison
with five runs per Muse condition and five contemporary Mistral control runs:
25 requests and 275 seconds of audio in total. All runs are retained.

The same 11-second fixture is paced in real time. The 24 kHz version was
resampled from the original 16 kHz file with FFmpeg before timing; this changes
the input path, not the speech content or available source information. Four
blocks rotate the four Muse conditions through each position, and a fifth uses
a fixed shuffled order. Each block includes one Mistral run, alternating before
and after the Muse runs. New sessions are opened for every recording.

Muse uses `PCM_16KHZ` or `PCM_24KHZ`, `PUSH_TO_TALK`, `CUMULATIVE` partials,
no language/keyword bias, and WebSocket compression disabled. The benchmark
records socket connection and session acknowledgement separately. Audio starts
after acknowledgement; packets are withheld until their full sample duration
has elapsed. Packet scheduling lateness remained below 2.13 ms across all runs,
with each condition's 95th percentile below 1.43 ms. Mistral uses the existing
adapter, 16 kHz / 160 ms input, and a 480 ms requested model delay.

| Backend | Input | Chunk | Median first text after audio starts | Range | Median first text including setup |
| --- | --- | --- | --- | --- | --- |
| Muse | 16 kHz | 160 ms | 1.270 s | 1.135–1.449 s | 1.889 s |
| Muse | 16 kHz | 80 ms | 1.347 s | 1.187–1.491 s | 2.353 s |
| Muse | 24 kHz | 160 ms | 1.112 s | 1.089–1.449 s | 1.809 s |
| Muse | 24 kHz | 80 ms | 1.104 s | 0.952–1.558 s | 1.926 s |
| Mistral | 16 kHz | 160 ms | 1.360 s | 1.357–1.368 s | 1.704 s |

The 24 kHz path had lower median first-partial latency in this fixture. Reducing
chunks from 160 to 80 ms did not consistently improve first-partial timing.
For the 24 kHz path, the five paired first-text gains from smaller chunks were
-466, -15, -187, +161, and +409 ms. This variation is much larger than the 8 ms
difference between group medians, so the results do not establish an 80 ms
first-word advantage.

Muse's socket connection took approximately 93–152 ms; the session handshake
after connection took 433–1259 ms. At 80 ms / 24 kHz, median total setup was
794 ms, versus Mistral's 347 ms. Chunk size is not sent in the Muse handshake,
so differences in setup time between chunk-size groups cannot be attributed
to the packet size. Measuring only from audio start removes setup from the
comparison; it does not test how long an idle session can remain open or whether
a session can be reused for multiple recordings.

All 25 final transcripts matched the fixture's 22 reference words after ignoring
case and punctuation. No cumulative Muse partial revised earlier text in these
20 runs, though those events were still marked nonfinal. At 80 ms / 24 kHz, the
final transcript arrived a median 160 ms after the last audio packet, with a
143–199 ms range.

Ongoing output was compared using the time each final reference word's last
letter appeared and remained present in all subsequent partials. For each block,
the benchmark averaged the 22 word-delivery differences relative to that block's
Mistral run, excluding setup. The median of those five averages was 325 ms earlier
for Muse at 80 ms / 24 kHz. This is a relative delivery measurement with
retrospective transcript alignment, not an absolute speech-to-screen latency or
a guarantee that partials will never be revised.

[Per-run results](benchmarks/muse-latency-2026-09-11.csv) retain setup, first text,
final timing, transcript, and error counts. A single speech fixture cannot
establish accuracy or latency for other speakers and content. The benchmark did
not alter the installed service; its temporary Meta credential was removed.

### Preparing Muse without idle audio

A follow-up opened and acknowledged a 24 kHz / 80 ms Muse session, then waited
30 seconds without sending audio. Meta rejected the session with
`Ingress audio slower than real-time`. Therefore an acknowledged session cannot
simply be left quiet for 30 seconds with the tested configuration. This test sent
no audio; provider billing records were not checked. Continuous idle silence was
not tested or introduced.

An alternative test started the simulated capture clock before opening the
connection. Once Meta acknowledged the session, the benchmark immediately sent
the already-elapsed audio chunks, then paced the remaining sample normally.
Each of three requests sent only the original 11 seconds of speech. No idle
silence was added, and Meta accepted the short startup backlog in all three runs.

| Run | Connection and session setup | First partial from capture start |
| --- | --- | --- |
| 1 | 1.012 s | 1.452 s |
| 2 | 0.531 s | 1.342 s |
| 3 | 0.790 s | 1.134 s |

Median first partial was 1.342 s, compared with 1.926 s in the earlier
setup-before-capture 24 kHz / 80 ms group. These separate small batches establish
that overlap works, not a precise causal latency reduction. All reference words
were correct, with no partial revisions. The benchmark retained the same
PUSH_TO_TALK and CUMULATIVE settings. It did not speed up Meta's handshake;
capturing while connecting overlapped that wait with the opening speech.

A future Muse adapter can use this approach with bounded audio buffering rather
than continuously sending idle silence. The tests did not change the installed
service, and the temporary credential was removed after completion.

### Integrated hosted backends

Both hosted backends now use the recording pipeline's bounded startup buffer.
Muse is selectable through setup, backend configuration, the daemon, and demo.
Its default capture format is 24 kHz in 80 ms chunks. Mistral keeps 16 kHz and
160 ms chunks. Shared WebSocket code owns connection cleanup and PCM conversion;
provider adapters retain their different authentication and message protocols.

The automated suite then had 143 passing tests. Local WebSocket peers exercise all
three provider protocols, capture before session readiness even after backend preparation,
stop before the handshake completes with all captured audio preserved,
cancellation and rejected handshakes closing capture and sockets, and premature
disconnects. Muse tests cover cumulative suffixes, duplicate final text, repeated
recordings, revisions, and malformed transcripts. Provider error and close
messages cannot expose their contents through the displayed connection error.
Audio tests verify 24 kHz chunk sizes and sample-rate validation.

Live verification uses the actual adapters and shared recording function with
paced WAV replay and an in-memory text sink. No desktop text is injected.
Each provider receives the original 11 seconds of audio per run, with no added
silence. Capture starts concurrently with connection setup. Measurements begin
at the recording function call, including setup but excluding backend object
creation and initial credential validation. WAV capture readiness does not
measure physical microphone startup or keypress-to-screen latency.

| Backend / run | Capture ready | Session ready | First text |
| --- | --- | --- | --- |
| muse-api / 1 | 0.002 s | 0.681 s | 1.191 s |
| voxtral-api / 1 | 0.001 s | 0.320 s | 1.373 s |
| muse-api / 2 | 0.001 s | 0.579 s | 1.039 s |
| voxtral-api / 2 | 0.001 s | 0.282 s | 1.369 s |
| muse-api / 3 | 0.001 s | 0.599 s | 1.446 s |
| voxtral-api / 3 | 0.001 s | 0.297 s | 1.361 s |

Median first text was 1.191 s for Muse and 1.369 s for Mistral. All six final
transcripts matched the fixture's 22 reference words after ignoring case and
punctuation. Muse produced no revisions. This small batch verifies the integrated
path; it does not establish accuracy on other speech or a causal speedup against
the earlier batches. Both Nix packages built successfully. The installed service
and its selected backend were not changed.

### Inworld realtime STT comparison

Tested `inworld/inworld-stt-1` through its
[documented WebSocket endpoint](https://docs.inworld.ai/api-reference/sttAPI/speechtotext/transcribe-stream-websocket)
on the same 11-second, 16 kHz mono PCM16 JFK sample. Replay was paced from a clock
started before connection setup, with any opening backlog sent once connected.
Configuration used manual turn control, `inworldSttV1Config.vadThreshold = 0`,
followed by `endTurn` and `closeStream` after the last sample. No language hint,
voice profiling, timestamps, or idle silence were added. The benchmark used an
independent client and did not add an Inworld adapter or change the installed
service. The API key was supplied through the test process environment.

Three runs used 160 ms packets, followed by three with 80 ms packets. First text
measures the first nonempty interim transcript from simulated recording start,
including connection setup. It is not microphone startup or physical typing
latency. Sequential batches and one short fixture cannot establish a general
accuracy or latency ranking.

Interim transcripts repeatedly replaced punctuation already present in earlier
results, including `And so.` becoming `And so, my fellow Americans.`. These
changes matter for append-only typing even when the recognized words are stable.
A future adapter would need to defer unstable text or support corrections;
forwarding each cumulative transcript as a new suffix would be incorrect.

| Packet size | First text, three runs | Median connection | Median final after audio |
| --- | --- | --- | --- |
| 160 ms | 1.249 s, 1.255 s, 1.255 s | 0.206 s | 0.159 s |
| 80 ms | 1.250 s, 1.249 s, 1.247 s | 0.203 s | 0.160 s |

Median first text was 1.255 s with 160 ms packets and 1.249 s with 80 ms
packets. Smaller packets made no material difference in this batch. Each run
returned 11 transcript events, about one per second, with seven punctuation
revisions and no word revisions. All six final transcripts matched the 22
reference words, ignoring case and punctuation. Final text arrived about 160 ms
after audio ended; closing the socket added about 2.1 seconds after final text,
which is excluded from that final-text measurement.

For context, the earlier integrated batches measured median first text at
1.191 s for Muse and 1.369 s for Mistral. These were separate runs, not an
interleaved statistical comparison. [Raw Inworld events and timings](benchmarks/inworld-stt-2026-09-11.json)
retain all six runs for inspection.

### Revision playback and first-class Inworld support

This playback now applies only with correction off. With correction on,
revisions update only the draft, and the final text is pasted once.

Muse and Inworld now emit revisable transcript snapshots. Keymasq output computes
an unchanged prefix, then sends Backspace controls and an escaped replacement
suffix in a single ordered, tracked typing request. Pending versions coalesce
against the last completed playback. Vocabulary is recomputed from each current
snapshot. Stdout prints the final snapshot once, and the training sink updates
its in-memory text.

Inworld uses automatic turn detection so the client does not impose fixed-time
cuts through speech. Stop then sent endTurn and closeStream; it now sends only
closeStream. Completed segments
become the prefix of subsequent partials. The recording limit remains 60 seconds.

Live checks used the real Muse and Inworld APIs, paced WAV capture, the actual
recording/output code, and a local Keymasq protocol peer that applied the emitted
Backspace/type macros to an in-memory textbox and acknowledged completion.
No events were injected into a desktop application.

| Backend | Audio | First partial | Correction macros | Reference words |
| --- | --- | --- | --- | --- |
| inworld-api | 11 s | 1.253 s | 7 | All correct |
| inworld-api | 44 s | 1.256 s | 23 | All correct |
| muse-api | 11 s | 1.067 s | 0 | All correct |

The 44-second fixture repeats the original sample four times. Inworld preserved
all 88 reference words across naturally finalized segments, though punctuation
was excessive in places. This verifies stream assembly and correction playback,
not general recognition quality. The shorter Muse run did not revise text;
synthetic protocol tests exercise its word revisions and empty final snapshots.

Automated coverage includes corrections arriving during playback, coalescing,
shorter and empty snapshots, deletions over 100 characters, escaped macro-like
text, vocabulary changes, final stdout output, natural Inworld segment boundaries,
failure without a final result, and cancellation without replay.

[Actual macros, resulting textbox versions, and timings](benchmarks/revision-playback-2026-09-11.json)
are retained. The installed service and selected backend were not changed.

### Vercel AI Gateway streaming transcription, October 5, 2026

Live checks used the `vercel-api` adapter and the shared recording function
with the 11-second, 16 kHz JFK sample, an in-memory text sink, and correction
off. No desktop text was injected, and the installed service and selected
backend were not changed. A raw-frame probe recorded the parts each model sent.

`microsoft/mai-transcribe-2-streaming` accepted 16 kHz and 24 kHz (the 24 kHz
file was resampled from the 16 kHz sample). It sent `stream-start` without
warnings, a whole-text partial until its first delta, then partial text as the
provisional tail after the confirmed deltas, about every 0.25 seconds. Each
delta arrived together with the shortened partial. At audio-done it sent the
last delta, one `transcript-final`, and `finish` with the same text, then
closed with 1000. Paced replay showed first text at 1.52 s and the final 0.15 s
after the audio ended. All 22 reference words were correct; the draft revised
only punctuation, such as `can do.` before `can do for you.`.

The gateway answers the closing handshake but leaves TCP open, which held
every finish for the 10-second default close timeout; the adapter now waits
0.2 seconds. Sending two seconds of audio as one 64,000-byte frame ended the
MAI session with close code 1011 and no `error` part, so the adapter sends
frames of at most 8 KiB. Invalid keys, batch-only models, and unknown models
are rejected at the HTTP upgrade with 401 or 400 and a typed error body; an
unsupported rate (8 kHz) is an `error` part after the start frame, after which
the gateway keeps the socket open.

One run each of the other streaming models:

| Model | Rate | Parts | Result |
| --- | --- | --- | --- |
| `openai/gpt-realtime-whisper` | 24 kHz | Deltas with a leading space, then final | Correct |
| `spacexai/grok-stt` | 16 kHz | Three utterance partials, then final | Correct; first text at 3.2 s |
| `google/gemini-3.5-transcribe-live` | 16 kHz | Whole-segment partials, one delta at 7 s | Lost everything after "your country" |

Gemini sent nothing after its first delta, and its `finish` text, three
seconds after audio-done, matched the truncated draft, so the loss is
upstream of Voxmasq. These single runs check stream assembly, not accuracy.

### Inworld vocabulary hints and shutdown, October 9, 2026

Live checks streamed the 11-second sample at real-time pacing through
`record()` against `inworld/inworld-stt-1`, with the 17 vocabulary terms of a
real configuration sent as `prompts`. Inworld accepted the hints and rejected
none; `AT&T` was skipped by the client as documented.

Stop used to send `endTurn` and then `closeStream`. On the bare sample, which
begins and ends in speech, every hinted run then ended with an extra final
segment echoing the hints, such as `Expected terms: Keymasq.` even for a single
term, and every unhinted run ended with an invented `Yeah.`. Inworld documents
that finalizing an empty turn can produce unwanted transcripts and that
`closeStream` must not follow an `endTurn`. With 1 second of leading silence,
2 seconds of trailing silence, or a 3-second pause between two copies, runs
were already clean.

Stop now sends only `closeStream`. Eight runs of the bare sample, four with
hints and four without, and one run of each padded variant with and without
hints were all clean.

The 91 recordings of the [accuracy benchmark](benchmarks.md#method) were then
transcribed again at speaking pace with the benchmark's 16 terms and its
replacement targets. Inworld returned exactly the October 5 drafts for the
old client, so the differences below come from the client alone. WER is
measured as in the accuracy benchmark; MAI-Transcribe-2 and `qwen-local` are
their October 5 drafts.

| Backend | Draft WER, all / English / German | Clips with / without a term | Draft pass rate | Terms spelled exactly |
| --- | --- | --- | --- | --- |
| `inworld-api`, before | 8.6 / 9.8 / 5.2% | 10.8 / 7.1% | 58/91 | 15/37 |
| `inworld-api`, `closeStream` only | 8.0 / 9.0 / 5.2% | 11.1 / 6.1% | 57/91 | 13/37 |
| `inworld-api`, with hints | 6.2 / 7.4 / 2.8% | 7.5 / 5.3% | 66/91 | 27/37 |
| `vercel-api`, MAI-Transcribe-2 | 5.5 / 6.4 / 3.1% | 7.3 / 4.4% | 62/91 | 19/37 |
| `qwen-local` | 6.9 / 8.3 / 3.1% | 7.1 / 6.8% | 61/91 | 31/37 |

The shutdown change alone altered 3 drafts. The hints changed 23: 18 had
fewer errors and 3 more. Besides the spelled terms, they removed an invented
`Yeah.`, `E.`, or `T.` at the start of six clips without a term. They also
spelled out `dot py` in two file names and turned `raid` into `rate` once.
No draft echoed the hints.

### Mistral Realtime 3 context bias, October 20, 2026

Live checks streamed a 7-second espeak-ng clip, "Open Keymasq and Voxmasq on
NixOS, then run nix flake check in Hyprland with PipeWire. Send.", to
Mistral's realtime endpoint with the adapter's session settings. The model ID
`voxtral-mini-transcribe-realtime-3` resolved to
`voxtral-mini-transcribe-realtime-3-0-4`.

| Model, `context_bias` | Final transcript |
| --- | --- |
| 2602, none | Open KeyMask and VoxMask on NixOS, then run NixFlake Check-in Hyperland with Pipewire. Send. |
| 2602, six terms | Error 3051: the model does not support context biasing |
| Realtime 3, none | Open key mask and box mask on XOS, then run nixflake check in Hyperland with pipe wire. Send. |
| Realtime 3, the six spoken terms | Open Keymasq and Voxmasq on NixOS, then run nix flake check in Hyprland with PipeWire. Send. |
| Realtime 3, the six among 100 others | Open Keymasq and Voxmasq on NixOS. Then run nix flake check in Hyprland with PipeWire. Send. |
| Realtime 3, a real 23-term vocabulary | Open key mask and box mask on NixOS. Then run nix flake check in Hyprland with PipeWire. Send. |
| Realtime 3, two of them among 1,000 others | Open key mask and box mask on XOS. Then run Xflake check-in hyperlink with pipe wire. Send. |

Mistral accepted terms with `&`, `_`, `+`, `~`, and `/`, and lists of 5,002
terms, about 34,000 prompt tokens, without error. Larger lists bias each term
less. On the 11-second sample at real-time pacing, three interleaved runs
per model took 0.55 to 0.65 seconds from `input_audio.end` to
`transcription.done` with Realtime 3 and 0.27 to 0.41 seconds with 2602; the
sample was transcribed identically. The EU (`api.eu.mistral.ai`) and US
(`api.us.mistral.ai`) endpoints list the same realtime models, accepted the
same key, resolved to the same `-3-0-4` model, and returned the biased
transcript above. These are single checks of the protocol and the bias, not
an accuracy benchmark.

### pi Ultrafast on the OpenAI API, October 21, 2026

pi 1.3.0 with an OpenAI API key, `openai/gpt-6.1-sol` at low reasoning. Raw
Responses API calls first: GPT-6.1 Sol answered `ultrafast` with
`service_tier: ultrafast` and `priority` with `fast`, while GPT-6 Sol failed
with "Invalid service_tier argument", hence the model list. The ChatGPT
backend behind pi's `openai-codex` provider, and pi's `openai` OAuth login,
accepted `ultrafast` and `priority` on a plan without Ultrafast and rejected
unknown values, but reported `default` for every tier, so they cannot confirm
which tier ran.

Ten drafts, the eight of the Codex check below and two of the prompt's
examples, each through a new session as in a recording, alternating which
tier went first:

| Tier | Correction after stop, median (mean, max) | Ready after |
| --- | --- | --- |
| Ultrafast | 0.92 s (1.01, 1.38) | 1.37 s |
| Fast | 1.21 s (1.63, 3.50) | 1.52 s |

Both tiers made the same corrections, all right, and both heard "send".

Limits: ten drafts per tier in one session of a few minutes.

### Codex correction engine, October 21, 2026

Codex CLI 0.163.0 with a ChatGPT subscription, GPT-6.1 Sol at low reasoning.
Requests were captured by pointing a probe thread at a local Responses
endpoint, and timings come from the app server's own events.

- A default app-server thread, on a configuration with hooks, skills, plugins,
  and three MCP servers, sent about 13,000 input tokens per turn, of which the
  correction prompt is about 1,300, and ran the user's session hook and MCP
  servers for each thread. The `-c` overrides cut it to 5,600 tokens with no
  hook or MCP startup; the trimmed model catalog cut it to 1,900. Over 12
  turns, the catalog lowered the median turn from 1.70 to 1.56 seconds.
- One app server for every recording, against one per recording: the first
  turn of a new thread took 2.3 instead of 3.2 seconds, and starting the
  process took 0.7 seconds more. Memory grew from 102 to 134 MB over 8
  threads, which is why the server restarts after 100. Threads answered
  normally after 120, 300, and 600 seconds without a turn.
- `serviceTier` `ultrafast`, which the plan lacks, and an unknown tier both
  ran at standard speed without an error; `fast` was taken as `priority`.
  Voxmasq's fallback then requested `priority`, and `standard` requested
  `default`. Ultrafast itself was not available to test.
- Eight short drafts, five from [the correction pass](correction.md#what-it-fixes)
  and three like the prompt's examples, each twice, one at a time and
  alternating engines, each through
  a new session as in a recording, with the app server kept running: Codex
  took a median 1.69 seconds after the draft (max 3.06), Claude Code with
  Sonnet 5.5 1.45 seconds (max 5.41). Sessions were ready after a median 2.32
  and 1.76 seconds. Both produced the same corrections except for
  capitalization, and both heard "send" in the one draft that had it.
- `voxmasq demo` with the JFK sample on `qwen-local` corrected through Codex in
  1.46 seconds after stop with `correction_tier` `priority`. The daemon
  started the app server at startup, and shutdown reaped it.

Limits: short drafts on one machine and one evening, no accuracy benchmark on
the private recordings, and pi could not be compared because it was not logged
in.

### Modifiers, October 21, 2026

Codex CLI 0.163.0 with a ChatGPT subscription, GPT-6.1 Sol at low reasoning
and the priority tier, with the four default modifiers and a real
configuration's instructions and vocabulary. Each draft ran once through
`voxmasq correct`, one turn per draft:

| Draft | Result | Found | Seconds |
| --- | --- | --- | --- |
| Translate to English, guten Morgen zusammen, wie geht es euch heute? Send. | good morning everyone, how are you today? | translate, send | 1.75 |
| Clean up, so I was, um, thinking that we we could maybe fix the the bug tomorrow, if that's, like, okay. | I was thinking that we could maybe fix the bug tomorrow, if that's okay. | clean-up | 1.53 |
| Path home Anna projects Voxmasq | /home/anna/projects/voxmasq | path | 1.49 |
| address httpx.com home | https://x.com/home | address | 1.92 |
| address github dot com slash nyrda slash voxmasq slash pulls | https://github.com/nyrda/voxmasq/pulls | address | 1.78 |
| web address local host colon 8080 slash api slash health | http://localhost:8080/api/health | address | 1.47 |
| Path handling is broken in the config loader. | unchanged | none | 1.82 |
| Address the review comments first, then push. | unchanged | none | 1.58 |
| Kannst du den Demon neu starten und die Logs mit journal CTL anschauen? | Kannst du den Daemon neu starten und die Logs mit journalctl anschauen? | none | 2.41 |

- Before the address rule said to prefer `https://`, "address httpx.com
  home" gave `http://x.com/home`; before it named local addresses, localhost
  got `https://`.
- Streaming, driving the corrector directly with each sentence stable for the
  hold: "Translate to English, guten Morgen zusammen. Ich habe den Bug im
  Parser gefunden. Morgen schicke ich einen Fix, okay?" was cut into three
  chunks, two of them while speaking, and all three came back translated:
  "good morning, everyone. I found the bug in the parser. I'll send a fix
  tomorrow, okay?". "Path home Anna." went out early and "projects Voxmasq"
  followed at stop. The early chunk was dropped, the whole draft was sent
  again as one chunk, and the result was `/home/anna/projects/voxmasq`.

Limits: a dozen drafts written for the check, run once each through one
engine and model, without recordings. The benchmark does not measure
modifiers, or modifiers acted on but never said, yet.

### OpenAI GPT Live Transcribe, October 31, 2026

Live checks streamed a 9.8-second phrase made with `nix run .#tts` at 24 kHz,
in 80 ms chunks at real-time pacing, first through a raw session and then
through `voxmasq demo --sample` with `openai-api` against
`gpt-live-transcribe`. The phrase was "Open the pull request in Hyprland, then
ask Keymasq to send it. After that, check the PipeWire logs and commit the fix
to the main branch."

- With `turn_detection: null`, deltas arrived while audio streamed, from 1.4
  seconds in, each word with a leading space. Stop's commit was answered by
  `input_audio_buffer.committed`, the last three deltas, and `completed` 0.4
  to 0.5 seconds later. Its transcript matched the joined deltas.
- Without hints the draft had "Hyperland", "Keymask", and "Pywire". With
  `keywords` for the three terms all were right, and the demo with the
  vocabulary gave the same text. Both runs heard "Opened" and "asked" for
  "Open" and "ask".
- A 0.56-second "Hi." was transcribed correctly, and usage was billed as one
  second. Committing 50 ms or no audio returned `input_audio_buffer_commit_empty`,
  "Expected at least 100ms of audio", and 100 ms was accepted with an empty
  transcript. Voxmasq skips the commit below 100 ms.
- A keyword with `<` returned an `error` with code `invalid_value` and
  `param` `session.audio.input.transcription.keywords` instead of
  `session.updated`, and the session fell back to server VAD. A list of 1,000
  keywords was accepted.
- An invalid key was rejected at the HTTP upgrade with 401, reported as
  "OpenAI rejected the API key".
- After the final transcript, OpenAI took 2.1 seconds to answer the closing
  handshake, which held every finish that long. With the adapter's 0.2-second
  close timeout, finish returned 0.2 seconds after the final transcript.

Limits: one generated voice and phrase, run a few times, so these check the
protocol, not accuracy. For accuracy, see
[benchmarks](benchmarks.md#openai-gpt-live-transcribe).

### Correction while speaking, October 13, 2026

Live checks replayed the 10 longest cccbench clips, 46 to 50 seconds of 39C3
talks in German and English, at speaking pace through the shared recording
function with `qwen-local`, each clip's key terms, and stdout output. They
compared one correction pass after stop (before) with chunks cut while
speaking (after), twice each in alternating order, with pi at low reasoning.
The qwen drafts were identical in every run, and no chunk was ever dropped by
a revision. WER is cccbench's standard WER against its reviewed references.

| pi model | Correction after stop, median (p90), before → after | WER, draft → before / after |
| --- | --- | --- |
| `anthropic/claude-sonnet-5-5` | 1.79 (2.20) → 1.51 (2.16) s | 4.67 → 4.59 / 5.04% |
| `opencode-go/deepseek-v4.1-flash`, timeout 120 s | 7.63 (25.9) → 2.64 (13.8) s | 4.49 → 3.78 / 4.08% |

- Sonnet answers a whole 50-second draft in about 1.8 seconds, so chunking
  saves little; with a turn still running at stop, the last chunk waits.
  DeepSeek thinks longer on longer drafts, so its wait after stop fell by about
  two thirds, and with the default 20-second timeout 1 instead of 3 of 20 runs
  would have kept the draft.
- Chunks lose the text that follows them. "Haman Shea." became "Hermann
  Scheer." in all 4 one-pass runs and in none of the 4 chunked runs, since the
  feed-in tariff law that identifies him comes later.
- Anthropic refused one security talk under its usage policy in all four
  Sonnet runs, so the draft was delivered; it is left out of the Sonnet row.
- Clips cut into 3 to 14 chunks; the count depends on when the session is free.

Limits: 9 or 10 clips and two runs per condition, about 2,400 reference words,
so the WER differences are a few errors.
