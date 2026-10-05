# Voxmasq

Hold a key, speak, release, and the text is pasted into the focused app.

Voxmasq is streaming speech-to-text for Linux. Recognition runs while you talk,
and a small overlay shows the live draft. When you release the key, an optional
correction pass fixes misheard words and names, then the final text is pasted
once. With correction off, words are typed into the app while you talk instead.
Run Voxtral Mini Realtime 4B locally on a Vulkan GPU, or send audio to
Mistral's Voxtral API, Meta's Muse Voice Transcribe API, Inworld's STT API, or a
streaming model through Vercel AI Gateway.

Tell Voxmasq what to do with the text as you dictate. End with "send" to press
Enter, or start with your own "in guild chat" to run a saved Keymasq macro
first. Voxmasq removes these [spoken instructions](#spoken-instructions) from
the text and acts on them.

Pasting and typing into applications go through
[Keymasq](https://github.com/nyrda/keymasq). The global hold-to-talk hotkey
does too. With correction on, Voxmasq copies the final text to the clipboard,
then Keymasq presses a paste shortcut or types the text. With correction off,
Keymasq types text as it is recognized. Keymasq types Unicode correctly and
queues playback on a FIFO so overlapping output waits its turn. The terminal
demo is still the full recognition and correction pipeline. It prints text
instead of pasting or typing it.

## Backends

| Backend | Runs on | Needs |
| --- | --- | --- |
| `voxtral-local` | Your machine, using Voxtral Mini Realtime 4B with Q4_K weights | A working Vulkan GPU driver |
| `qwen-local` | Your machine, using Qwen3-ASR 1.7B through ROCm (optional `#qwen` package) | A wave32 AMD GPU with ROCm |
| `voxtral-api` | Mistral's hosted Voxtral realtime endpoint | A Mistral API key and internet access |
| `muse-api` | Meta's Muse Voice Transcribe endpoint | A Meta API key and internet access |
| `inworld-api` | Inworld STT-1 realtime endpoint | An Inworld API key with STT access and internet access |
| `vercel-api` | A streaming transcription model through Vercel AI Gateway, MAI-Transcribe-2-Streaming by default | A Vercel AI Gateway API key and internet access |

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
| Keymasq 0.20.0 or newer | Required to paste or type into apps and for global hotkeys |
| A Wayland session | Pasting corrected text copies it with the bundled `wl-clipboard` |
| A compositor with wlr-layer-shell | For the overlay: Hyprland, Sway, niri, or KDE. GNOME does not support it. Optional |
| pi or Claude Code, logged in | For the correction pass. Optional; not packaged |
| A Mistral, Meta, Inworld, or Vercel AI Gateway API key | For the corresponding hosted backend |

Nix is the installer. There are no deb, AUR, or Flatpak packages: Nix pins
the Python environment, builds the Vulkan runtime with the maintained
voxtral.cpp patches, fetches the model with a fixed checksum, and provides
the PipeWire tools, `wl-clipboard`, `notify-send`, the GTK 4 overlay, and the
systemd unit. It does not provide pi or Claude Code.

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

On an AMD RDNA 3 or newer GPU, the `#qwen` package additionally provides the
`qwen-local` backend. It builds the ROCm runtime and downloads the 4.7 GB
Qwen3-ASR 1.7B weights; see [backends](docs/backends.md#qwen-local):

```sh
nix profile add github:nyrda/voxmasq#qwen
voxmasq backend set qwen-local
```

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
recording pipeline as the service, including the overlay and correction pass.
It prints the uncorrected draft as `Draft: ...` on stderr and the final text on
stdout. `voxmasq demo --no-correction` skips correction and prints text as it
is recognized. The demo does not need Keymasq.

Correction is on by default and uses pi. Without pi or Claude Code installed
and logged in, dictation still works but delivers the uncorrected draft. See
[correct the transcript](#correct-the-transcript) to set it up, or turn it off
to type text live while you speak.

## Paste or type into applications

To paste or type into the focused application you need Keymasq running. The global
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
`pw-dump` are on `PATH`, that the correction engine and overlay are available
when enabled, that a Vulkan device is available when `voxtral-local` is
selected, that a ROCm GPU is available when `qwen-local` is selected, and that Keymasq answers when output is `keymasq`, plus `wl-copy` on
`PATH` when correction pastes the text. Doctor does not paste, load the model, or call the API or correction
engine. Exit status 0 means every check passed;
a nonzero status means something failed, and the report's `error` field says what.

The `link` step is needed because the user manager does not always search the
Nix profile's unit directory. See [service](docs/cli.md#service) for custom
profile overrides.
`voxmasq setup` saves configuration; it does not enable the service.
With the NixOS or Home Manager module, skip the `systemctl` lines; the module
links and enables the service.

Setup installs a Voxmasq superkey in Keymasq. In your Keymasq profile, select
the key or button you want, choose Super Keys in the action picker, and select
Voxmasq. Hold it to dictate; release it to finish. The superkey runs
`voxmasq start` on press and `voxmasq stop --wait` on release, so you do not add
`--wait` yourself for that binding.

You choose the binding and profile. See [Keymasq setup](docs/keymasq.md#push-to-talk)
for the superkey definition and other recording controls.

| Command | Action |
| --- | --- |
| `voxmasq start` | Start recording |
| `voxmasq stop` | Stop recording and finish recognition, correction, and pasting or typing |
| `voxmasq toggle` | Start or stop recording |
| `voxmasq cancel` | Discard the dictation; with correction on nothing is pasted, with live typing already typed text remains |
| `voxmasq status` | Show the current state |

With correction on, the default, nothing reaches the focused application while
you speak. After stop, Voxmasq copies the final text to the clipboard and
primary selection, then Keymasq presses Shift+Insert, which pastes in terminals
and most GUI apps. Set `insert = "type"` under `[keymasq]` to have Keymasq type
the text instead, `insert = "clipboard"` to only copy it, or change
`paste_shortcut`. See [paste and typing](docs/keymasq.md#paste-and-typing).

[Spoken instructions](#spoken-instructions) can press Enter after the text or
choose another mode for one dictation.

With correction off, Keymasq types text into the focused application as it is
recognized, and the clipboard is not used. See
[live typing](docs/keymasq.md#live-typing).

Text goes to whichever application has focus when Keymasq pastes or types it.
Voxmasq does not switch or pin focus. Line breaks and tabs become spaces.
Recordings stop automatically after 60 seconds. Use `voxmasq stop --wait` from
a script when you need to wait for recognition, correction, and output without
the hotkey.

While you record, an overlay at the bottom of the screen shows a waveform and
the latest draft words, then Correcting, then Pasted. With live typing it ends
with Typed. While a local model loads for the first dictation, it shows Loading
model; your speech is kept and transcribed once the model is ready. It never takes focus, and clicks pass through it. Preview it with `voxmasq overlay`. See
[the overlay](docs/architecture.md#overlay) for styles and compositor support.

See [Keymasq connection and bindings](docs/keymasq.md) for setup details and
[CLI and service](docs/cli.md) for recording controls, logs, upgrades, and
removal. The demo and service cannot run at the same time. Before returning to
the demo, stop the service with `systemctl --user stop voxmasq.service`.

## Spoken instructions

Say what to do with the text at the start or end of a dictation. Voxmasq
removes those words and acts on them. The correction pass tells instructions
apart from ordinary text, so "Send it to Anna." stays text while "Good
morning, send." presses Enter.

| Say | Where | Effect |
| --- | --- | --- |
| "send" | end | Press Enter after the text |
| "type", "type out" | start | Type instead of pasting |
| "copy", "to clipboard" | start | Only copy; send nothing to Keymasq |

Add your own as files in `~/.config/voxmasq/instructions/`, named after the
instruction. This `guild.toml` runs a saved Keymasq macro before the text, so
"in guild chat, good morning, send" posts to guild chat:

```toml
say = ["guild chat", "in guild chat"]
at = "start"
before = "<macro:Guild chat>"
```

Saved files apply to the next dictation without a restart. Instructions can
also add controls after the text, such as Shift+Enter for "new line", or
choose paste, typing, or clipboard only. See
[spoken instructions](docs/instructions.md) for every field, changing the
built-ins, examples, and how instructions are recognized.

## Limits

- Recordings stop automatically after 60 seconds. There is no continuous
  meeting mode.
- With correction on, text appears in the application only after you stop.
  The overlay shows the draft while you speak.
- Line breaks and tabs become spaces before pasting or typing.
- Completed Keymasq dictation gets one trailing space unless it already ends
  in whitespace; disable with `trailing_space = false` under `[keymasq]`.
- Pasting replaces your clipboard and primary selection with the dictation.
  It needs a Wayland session for `wl-copy`.
- [Spoken instructions](docs/instructions.md) need correction on. A recognized
  "send" presses Enter; if correction fails, configured phrases are matched
  exactly.
- With live typing, Muse, Inworld, and Vercel revise earlier words through Backspace
  corrections. Keep focus and the cursor at the dictation's end until playback
  finishes, and do not edit mid-dictation.
- The overlay needs a compositor with wlr-layer-shell. GNOME does not have it;
  dictation works without the overlay.
- `cancel` discards the dictation. With correction on nothing is pasted; with
  live typing, already typed text remains.
- Hosted backends upload audio to Mistral, Meta, Inworld, or Vercel and its
  model provider during dictation, and bill that provider account. Local inference keeps audio on your machine.
  See [backends](docs/backends.md) for access, pricing, and privacy notes.
- The correction pass sends the draft text, not audio, to the correction
  engine's provider. Turn it off to keep local transcripts on your machine.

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

For Vercel AI Gateway, use `voxmasq backend configure vercel-api`, then
`voxmasq backend set vercel-api`. The `model` setting picks a streaming model
and defaults to `microsoft/mai-transcribe-2-streaming`. Its protocol is beta.

Muse, Inworld, and Vercel revise earlier words while you speak. With correction on,
revisions update the draft in the overlay, and only the final transcript is
corrected and pasted. With live typing, Muse, Inworld, and Vercel type partial
transcripts immediately through Keymasq. Revisions send Backspaces followed by
replacement text in one ordered macro. Keep focus and the cursor at the
dictation's end, and finish dictation before editing yourself. Voxmasq does not
detect independent cursor movement or typing. In stdout mode, these backends
print the final transcript once, since pipes cannot erase text.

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
set, and spoken instructions in the `instructions` folder beside it. Restart the
service after editing `config.toml` by hand; instruction files apply when saved.
See the
[example configuration](examples/config.toml) for the full set of keys. Use
`output = "stdout"` to print transcripts instead of pasting or typing through Keymasq.

### Release GPU memory while idle

To unload the local model after five idle minutes:

```sh
voxmasq backend configure voxtral-local --set idle_timeout_seconds 300
```

The default is `0`, which keeps the model loaded after the first dictation. The
idle timeout starts once recognition, correction, and output finish. The next
recording captures audio immediately and buffers it in RAM while the model
reloads. You can speak and release the hotkey normally; text arrives after
loading. Cancelling discards the buffered audio.

### Correct the transcript

After you stop, a language model fixes the draft before it is pasted: misheard
words, mangled names and technical terms, and wrong punctuation. It sends the
draft text, not audio, and asks for a list of small edits rather than rewritten
text. Edits that do not match the draft exactly are dropped.

The pass runs through a CLI you install and log into yourself:

| Engine | Command | Default model | Login |
| --- | --- | --- | --- |
| `pi` (default) | `pi` | `openai-codex/gpt-6-sol`, fast tier | pi with the `openai-codex` provider |
| `claude` | `claude` | `claude-opus-5-5`, low effort | Claude Code |

The session starts when recording starts, so process startup and login overlap
your speech. With local Voxtral or the Mistral API, finished sentences are
corrected about every 30 seconds while you keep talking, and only the rest waits
for stop. Muse, Inworld, and Vercel are corrected in one pass after stop.

In a small synthetic benchmark of six English and German clips, the default pi
setup took about 1.4 seconds after stop for typical dictations and cut English
word error rate from 0.159 for the Voxtral draft to about 0.03. Claude Opus
took about 2 to 2.5 seconds and did better on German. These numbers are not a
guarantee for your speech or network.

If the engine is missing, fails, or takes longer than 20 seconds, the
uncorrected draft is pasted and the overlay says so. Test the pass directly:

```sh
voxmasq correct "the draft I want to check"
```

Settings live under `[correction]`. For example, to use Claude Code, or turn
correction off:

```toml
[correction]
enabled = true
engine = "claude"
```

With `enabled = false`, Voxmasq types text live while you speak, as described
in [live typing](docs/keymasq.md#live-typing). Names the model should know are
[vocabulary terms](#correct-names-and-spellings). See the
[example configuration](examples/config.toml) for every key and
[architecture](docs/architecture.md#correction-pass) for details. The systemd
service must find the engine on its `PATH`; if it does not, set `command` to
the absolute path.

### Correct names and spellings

List names and words you often say as terms in
`~/.config/voxmasq/vocabulary.toml`. They are spelling hints for the correction
pass and for `qwen-local` recognition:

```toml
terms = ["Voxmasq", "PipeWire", "Hyprland"]
```

For a mishearing that should always be rewritten, add a replacement or train
one interactively:

```sh
voxmasq vocabulary add "key mask" "Keymasq"
voxmasq vocabulary teach "Keymasq"
```

Training uses the running daemon. It collects repeated phrases and a sentence,
lets you mark incorrect words, and previews corrections before saving.
Replacements run on the draft before the correction pass, also with correction
off, and their targets count as terms. Changes to the file apply to the next
dictation.
See [vocabulary and training](docs/vocabulary.md) for matching rules and controls.

### Overlay

The overlay is on by default. Choose a style and position, or turn it off:

```toml
[overlay]
enabled = true
style = "pill" # pill, wave, orb, or caption
position = "bottom" # or top
margin = 48
```

It runs as a separate `voxmasq-overlay` process that the daemon starts on the
first recording. On Hyprland, add `layerrule = blur, voxmasq` for a blurred
background. If the overlay cannot start, dictation continues without it.

### Desktop notifications

The daemon shows notifications when listening, finishing, finished, cancelled, or
in error. While the overlay is running, it replaces all but the error
notifications. Updates replace the previous notification and contain no
transcript text. Nix includes `notify-send`; your desktop notification service
handles display.

To disable notifications, add this to your configuration and restart the service:

```toml
[notifications]
enabled = false
```

## Audio, transcripts, and credentials

Local inference runs on your machine. Hosted backends upload audio to the selected
provider, Mistral, Meta, Inworld, or Vercel and its model provider, during dictation. Voxmasq does not save audio to disk.
See [backends](docs/backends.md) for per-backend access, pricing, and privacy notes.

With correction enabled, the draft transcript and the known terms go to the
engine's provider through your own pi or Claude Code login, even with local
inference. That provider's terms and usage limits apply. Set
`enabled = false` under `[correction]` to keep transcripts local.

Normal logs contain state and timing information, not transcripts. Stdout mode
prints transcripts, so using it under systemd puts text in the journal.
Keymasq output leaves the last dictation on the clipboard and primary selection.

API key entry uses a hidden prompt and stores the key in a separate credential
file readable and writable only by your user. Keep keys out of CLI arguments,
TOML values, and the repository. The `api_key_file` setting stores only the path.
`MISTRAL_API_KEY`, `META_API_KEY`, `INWORLD_API_KEY`, or `AI_GATEWAY_API_KEY` overrides its backend's file when set in
the daemon's environment. Setting it in a terminal does not update an existing systemd service. The credential file
is usually simpler for service use.

## Development

```sh
nix develop
nix flake check
nix build . .#api
```

Automated checks require no GPU, microphone, Keymasq session, correction engine,
or API credentials.
CI runs the checks, builds the Vulkan runtime and the API-only package, and
evaluates the full package without downloading the model. The supported build
platform is `x86_64-linux`.

Local inference has been tested on NixOS with an AMD RX 7900 XT using RADV.
NVIDIA Vulkan support has not yet been validated with Voxmasq.

## Documentation

- [CLI and service](docs/cli.md)
- [Keymasq connection and bindings](docs/keymasq.md)
- [Spoken instructions](docs/instructions.md)
- [Backends, access, and privacy](docs/backends.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Vocabulary and training](docs/vocabulary.md)
- [Architecture and adding a backend](docs/architecture.md)
- [Validation and host tests](docs/validation.md)

## License

Voxmasq is [MIT licensed](LICENSE). See [third-party sources and
licenses](THIRD_PARTY.md) for the local model and dependencies.
