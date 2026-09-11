# Voxmasq

Streaming dictation for Linux. Two backends, one CLI and one systemd user service:

- **`voxtral-local`** runs Voxtral Mini Realtime 4B locally with Q4_K weights and
  Vulkan. The model loads on first dictation and stays loaded between recordings
  by default.
- **`voxtral-api`** uses Mistral's hosted Voxtral realtime endpoint. No local model
  or inference GPU memory is needed.

Voxmasq types through an existing Keymasq session, or prints text in a terminal.
You choose your own hotkeys. Voxmasq never creates Keymasq profiles, changes
bindings, grabs devices, or starts Keymasq services.

## Requirements

- Linux on x86_64, Nix, and PipeWire.
- **Keymasq 0.20.0 or newer**, with its daemon and user session running, for typing
  into applications. The terminal demo works without Keymasq.
- A working Vulkan GPU driver for `voxtral-local`, or a Mistral API key for
  `voxtral-api`.

Local inference is tested on AMD RX 7900 XT with RADV. NVIDIA Vulkan support has
not yet been validated with Voxmasq.

## Install

From this checkout, install the full package:

```sh
nix profile add .
voxmasq setup
systemctl --user daemon-reload
systemctl --user enable --now voxmasq.service
```

Nix builds the Vulkan runtime and downloads the pinned 2.34 GiB Q4_K model.
No manual model download or Python environment setup is needed. The first build
can take several minutes; subsequent launches reuse it.

For API use without the local inference dependencies, install this alternative:

```sh
nix profile add .#api
voxmasq setup
```

Install one package variant at a time. Both provide `voxmasq` and its user service.
Setup only configures Voxmasq's backend, microphone, and credentials. Starting or
enabling the service is a separate user action.

Tested on x86_64 NixOS with PipeWire and an AMD RX 7900 XT using RADV. Local mode
requires a working host Vulkan driver. The package includes the inference runtime,
not a replacement graphics driver. API mode needs no Vulkan device.

## Dictate

```sh
voxmasq start
voxmasq stop
```

Bind those commands, or `voxmasq toggle`, in Keymasq however you prefer.
`voxmasq cancel` discards pending dictation. `voxmasq status` shows whether the
service is recording, flushing, or idle. `stop --wait` waits for recognition and
text output to finish. Recordings stop automatically after 60 seconds.

Use the terminal demo before setting up typing:

```sh
nix run . -- demo
nix run .#api -- demo
```

Enter starts/stops recording. `q` quits while idle. Ctrl+C flushes and exits;
a second Ctrl+C cancels. The demo uses the same inference and recording pipeline
as the service. Shut down the service first if it is running:

```sh
voxmasq shutdown
```

## Configure

```sh
voxmasq backend list
voxmasq backend configure voxtral-api
voxmasq backend set voxtral-api
voxmasq backend set voxtral-local
voxmasq microphone list
voxmasq microphone set
```

Backend selection persists. If the service is running and idle, changes apply
immediately. Switching to `voxtral-api` releases the local worker and its GPU
memory. An active recording must finish before configuration changes apply.

Settings live in `~/.config/voxmasq/config.toml`, respecting `XDG_CONFIG_HOME`:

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

API key entry uses a hidden prompt and a separate mode-600 credential file.
`MISTRAL_API_KEY` overrides the file when present in the process environment.
Keys never belong in CLI arguments, TOML values, the repository, or the Nix store.
The key-file path is a supported configuration value.

Both backends emit text as it arrives. Normal logs contain state and timing
information, not transcripts. Audio is not saved. Stdout mode deliberately prints
transcripts, so running that mode under systemd puts text into its journal.
Hosted audio is sent to Mistral only during active dictation; provider retention
settings are managed in the user's Mistral account.

## Local idle timeout

To release GPU memory after five idle minutes:

```sh
voxmasq backend configure voxtral-local --set idle_timeout_seconds 300
```

Daemon startup leaves the model unloaded. The default is `0`, which keeps the
model loaded after the first dictation. The timeout starts after the
backend becomes idle, including completion of pending typing. Recording after
unloading captures audio immediately and buffers it in RAM while the model
reloads. You can speak and release the hotkey normally; text arrives after loading.
Cancel discards buffered audio. No audio is written to disk.

## Vocabulary

Correct recurring names and spellings with a mapping or guided training:

```sh
voxmasq vocabulary add "key mask" "Keymasq"
voxmasq vocabulary teach "Keymasq"
```

Training collects repeated phrases and a sentence, lets you mark the incorrect
words, and previews corrections before saving. Mappings live in
`~/.config/voxmasq/vocabulary.toml` and apply to the next dictation.
See [vocabulary and training](docs/vocabulary.md) for matching rules and controls.

## Notifications

The daemon shows desktop notifications for Listening, Finishing, Finished,
Cancelled, and errors. Updates replace the previous notification and contain no
transcript text. Nix includes `notify-send`; your desktop notification service
handles display. Notifications are enabled by default. To disable them, add this
to your configuration and restart the service:

```toml
[notifications]
enabled = false
```

## Documentation

- [CLI and service](docs/cli.md)
- [Vocabulary and training](docs/vocabulary.md)
- [Keymasq connection and user-owned bindings](docs/keymasq.md)
- [Architecture and adding a backend](docs/architecture.md)
- [Validation and measured performance](docs/validation.md)
- [Third-party sources and licenses](THIRD_PARTY.md)

## Development

```sh
nix develop
nix flake check
nix build . .#api
```

Automated checks require no GPU, microphone, Keymasq session, or API credentials.
See the validation guide for explicit host tests. CI builds both package variants
and runs the checks. The supported build platform is currently `x86_64-linux`.

MIT license. Local model and dependency licenses are listed separately above.
