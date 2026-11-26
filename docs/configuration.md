# Configuration

Settings live in `~/.config/voxmasq/config.toml`, or under `XDG_CONFIG_HOME`
when set. [Instructions](instructions.md) are tables in `instructions.toml`
beside it, which Voxmasq creates with the ones it ships when it is missing,
and vocabulary is `vocabulary.toml`. The
[example configuration](../examples/config.toml) lists every key with its
default.

Change settings with the CLI or edit the file. Both apply to the running
service without a restart:

- CLI commands validate each change, save it, and apply it. During a
  recording they report busy. They keep the comments, order, and layout of
  your file, and write only what you chose, not the defaults.
- A saved `config.toml` applies as soon as the service is idle, and a
  notification says Settings loaded. An invalid file keeps the settings in
  use and the notification names the problem. A change that leaves the
  backend alone, such as another correction model, keeps a loaded local model
  loaded.
- `instructions.toml` and `vocabulary.toml` apply to the next dictation when saved.

```sh
voxmasq settings             # every setting in use, with defaults marked
voxmasq instructions list    # every instruction, what to say, what it does
```

`voxmasq settings` prints TOML, so a line from it can go into `config.toml`
as it is. Settings given to `voxmasq daemon` on the command line, such as
`--output stdout`, hold whatever the file says.

## Backend and microphone

```sh
voxmasq backend list
voxmasq backend configure qwen-local
voxmasq backend set qwen-local
voxmasq microphone list
voxmasq microphone set
```

The default and `#qwen-cuda` packages select `qwen-local` by default, and the
`#api` package `voxtral-api`. Switching to a hosted backend releases the local worker and its
GPU memory. See [CLI configuration commands](cli.md#configuration-commands)
for every backend's settings and [backends](backends.md) for access and
pricing.

## Unload the model while idle

The local model loads on the first dictation and stays loaded by default. To
release GPU memory after five idle minutes:

```sh
voxmasq backend configure qwen-local --set idle_timeout_seconds 300
```

The timeout starts once recognition, correction, and output finish. The next
recording captures audio immediately and buffers it in RAM while the model
reloads, and the overlay shows Loading model. Speak and release the hotkey
normally; text arrives after loading. Cancelling discards the buffered audio.

## Qwen models

`qwen-local` runs Qwen3-ASR 1.7B on a GPU and 0.6B on the CPU. With
`model` and `device` on `auto`, it takes a GPU when the worker finds one, then
1.7B on the GPU and 0.6B on the CPU:

```sh
voxmasq backend configure qwen-local --set device cpu --set model 0.6b
voxmasq backend configure qwen-local --set threads 4
voxmasq doctor
```

`device` is `auto`, `gpu`, or `cpu`, and `model` is `auto`, `1.7b`, or
`0.6b`. Without a GPU, `auto` needs 0.6B and reports an error if it is
missing. Set `model = "1.7b"` to run 1.7B on the CPU anyway, which lags
seconds behind speech. `threads` is the number of CPU threads, and 0, the
default, uses half the hardware threads. `doctor` prints the `device` and
`model` that `qwen-local` would load. See
[models and devices](backends.md#models-and-devices) for the speed and
accuracy of each.

The default package installs 1.7B and `#qwen-small` 0.6B. To install both,
set `services.voxmasq.qwenModels = [ "1.7b" "0.6b" ];` in the NixOS or Home
Manager module, or use the package function:

```nix
inputs.voxmasq.packages.x86_64-linux.default.withModels [ "1.7b" "0.6b" ]
```

A build from source installs no models yet. Put each model in a folder named
as the `model` setting, with its decoder GGUF and its `mmproj-*` encoder GGUF,
such as `Qwen3-ASR-1.7B-Q8_0.gguf` and `mmproj-Qwen3-ASR-1.7B-bf16.gguf` from
[ggml-org/Qwen3-ASR-1.7B-GGUF](https://huggingface.co/ggml-org/Qwen3-ASR-1.7B-GGUF)
in `1.7b`, or the 0.6B files from
[ggml-org/Qwen3-ASR-0.6B-GGUF](https://huggingface.co/ggml-org/Qwen3-ASR-0.6B-GGUF)
in `0.6b`. Point `VOXMASQ_QWEN_MODELS` at the folder above them in the
service's environment, for example with
`systemctl --user edit voxmasq.service`:

```ini
[Service]
Environment=VOXMASQ_QWEN_MODELS=%h/.local/share/voxmasq/models
```

## Credentials

Hosted backends prompt for their API key with hidden input and store it in a
private file under `~/.config/voxmasq/credentials/`, mode 600. The
`api_key_file` setting stores only the path. `MISTRAL_API_KEY`,
`META_API_KEY`, `INWORLD_API_KEY`, `AI_GATEWAY_API_KEY`, and `OPENAI_API_KEY`
override their backend's file when set in the daemon's environment; setting one in a terminal
does not reach an existing systemd service, so the credential file is usually
simpler. Keep keys out of CLI arguments, TOML values, and repositories.

## Correction

```toml
[correction]
enabled = true # false types text live while you speak instead
engine = "pi" # or "claude" or "codex"
# model = "openai-codex/gpt-6.1-sol" # claude default: "claude-sonnet-5-5", codex: "gpt-6.1-sol"
reasoning = "low"
```

The correction pass is on by default and uses pi with GPT-6.1 Sol. Change it
without opening the file:

```sh
voxmasq correction show
voxmasq correction set --engine codex
voxmasq correction set --model gpt-6.1-terra --reasoning low
voxmasq correction set --model default    # back to the engine's default
voxmasq correction off                    # type live instead
```

A model and reasoning level belong to their engine, so `--engine` starts the
new engine with its own defaults unless you name them in the same command.
See [the correction pass](correction.md) to choose a model for the login you
have, for every key, and for cost and privacy. Test it with
`voxmasq correct "the draft I want to check"`.

## Overlay

```toml
[overlay]
enabled = true
style = "pill" # pill, wave, orb, or caption
position = "bottom" # or top
margin = 48 # pixels from the screen edge
```

The overlay runs as a separate process, started on the first recording. It
needs PyGObject, GTK 4, and gtk4-layer-shell, which the Nix packages include
and other installs take from the system. It needs a compositor with wlr-layer-shell, such as Hyprland, Sway,
niri, or KDE; GNOME does not support it. On Hyprland, add
`layerrule = blur, voxmasq` for a blurred background. Preview a style without
recording with `voxmasq overlay --style wave`. If the overlay cannot start,
dictation continues without it.

## Notifications

The daemon shows desktop notifications when listening, finishing, finished,
cancelled, or in error. While the overlay runs, it replaces all but error
notifications. Notifications never contain transcript text. To turn them off:

```toml
[notifications]
enabled = false
```

## Output

`[keymasq]` controls how the final text reaches applications: `insert`
(`paste`, `type`, or `clipboard`), `paste_shortcut`, `paste_settle_ms`, and
`trailing_space`. `output = "stdout"` at the top level prints transcripts
instead; under systemd that puts them in the journal. See
[paste and typing](keymasq.md#paste-and-typing).
