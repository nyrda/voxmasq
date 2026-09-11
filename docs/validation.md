# Validation

## Automated checks

```sh
nix flake check
nix build . .#api
```

The automated tests cover configuration, private credentials, API streaming,
tracked Keymasq output, literal text, disconnect without replay, recording
controls, backend switching, sample tails, recording limits, and notifications.
They also cover lazy startup, idle eviction, and buffering or cancelling audio
during model loading. Tests use fake inference and socket peers; no API key,
model, GPU, microphone, or desktop session is required.

## Host checks

Local sample replay exercises the same pipeline as the daemon:

```sh
nix build .#sample --out-link result-sample
nix run . -- demo --sample ./result-sample
nix run . -- demo --sample ./result-sample --fast
```

`--fast` measures throughput. Its first-text timing is not live dictation latency.
Paced sample replay includes the time occupied by the speech before the first
word is recognized. It is not a word-to-screen latency measurement.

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
user service. For typing, use a dedicated focused text field and check that
Keymasq emitted text matches what the field consumed. Focus is user-controlled.

A live API check is an explicit paid operation using the configured account:

```sh
nix run .#api -- demo --sample ./result-sample --fast
```

## Recorded results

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
