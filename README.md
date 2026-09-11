# Voxmasq

Streaming dictation for Linux, built to work with
[Keymasq](https://github.com/nyrda/keymasq), an input customization tool for Linux.
Voxmasq turns your speech into text. Keymasq provides global push-to-talk hotkeys
and types the recognized text into the focused application.

Choose local inference or Mistral's hosted API. Both use the same `voxmasq` CLI,
recording controls, and systemd user service.

| Backend | Runs on | Needs |
| --- | --- | --- |
| `voxtral-local` | Your machine, using Voxtral Mini Realtime 4B with Q4_K weights | A working Vulkan GPU driver |
| `voxtral-api` | Mistral's hosted Voxtral realtime endpoint | A Mistral API key and internet access |

Local inference loads the model on first dictation and keeps it in memory between
recordings by default. The API-only package has no local model or inference
runtime.

## Requirements

- Linux on x86_64, Nix with flakes enabled, and PipeWire.
- A Vulkan GPU driver for local inference, or a Mistral API key for hosted inference.
- [Keymasq 0.20.0 or newer](https://github.com/nyrda/keymasq), installed separately,
  with its daemon and user session running.

## Install and try it

Choose one package variant.

For local inference and API support:

```sh
nix profile add github:nyrda/voxmasq
```

Nix sets up the Python environment, builds the Vulkan runtime, and downloads the
pinned 2.34 GiB Q4_K model. The first build can take several minutes.

For API use only, without local inference dependencies:

```sh
nix profile add github:nyrda/voxmasq#api
```

Both packages provide the same `voxmasq` command and user service. After installing
either variant, choose your backend and microphone, then test dictation in the
terminal:

```sh
voxmasq setup
voxmasq demo
```

Setup prompts for an API key if you choose the hosted backend. In the demo, Enter
starts and stops recording, and `q` quits while idle. Ctrl+C finishes the current
recording and exits; a second Ctrl+C cancels. The demo uses the same recording
pipeline as the service.

## Type into applications

With your Keymasq daemon and session running, start the Voxmasq service:

```sh
systemctl --user daemon-reload
systemctl --user enable --now voxmasq.service
voxmasq doctor
```

If systemd cannot find the unit, [link it from your Nix profile](docs/cli.md#service).
`voxmasq setup` saves configuration; it does not enable the service.

Setup installs a **Voxmasq** superkey in Keymasq. In your Keymasq profile, select
the key or button you want to use, choose **Super Keys** in the action picker,
and select **Voxmasq**. Hold it to dictate; release it to finish typing.

You choose the binding and profile. See [Keymasq setup](docs/keymasq.md#push-to-talk)
for the superkey definition and other recording controls.

| Command | Action |
| --- | --- |
| `voxmasq start` | Start recording |
| `voxmasq stop` | Stop recording and finish recognition and typing |
| `voxmasq toggle` | Start or stop recording |
| `voxmasq cancel` | Discard pending dictation; already typed text remains |
| `voxmasq status` | Show the current state |

Text goes to whichever application has focus when Keymasq types it. Recordings
stop automatically after 60 seconds. Use `voxmasq stop --wait` when you need to
wait for recognition and typing to finish.

See [Keymasq connection and bindings](docs/keymasq.md) for setup details and
[CLI and service](docs/cli.md) for recording controls, logs, upgrades, and removal.
The demo and service cannot run at the same time. Before returning to the demo,
stop the service with `systemctl --user stop voxmasq.service`.

## Configuration

List backends, configure one, and select it:

```sh
voxmasq backend list
voxmasq backend configure voxtral-api
voxmasq backend set voxtral-api
```

Switch back to local inference with `voxmasq backend set voxtral-local` if you
installed the full package. To choose another microphone:

```sh
voxmasq microphone list
voxmasq microphone set
```

CLI configuration changes persist and apply immediately when the service is idle.
During a recording, configuration commands report busy; finish the recording and
run the command again. Switching to the API releases the local worker and its GPU
memory.

Settings live in `~/.config/voxmasq/config.toml`, or under `XDG_CONFIG_HOME` when
set. Restart the service after editing the file by hand.

```toml
backend = "voxtral-local"
microphone = "auto"
output = "keymasq"

[backends.voxtral-local]
chunk_ms = 160
threads = 4

[backends.voxtral-api]
api_key_file = "~/.config/voxmasq/credentials/voxtral-api"

[keymasq]
ordered = true
```

See the [example configuration](examples/config.toml) for more settings. Use
`output = "stdout"` to print transcripts instead of typing through Keymasq.

### Release GPU memory while idle

To unload the local model after five idle minutes:

```sh
voxmasq backend configure voxtral-local --set idle_timeout_seconds 300
```

The default is `0`, which keeps the model loaded after the first dictation. The
idle timeout starts once recognition and typing finish. The next recording
captures audio immediately and buffers it in RAM while the model reloads. You
can speak and release the hotkey normally; text arrives after loading. Cancelling
discards the buffered audio.

### Correct names and spellings

Add a vocabulary mapping or train one interactively:

```sh
voxmasq vocabulary add "key mask" "Keymasq"
voxmasq vocabulary teach "Keymasq"
```

Training uses the running daemon. It collects repeated phrases and a sentence,
lets you mark incorrect words, and previews corrections before saving. Mappings
live in `~/.config/voxmasq/vocabulary.toml` and apply to the next dictation.
See [vocabulary and training](docs/vocabulary.md) for matching rules and controls.

### Desktop notifications

The daemon shows notifications when listening, finishing, finished, cancelled, or
in error. Updates replace the previous notification and contain no transcript
text. Nix includes `notify-send`; your desktop notification service handles display.

To disable notifications, add this to your configuration and restart the service:

```toml
[notifications]
enabled = false
```

## Audio, transcripts, and credentials

Local inference runs on your machine. The hosted backend sends audio to Mistral
during dictation. Voxmasq does not save audio to disk.

Normal logs contain state and timing information, not transcripts. Stdout mode
prints transcripts, so using it under systemd puts text in the journal.

API key entry uses a hidden prompt and stores the key in a separate credential
file readable and writable only by your user. Keep keys out of CLI arguments,
TOML values, and the repository. The `api_key_file` setting stores only the path.
`MISTRAL_API_KEY` overrides that file when set in the daemon's environment; setting
it in a terminal does not update an existing systemd service. The credential file
is usually simpler for service use.

## Development

```sh
nix develop
nix flake check
nix build . .#api
```

Automated checks require no GPU, microphone, Keymasq session, or API credentials.
CI runs the checks and builds both package variants. The supported build platform
is `x86_64-linux`.

Local inference has been tested on NixOS with an AMD RX 7900 XT using RADV.
NVIDIA Vulkan support has not yet been validated with Voxmasq.

- [Architecture and adding a backend](docs/architecture.md)
- [Validation and host tests](docs/validation.md)

## License

Voxmasq is [MIT licensed](LICENSE). See [third-party sources and
licenses](THIRD_PARTY.md) for the local model and dependencies.
