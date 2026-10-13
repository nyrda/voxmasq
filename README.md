# Voxmasq

Hold a key, speak, release, and the text is pasted into the focused app.

![The Voxmasq overlay: a waveform and the live draft while recording, then Correcting, then Pasted](docs/images/overlay.gif)

Voxmasq is streaming speech-to-text for Linux. Recognition runs while you talk,
and a small overlay shows the live draft. An optional correction pass fixes
misheard words and names, finished sentences while you talk and the rest when
you release the key, then the final text is pasted once. Run Qwen3-ASR or
Voxtral locally on your GPU, or use a hosted realtime API.

Tell Voxmasq what to do with the text as you dictate. End with "send" to press
Enter, or start with your own "in guild chat" to run a saved Keymasq macro
first. Voxmasq removes these [spoken instructions](#spoken-instructions) from
the text and acts on them.

Pasting, typing, and the global hold-to-talk hotkey go through
[Keymasq](https://github.com/nyrda/keymasq). Without Keymasq, the terminal demo
runs the same pipeline and prints the text.

## Backends

| Backend | Runs on | Package |
| --- | --- | --- |
| `qwen-local` | Qwen3-ASR 1.7B on an AMD RDNA 3 or newer GPU through ROCm, or experimentally on NVIDIA through CUDA | default, or `#qwen-cuda` |
| `voxtral-local` | Voxtral Mini Realtime 4B (Q4_K) on any Vulkan GPU | `#voxtral` |
| `voxtral-api` | Mistral's hosted Voxtral realtime endpoint | all |
| `muse-api` | Meta's Muse Voice Transcribe endpoint | all |
| `inworld-api` | Inworld STT-1 realtime endpoint | all |
| `vercel-api` | A streaming model through Vercel AI Gateway, MAI-Transcribe-2 by default | all |

`qwen-local` is the recommended local backend. It takes your
[vocabulary terms](#correct-names-and-spellings) as spelling hints and
supports 30 languages. In the author's benchmark of 90 English and German
recordings, its drafts had a 6.9% word error rate against 8.9% for
`voxtral-local`, mostly thanks to those hints, and the correction pass brought
every backend to about 2 to 3%. See [benchmarks](docs/validation.md#accuracy-benchmark) for the method and
its limits. On NVIDIA, `#qwen-cuda` is a best-effort build of the same
backend; use `voxtral-local` on Intel or older AMD GPUs, or if it does not
work for you.

Hosted backends need an API key from their provider and upload audio while you
dictate. See [backends](docs/backends.md) for access, pricing, languages, and
privacy.

## Requirements

| You need | Notes |
| --- | --- |
| x86_64 Linux with PipeWire and Wayland | No aarch64 package |
| Nix with flakes | The installer; see below |
| For `qwen-local`: an AMD RDNA 3 or newer GPU | ROCm `amdgpu` driver with `/dev/kfd`, about 2.8 GiB VRAM. Tested on an RX 7900 XT |
| For `#qwen-cuda`: an NVIDIA GPU, Turing or newer | NVIDIA driver, about 3 GiB VRAM. Experimental: verified through ZLUDA, not yet on NVIDIA hardware |
| For `voxtral-local`: a Vulkan GPU | About 2.8 GiB VRAM. Tested with AMD RADV; NVIDIA is untested. No CPU fallback |
| [Keymasq](https://github.com/nyrda/keymasq) 0.20.0 or newer | To paste or type into apps and for the hotkey |
| pi or Claude Code, logged in | Optional, for the correction pass. Not packaged |
| A compositor with wlr-layer-shell | Optional, for the overlay: Hyprland, Sway, niri, or KDE. GNOME does not support it |

Nix pins the Python environment, builds the inference runtime with the
maintained patches, fetches the model with a fixed checksum, and provides
PipeWire tools, `wl-clipboard`, `notify-send`, the GTK 4 overlay, and the
systemd unit. There are no deb, AUR, or Flatpak packages. If you do not have
Nix, install it from the [Nix download page](https://nixos.org/download/) and
add `experimental-features = nix-command flakes` to `~/.config/nix/nix.conf`.

## Install

Pick the package for your GPU:

```sh
nix profile add github:nyrda/voxmasq            # AMD RDNA 3 or newer: qwen-local
nix profile add github:nyrda/voxmasq#qwen-cuda  # NVIDIA, experimental: qwen-local
nix profile add github:nyrda/voxmasq#voxtral    # other Vulkan GPUs: voxtral-local
nix profile add github:nyrda/voxmasq#api        # hosted backends only
```

Every package includes the hosted backends. The default package downloads the
ROCm libraries and the 4.7 GB Qwen3-ASR weights; `#voxtral` downloads a
2.34 GiB model, and `#qwen-cuda` downloads NVIDIA's CUDA runtime and cuBLAS,
which are unfree software. When Nix asks whether to trust the flake's
`nyrda.cachix.org` and `nix-community.cachix.org` caches, answer yes to
download the prebuilt inference runtime and NVIDIA's libraries instead of
compiling them. Models always come from Hugging Face with pinned checksums.

On NixOS or Home Manager, import the flake's module and set
`services.voxmasq.enable = true` instead. See
[NixOS and Home Manager](docs/cli.md#nixos-and-home-manager).

Choose your backend and microphone, check the setup, then try dictation in the
terminal:

```sh
voxmasq setup
voxmasq doctor
voxmasq demo
```

Setup prompts for an API key if you choose a hosted backend. `doctor` checks
the GPU, credentials, tools, correction engine, overlay, and Keymasq without
loading the model, and prints a JSON report; a nonzero exit means a check
failed. The demo loads the model first, then Enter starts and stops recording
and `q` quits. It prints the uncorrected draft on stderr and the final text on
stdout.

To try Voxmasq without installing, run
`nix run github:nyrda/voxmasq -- demo`.

## Dictate into applications

Install and start [Keymasq 0.20.0 or newer](https://github.com/nyrda/keymasq),
then start the Voxmasq service:

```sh
systemctl --user link ~/.nix-profile/share/systemd/user/voxmasq.service
systemctl --user daemon-reload
systemctl --user enable --now voxmasq.service
```

The NixOS and Home Manager modules do this for you.

`voxmasq setup` installs a Voxmasq superkey in Keymasq. In your Keymasq
profile, pick a key or button, choose Super Keys in the action picker, and
select Voxmasq. Hold it to dictate and release it to finish. See
[Keymasq setup](docs/keymasq.md) for other bindings.

| Command | Action |
| --- | --- |
| `voxmasq start` / `stop` / `toggle` | Start or stop recording; stop finishes recognition, correction, and pasting |
| `voxmasq cancel` | Discard the dictation |
| `voxmasq status` | Show the current state |

After stop, Voxmasq copies the final text to the clipboard and primary
selection, and Keymasq presses Shift+Insert. Under `[keymasq]`, set
`insert = "type"` to type the text instead, `insert = "clipboard"` to only copy
it, or change `paste_shortcut`. Text goes to whichever app has focus.
Recordings stop after 60 seconds.

With correction off, Keymasq types words live as they are recognized instead.
See [paste and typing](docs/keymasq.md#paste-and-typing).

## Spoken instructions

Say what to do with the text at the start or end of a dictation. The
correction pass tells instructions apart from ordinary text, so "Send it to
Anna." stays text while "Good morning, send." presses Enter.

| Say | Where | Effect |
| --- | --- | --- |
| "send" | end | Press Enter after the text |
| "type", "type out" | start | Type instead of pasting |
| "copy", "to clipboard" | start | Only copy; send nothing to Keymasq |

Add your own as files in `~/.config/voxmasq/instructions/`. This `guild.toml`
runs a saved Keymasq macro before the text, so "in guild chat, good morning,
send" posts to guild chat:

```toml
say = ["guild chat", "in guild chat"]
at = "start"
before = "<macro:Guild chat>"
```

Saved files apply to the next dictation without a restart. Running a saved
macro with `<macro:NAME>` needs a Keymasq release after 0.20.0. See
[spoken instructions](docs/instructions.md) for every field.

## Correct the transcript

After you stop, a language model fixes misheard words, names, technical terms,
and punctuation. It receives the draft text, not audio, and returns small edits;
edits that do not match the draft exactly are dropped. The pass usually adds
1.5 to 2 seconds. If it fails or takes longer than 20 seconds, the uncorrected
draft is pasted.

It runs through a CLI you install and log into yourself:

| Engine | Default model | Login |
| --- | --- | --- |
| `pi` (default) | `openai-codex/gpt-6.1-sol`, low reasoning, fast tier | pi with the `openai-codex` provider |
| `claude` | `claude-opus-5-5`, low effort | Claude Code |

Without either, dictation still works and delivers the draft. To switch
engines or turn correction off:

```toml
[correction]
enabled = true
engine = "claude"
```

Test it with `voxmasq correct "the draft I want to check"`. See
[configuration](docs/configuration.md#correction) for all settings.

### Correct names and spellings

List names you often say in `~/.config/voxmasq/vocabulary.toml`. They guide the
correction pass, and `qwen-local` and `inworld-api` also use them as spelling
hints:

```toml
terms = ["Voxmasq", "PipeWire", "Hyprland"]
```

For a mishearing that should always be rewritten, add a replacement or train
one with the microphone:

```sh
voxmasq vocabulary add "key mask" "Keymasq"
voxmasq vocabulary teach "Keymasq"
```

See [vocabulary and training](docs/vocabulary.md).

## Configuration

Settings live in `~/.config/voxmasq/config.toml`. The CLI changes them and
applies them to an idle service:

```sh
voxmasq backend list
voxmasq backend configure voxtral-api
voxmasq backend set voxtral-api
voxmasq microphone set
```

See [configuration](docs/configuration.md) for the overlay style, unloading
the model while idle, notifications, and credentials, and the
[example configuration](examples/config.toml) for every key.

## Privacy

- Local backends keep audio on your machine. Hosted backends upload audio to
  their provider during dictation and bill your account there. Voxmasq never
  saves audio to disk.
- With correction on, the draft text and your vocabulary terms go to the
  correction engine's provider through your own pi or Claude Code login, even
  with local recognition. Turn correction off to keep transcripts local.
- Logs contain state and timings, not transcripts. Pasting replaces your
  clipboard with the dictation.
- API keys are stored in private credential files, never in `config.toml`.

## Limits

- Recordings stop after 60 seconds; there is no continuous meeting mode.
- With correction on, text reaches the application only after you stop.
- Line breaks and tabs become spaces before pasting or typing.
- With live typing, Muse, Inworld, and Vercel revise earlier words with
  Backspaces. Keep the cursor at the end of the dictation until it finishes.
- Only tested on NixOS with an AMD RX 7900 XT. Reports from other GPUs are
  welcome.

## Documentation

- [CLI and service](docs/cli.md)
- [Configuration](docs/configuration.md)
- [Keymasq connection and bindings](docs/keymasq.md)
- [Spoken instructions](docs/instructions.md)
- [Vocabulary and training](docs/vocabulary.md)
- [Backends, access, and privacy](docs/backends.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Architecture and adding a backend](docs/architecture.md)
- [Validation and benchmarks](docs/validation.md)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security issues privately as
described in [SECURITY.md](SECURITY.md).

## License

Voxmasq is [MIT licensed](LICENSE). See [third-party sources and
licenses](THIRD_PARTY.md) for the models and inference runtimes.
