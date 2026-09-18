# Voxmasq

Hold a key, speak, and text appears in the focused app.

Voxmasq is streaming speech-to-text for Linux. Words show up while you talk,
not after you stop. Run Voxtral Mini Realtime 4B locally on a Vulkan GPU, or
send audio to Mistral's Voxtral API, Meta's Muse Voice Transcribe API, or
Inworld's STT API.

Typing into applications goes through [Keymasq](https://github.com/nyrda/keymasq).
The global hold-to-talk hotkey does too. Every Linux dictation tool needs
something that injects text. Others use ydotool or wtype. Keymasq types Unicode
correctly, queues playback on a FIFO so overlapping output waits its turn, and
works on Wayland and X11. The terminal demo is still the full recognition
pipeline. It prints text instead of typing it.

## Demo

Real dictation into Neovim, holding the push-to-talk key.

![Voxmasq typing dictated text into Neovim as it is spoken](assets/demo.gif)

| Backend | Runs on | Needs |
| --- | --- | --- |
| `voxtral-local` | Your machine, using Voxtral Mini Realtime 4B with Q4_K weights | A working Vulkan GPU driver |
| `voxtral-api` | Mistral's hosted Voxtral realtime endpoint | A Mistral API key and internet access |
| `muse-api` | Meta's Muse Voice Transcribe endpoint | A Meta API key and internet access |
| `inworld-api` | Inworld STT-1 realtime endpoint | An Inworld API key with STT access and internet access |

Local inference loads the model on first dictation and keeps it in memory between
recordings by default. The API-only package has no local model or inference
runtime.

The local Voxtral model is natively multilingual. It transcribes English, Chinese, Hindi,
Spanish, Arabic, French, Portuguese, Russian, German, Japanese, Korean, Italian,
and Dutch.

## Requirements

| You need | Notes |
| --- | --- |
| x86_64 Linux and PipeWire | No aarch64 package |
| Nix with flakes | First local install builds the Vulkan runtime and downloads a 2.34 GiB Q4_K model |
| Vulkan GPU, about 2.8 GiB VRAM | Tested on NixOS with an AMD RX 7900 XT using RADV. NVIDIA is untested. No CPU fallback |
| Keymasq 0.20.0 or newer | Required to type into apps and for global hotkeys |
| A Mistral, Meta, or Inworld API key | For the corresponding hosted backend |

Nix is the installer. There are no deb, AUR, or Flatpak packages: Nix pins
the Python environment, builds the Vulkan runtime with the maintained
voxtral.cpp patches, fetches the model with a fixed checksum, and provides
the PipeWire tools, `notify-send`, and the systemd unit.

If you do not have Nix yet, install it from the
[Nix download page](https://nixos.org/download/). Enable flakes by adding this
line to `~/.config/nix/nix.conf` if it is not already there:

```
experimental-features = nix-command flakes
```

## Install and try it

For local inference and API support:

```sh
nix profile add github:nyrda/voxmasq
```

Nix sets up the Python environment, builds the Vulkan runtime, and downloads the
pinned 2.34 GiB Q4_K model. The first build can take several minutes. Later
launches reuse the built runtime and downloaded model.

To download the prebuilt runtime instead of compiling it, answer yes when Nix
asks to trust the flake's `nyrda.cachix.org` cache, or enable it beforehand:

```sh
nix run nixpkgs#cachix -- use nyrda
```

The cache holds CI builds of this repository. The model always comes from
Hugging Face and is verified against its pinned checksum. Without the cache,
everything builds from source with the same result.

For API use only, without local inference dependencies:

```sh
nix profile add github:nyrda/voxmasq#api
```

On NixOS or Home Manager, import the flake's module and set
`services.voxmasq.enable = true` instead; it installs the package and the user
service declaratively. See
[NixOS and Home Manager](docs/cli.md#nixos-and-home-manager).

To try without installing:

```sh
nix run github:nyrda/voxmasq -- doctor
nix run github:nyrda/voxmasq -- demo
nix run github:nyrda/voxmasq#api -- demo --backend voxtral-api
```

The first local run still builds the Vulkan runtime and downloads the pinned
2.34 GiB model, so it takes as long as installing. `nix profile add` keeps
the command and user service on your `PATH`; `nix run` installs nothing.

Both packages provide the same `voxmasq` command and user service. After
installing either variant, choose your backend and microphone, then test
dictation in the terminal:

```sh
voxmasq setup
voxmasq demo
```

Setup prompts for an API key if you choose a hosted backend. In the demo,
Enter starts and stops recording, and `q` quits while idle. Ctrl+C finishes the
current recording and exits; a second Ctrl+C cancels. The demo uses the same
recording pipeline as the service. It does not need Keymasq.

## Type into applications

To type into the focused application you need Keymasq running. The global
push-to-talk hotkey is bound there too.

Install and start [Keymasq 0.20.0 or newer](https://github.com/nyrda/keymasq)
so its daemon and user session are running. Then start the Voxmasq service:

```sh
systemctl --user link ~/.nix-profile/share/systemd/user/voxmasq.service
systemctl --user daemon-reload
systemctl --user enable --now voxmasq.service
voxmasq doctor
```

`voxmasq doctor` validates the selected backend's configuration, including its
credentials, then always prints a JSON report checking that `pw-record` and
`pw-dump` are on `PATH`, that a Vulkan device is available when `voxtral-local`
is selected, and that Keymasq answers when output is `keymasq`. Doctor does not
type, load the model, or call the API. Exit status 0 means every check passed;
a nonzero status means something failed, and the report's `error` field says what.

The `link` step is needed because the user manager does not always search the
Nix profile's unit directory. See [service](docs/cli.md#service) for custom
profile overrides.
`voxmasq setup` saves configuration; it does not enable the service.
With the NixOS or Home Manager module, skip the `systemctl` lines; the module
links and enables the service.

Setup installs a Voxmasq superkey in Keymasq. In your Keymasq profile, select
the key or button you want, choose Super Keys in the action picker, and select
Voxmasq. Hold it to dictate; release it to finish typing. The superkey runs
`voxmasq start` on press and `voxmasq stop --wait` on release, so you do not add
`--wait` yourself for that binding.

You choose the binding and profile. See [Keymasq setup](docs/keymasq.md#push-to-talk)
for the superkey definition and other recording controls.

| Command | Action |
| --- | --- |
| `voxmasq start` | Start recording |
| `voxmasq stop` | Stop recording and finish recognition and typing |
| `voxmasq toggle` | Start or stop recording |
| `voxmasq cancel` | Discard pending dictation; already typed text remains |
| `voxmasq status` | Show the current state |

Text goes to whichever application has focus when Keymasq types it. Voxmasq
does not switch or pin focus. Line breaks and tabs become spaces. Recordings
stop automatically after 60 seconds. Use `voxmasq stop --wait` from a script
when you need to wait for recognition and typing without the hotkey.

See [Keymasq connection and bindings](docs/keymasq.md) for setup details and
[CLI and service](docs/cli.md) for recording controls, logs, upgrades, and
removal. The demo and service cannot run at the same time. Before returning to
the demo, stop the service with `systemctl --user stop voxmasq.service`.

## Limits

- Recordings stop automatically after 60 seconds. There is no continuous
  meeting mode.
- Line breaks and tabs become spaces before typing.
- Completed Keymasq dictation gets one trailing space unless it already ends
  in whitespace; disable with `trailing_space = false` under `[keymasq]`.
- Muse and Inworld revise earlier words through Backspace corrections. Keep
  focus and the cursor at the dictation's end until playback finishes, and do
  not edit mid-dictation. Stdout prints only their final transcript.
- `cancel` discards pending text; already typed text remains.
- Hosted backends upload audio to Mistral, Meta, or Inworld during dictation
  and bill that provider account. Local inference keeps audio on your machine.
  See [backends](docs/backends.md) for access, pricing, and privacy notes.

## Configuration

List backends, configure one, and select it:

```sh
voxmasq backend list
voxmasq backend configure voxtral-api
voxmasq backend set voxtral-api
```

For Muse, use `voxmasq backend configure muse-api`, then
`voxmasq backend set muse-api`. Muse defaults to 24 kHz audio in 80 ms chunks.
All hosted backends record while connecting, then send the buffered opening audio.
They keep no idle connection and send no idle silence.

For Inworld, use `voxmasq backend configure inworld-api`, then
`voxmasq backend set inworld-api`. It uses 16 kHz audio with 80 ms chunks.

Muse and Inworld type partial transcripts immediately through Keymasq. Revisions
send Backspaces followed by replacement text in one ordered macro. Keep focus and
the cursor at the dictation's end, and finish dictation before editing yourself.
Voxmasq does not detect independent cursor movement or typing. In stdout mode,
these backends print the final transcript once, since pipes cannot erase text.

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
set. Restart the service after editing the file by hand. See the
[example configuration](examples/config.toml) for the full set of keys. Use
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

Local inference runs on your machine. Hosted backends upload audio to the selected
provider, Mistral, Meta, or Inworld, during dictation. Voxmasq does not save audio to disk.
See [backends](docs/backends.md) for per-backend access, pricing, and privacy notes.

Normal logs contain state and timing information, not transcripts. Stdout mode
prints transcripts, so using it under systemd puts text in the journal.

API key entry uses a hidden prompt and stores the key in a separate credential
file readable and writable only by your user. Keep keys out of CLI arguments,
TOML values, and the repository. The `api_key_file` setting stores only the path.
`MISTRAL_API_KEY`, `META_API_KEY`, or `INWORLD_API_KEY` overrides its backend's file when set in
the daemon's environment. Setting it in a terminal does not update an existing systemd service. The credential file
is usually simpler for service use.

## Development

```sh
nix develop
nix flake check
nix build . .#api
```

Automated checks require no GPU, microphone, Keymasq session, or API credentials.
CI runs the checks, builds the Vulkan runtime and the API-only package, and
evaluates the full package without downloading the model. The supported build
platform is `x86_64-linux`.

Local inference has been tested on NixOS with an AMD RX 7900 XT using RADV.
NVIDIA Vulkan support has not yet been validated with Voxmasq.

## Documentation

- [CLI and service](docs/cli.md)
- [Keymasq connection and bindings](docs/keymasq.md)
- [Backends, access, and privacy](docs/backends.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Vocabulary and training](docs/vocabulary.md)
- [Architecture and adding a backend](docs/architecture.md)
- [Validation and host tests](docs/validation.md)

## License

Voxmasq is [MIT licensed](LICENSE). See [third-party sources and
licenses](THIRD_PARTY.md) for the local model and dependencies.
