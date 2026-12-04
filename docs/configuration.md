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
voxmasq microphone level
```

`backend list` names each backend's model and whether it has a key. The
settings app's Transcription page shows the same, with the microphone's level
first.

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

Voxmasq downloads the models itself, from
[ggml-org/Qwen3-ASR-1.7B-GGUF](https://huggingface.co/ggml-org/Qwen3-ASR-1.7B-GGUF)
and [ggml-org/Qwen3-ASR-0.6B-GGUF](https://huggingface.co/ggml-org/Qwen3-ASR-0.6B-GGUF)
at pinned revisions, and checks each file's SHA-256 before the model counts as
installed. Every package and a build from source work the same way.

```sh
voxmasq model list              # models, setups, and what qwen-local uses
voxmasq model download 0.6b     # 1.2 GB, run again to resume
voxmasq model download 1.7b     # 2.8 GB
voxmasq model use small-cpu     # select qwen-local with a setup, downloading as needed
voxmasq model verify 1.7b       # hash the installed files again
voxmasq model remove 0.6b
```

The three setups that `voxmasq setup` and `voxmasq model use` offer set
`model` and `device`:

| Setup | `model` | `device` | Download |
| --- | --- | --- | --- |
| `large-gpu` | `1.7b` | `gpu` | 2.8 GB |
| `small-gpu` | `0.6b` | `gpu` | 1.2 GB |
| `small-cpu` | `0.6b` | `cpu` | 1.2 GB |

Models go to `~/.local/share/voxmasq/models`, or under `XDG_DATA_HOME` when
set, one folder per model named as the `model` setting. A download first
checks the free space, then fetches into a hidden folder beside them and
renames it into place once every file matched its checksum. Ctrl+C, a lost
connection, or a crash keeps what arrived, and the next download resumes it.
Only one process downloads or removes a model at a time. `HF_ENDPOINT` names a
Hugging Face mirror, and the usual `https_proxy` and `no_proxy` variables
apply.

The service notices a model that was downloaded or removed without a
restart: a missing model it was waiting for loads, `auto` takes 1.7B once it
arrives on a GPU, and removing the model in use reports an error. `remove`
refuses the model that the settings use, unless `--force`. With `model` on
`auto`, that is every model `auto` may pick on the configured `device`.

`VOXMASQ_QWEN_MODELS` replaces the models folder, for development and tests.

## Credentials

Hosted backends prompt for their API key with hidden input and store it in a
private file under `~/.config/voxmasq/credentials/`, mode 600. The
`api_key_file` setting stores only the path. `MISTRAL_API_KEY`,
`META_API_KEY`, `INWORLD_API_KEY`, `AI_GATEWAY_API_KEY`, and `OPENAI_API_KEY`
override their backend's file when set in the daemon's environment; setting one in a terminal
does not reach an existing systemd service, so the credential file is usually
simpler. Keep keys out of CLI arguments, TOML values, and repositories.

`voxmasq backend remove-key NAME`, or Remove Key on the settings app's
Transcription page, deletes the key file Voxmasq saved and the `api_key_file`
that names it. It refuses the backend in use unless forced, and leaves a key
file of your own and the environment alone.

## Correction

```toml
[correction]
enabled = true # false types text live while you speak instead
engine = "pi" # or "claude" or "codex"
# model = "openai-codex/gpt-6.1-terra" # claude default: "claude-sonnet-5-5", codex: "gpt-6.1-terra"
reasoning = "low"
```

The correction pass is on by default and uses pi with GPT-6.1 Terra. Change it
without opening the file:

```sh
voxmasq correction show
voxmasq correction set --engine codex
voxmasq correction set --model gpt-6.1-sol --reasoning low
voxmasq correction set --model default    # back to the engine's default
voxmasq correction off                    # type live instead
```

The settings app's Correction page does the same: the switch, the engine,
which says whether each is installed, the model, and the speed where it
applies, and Check correction, which corrects a short sentence as `voxmasq
correction check` does.

A model and reasoning level belong to their engine, so `--engine` starts the
new engine with its own defaults unless you name them in the same command.
See [the correction pass](correction.md) to choose a model for the login you
have, for every key, and for cost and privacy. Test it with
`voxmasq correct "the draft I want to check"`.

## Overlay

```sh
voxmasq output set --overlay-position top
voxmasq output set --no-overlay
```

```toml
[overlay]
enabled = true
position = "bottom" # or top
margin = 48 # pixels from the screen edge
```

The overlay is a small native `voxmasq-overlay` process that runs only while
a recording is on screen: it starts with the recording and exits once the
result has faded out. It draws its text in Inter, which the Nix packages and
the AppImage include beside the binary. Other installs use the system's Inter
package or fall back to fontconfig's default sans-serif font. It needs a
compositor with wlr-layer-shell, such as Hyprland, Sway, niri, or KDE. GNOME
does not support it. On Hyprland, add `layerrule = blur, voxmasq` for a
blurred background. Preview it without recording with `voxmasq overlay`. If
the overlay cannot start, dictation continues without it and notifications
take over. Older configuration files with a `style` key still load, and the
key is ignored.

## Notifications

The daemon shows desktop notifications when listening, finishing, finished,
cancelled, or in error. While the overlay runs, it replaces all but error
notifications. Notifications never contain transcript text. To turn them off,
run `voxmasq output set --no-notifications`, or set:

```toml
[notifications]
enabled = false
```

## Output

`[keymasq]` controls how the final text reaches applications: `insert`
(`paste`, `type`, or `clipboard`), `paste_shortcut`, `paste_settle_ms`, and
`trailing_space`. `voxmasq output set` and the settings app's Output page
change `insert`, `paste_shortcut`, and `trailing_space`, and the overlay and
notifications, see [output commands](cli.md#output-commands). A paste shortcut
is modifiers and a key, such as `ctrl+shift+v`, with modifiers such as `ctrl`,
`shift`, `alt`, or `super`. `output = "stdout"` at the top level prints transcripts
instead; under systemd that puts them in the journal. See
[paste and typing](keymasq.md#paste-and-typing).
