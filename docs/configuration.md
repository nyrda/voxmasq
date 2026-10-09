# Configuration

Settings live in `~/.config/voxmasq/config.toml`, or under `XDG_CONFIG_HOME`
when set. Spoken instructions are files in the `instructions` folder beside it,
and vocabulary is `vocabulary.toml`. The
[example configuration](../examples/config.toml) lists every key with its
default.

CLI configuration commands validate each change, save it, and apply it to an
idle service immediately; during a recording they report busy. After editing
`config.toml` by hand, restart the service with
`systemctl --user restart voxmasq.service`. Instruction and vocabulary files
apply to the next dictation when saved.

## Backend and microphone

```sh
voxmasq backend list
voxmasq backend configure qwen-local
voxmasq backend set qwen-local
voxmasq microphone list
voxmasq microphone set
```

Each package selects its local backend by default: `qwen-local` in the default
and `#qwen-cuda` packages, and `voxtral-local` in `#voxtral`. The `#api` package defaults to
`voxtral-api`. Switching to a hosted backend releases the local worker and its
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

## Credentials

Hosted backends prompt for their API key with hidden input and store it in a
private file under `~/.config/voxmasq/credentials/`, mode 600. The
`api_key_file` setting stores only the path. `MISTRAL_API_KEY`,
`META_API_KEY`, `INWORLD_API_KEY`, and `AI_GATEWAY_API_KEY` override their
backend's file when set in the daemon's environment; setting one in a terminal
does not reach an existing systemd service, so the credential file is usually
simpler. Keep keys out of CLI arguments, TOML values, and repositories.

## Correction

```toml
[correction]
enabled = true # false types text live while you speak instead
engine = "pi" # or "claude"
# command = "/absolute/path/to/pi"
# model = "openai-codex/gpt-6.1-sol"
# reasoning = "low"
fast = true # pi with OpenAI models only: priority tier
timeout_seconds = 20
batch_seconds = 30
```

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | Correct after stop; `false` types text live through Keymasq instead |
| `engine` | `"pi"` | `pi` or `claude`. Neither is packaged; install and log in yourself |
| `command` | engine name | Executable to run; set an absolute path if the service cannot find it |
| `model` | `openai-codex/gpt-6.1-sol` for pi, `claude-opus-5-5` for Claude | Any model the engine accepts |
| `reasoning` | `low` | pi: `off`, `minimal`, `low`, `medium`, `high`. Claude: `low`, `medium`, `high`, `max` |
| `fast` | `true` | pi with OpenAI models only: request the priority service tier; other providers are unaffected |
| `timeout_seconds` | `20` | 1 to 300. On timeout the uncorrected draft is delivered |
| `batch_seconds` | `30` | Voxtral backends only: correct finished sentences while you keep talking; `0` waits for stop |

The session starts with the recording, so engine startup and login overlap
your speech. The systemd service must find the engine on its `PATH`; see
[foreground operation](cli.md#foreground-operation) if it does not. Test the
pass with `voxmasq correct "the draft I want to check"`. See
[architecture](architecture.md#correction-pass) for the protocol and
[troubleshooting](troubleshooting.md#correction-skipped-or-uncorrected) when
it is skipped.

## Overlay

```toml
[overlay]
enabled = true
style = "pill" # pill, wave, orb, or caption
position = "bottom" # or top
margin = 48 # pixels from the screen edge
```

The overlay runs as a separate `voxmasq-overlay` process, started on the first
recording. It needs a compositor with wlr-layer-shell, such as Hyprland, Sway,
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
