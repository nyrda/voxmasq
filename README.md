# Voxmasq

**Real-time dictation for Linux that fixes its own mistakes.**

Hold a key, speak, and release. Voxmasq streams audio to a real-time speech
model while you talk, corrects misheard technical terms in flight, and pastes
the finished text into whichever app has focus.

![The Voxmasq overlay: a waveform and the live draft while recording, then Correcting, then Pasted](docs/images/overlay.gif)

Live dictation in the 4 MB Rust Wayland overlay: draft words while speaking,
then `Correcting`, then `Pasted`.

- **Streaming audio.** Voxmasq streams audio on all backends except `openai-codex`. With live
  drafts the correction pass fixes finished sentences before you release the key. A
  55-second dictation finishes **0.37 s** after stop on an RX 7900 XT instead
  of 9.4 s in batch mode.
- **Exact-match patches.** For live drafts, the correction model returns short
  `old -> new` edits that preserve your phrasing. Sonnet 5.5 cut word error
  rate from **6.2% to 2.4%**. Use your ChatGPT, Claude, or `pi` login, or
  open-weight DeepSeek for **$0.15 per 1,000 dictations**.
- **Spoken instructions and macros.** Say *"good morning, send"* to paste and
  press Enter, or *"party chat, bin gleich da"* to translate and fire a game
  macro, while *"Send it to Anna."* stays plain text. Bind instructions to
  their own keys or apply them per app with `voxmasq start --with NAME`.
- **Local Vulkan GPU or eight hosted backends.** Run Qwen3-ASR locally on AMD,
  Intel, or NVIDIA Vulkan (or 0.6B on the CPU), or connect Vercel
  (MAI-Transcribe-2), OpenAI (GPT Live Transcribe or GPT-6.3 Astra), Google
  (Gemini Transcribe Live 1), Inworld, Meta Muse, or Mistral (with an EU endpoint).
- **Real Wayland push-to-talk via Keymasq.** Built on
  [Keymasq](https://github.com/nyrda/keymasq) at the evdev layer, giving you
  press-and-release push-to-talk on any keyboard, mouse side button, or
  controller, per-app profiles, and tracked paste, Unicode typing, and macros
  across compositors.
- **Native Linux desktop app.** A GTK 4 and libadwaita settings app with first
  run, live mic meter, model downloads, and a transient 4 MB Rust layer-shell
  overlay that spawns only while recording.

| Recognizer draft | Voxmasq pasted |
| --- | --- |
| Bump the version to zero dot two dot zero in PipeProject dot toml and add a changelog entry. | Bump the version to 0.2.0 in pyproject.toml and add a changelog entry. |
| Rhetapite is the Stubs WL copy and checks the clipboard gets the same text as the paste. | Write a pytest that stubs wl-copy and checks the clipboard gets the same text as the paste. |
| Can you make open code use the same agents MD as codex? | Can you make OpenCode use the same AGENTS.md as Codex? |
| Don't touch the Nixx OS module yet. Just update flake.log and check that Nixx build still works. | Don't touch the NixOS module yet. Just update flake.lock and check that nix build still works. |

## Install

Requires x86_64 Linux with PipeWire, Wayland, and
[Keymasq](https://github.com/nyrda/keymasq). No package bundles speech weights.

**Debian, Ubuntu, Fedora, Bazzite and openSUSE.** See the
[native installation guide](docs/packages.md) for DEB and RPM packages.
Your package manager installs Keymasq as a dependency. Voxmasq needs Python
3.13 or newer and libadwaita 1.7 or newer. On older desktops, use the AppImage.

**AppImage (any distribution, no root).** Download
`Voxmasq-VERSION-x86_64.AppImage` from
[Releases](https://github.com/nyrda/voxmasq/releases) and open it to install
from the settings app, or install from a terminal:

```sh
chmod +x Voxmasq-*-x86_64.AppImage
./Voxmasq-*-x86_64.AppImage --install
```

It unpacks into `~/.local/share/voxmasq/runtime`, installs `~/.local/bin/voxmasq`,
adds a menu entry, sets up `voxmasq.service`, and checks signed updates daily
(updating uses `gpg` and `curl` or `wget`). See [AppImage](docs/cli.md#appimage).

**Arch Linux (AUR).** `voxmasq-bin` uses prebuilt release binaries, and
`voxmasq` builds from source:

```sh
yay -S voxmasq-bin   # or yay -S voxmasq
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

Install your GPU's Vulkan driver (`vulkan-radeon`, `vulkan-intel`, or
`nvidia-utils`) for local inference, and optionally `inter-font` for the
overlay.

**NixOS.** [Enable Keymasq and Voxmasq together](docs/cli.md#nixos-and-home-manager).
Home Manager can manage Voxmasq for just one user.

**Nix profile.** With Keymasq already running, pick one package, then run
`voxmasq service install`:

```sh
nix profile add github:nyrda/voxmasq            # Vulkan GPU or CPU (qwen-local + APIs)
nix profile add github:nyrda/voxmasq#api        # hosted backends only
nix profile add github:nyrda/voxmasq#qwen-cuda  # NVIDIA CUDA, experimental
```

**From source.** Build the C++ worker (`native/qwen`), the Rust overlay
(`native/overlay`), and the Python wheel. See
[install layout](docs/architecture.md#install-layout) and
`scripts/build-native.sh`.

## First run

If you're new to Keymasq, open **Keymasq**, click **+**, choose your keyboard,
mouse or controller, and save its layout. You don't need to remap anything.
Voxmasq can only bind inputs registered in Keymasq.

Open **Voxmasq** from your application menu or run `voxmasq gui`. The first run
checks Keymasq, downloads a local model or verifies a provider key, lets you
press the key or mouse button to hold for push-to-talk, starts the service, and
lets you test dictation without pasting.

![Voxmasq settings app Home page showing status checks and Try it](docs/images/settings-home.png)

Everything in the settings app also has a CLI command:

```sh
voxmasq setup     # interactive setup
voxmasq doctor    # JSON health check
voxmasq demo      # try recording in the terminal without Keymasq
```

## How it works

For **one-pass dictation**, choose an audio model through
[your Codex login](docs/backends.md#openai-codex) or
[an API key](docs/backends.md#openai-responses). Codex uploads the recording at stop.
The API streams audio while you speak. Both default to GPT-6.3 Astra and
return one result, including correction and instructions when enabled.
Expand the provider in **Transcription** to choose a model and speed.
Other backends work as follows.

1. **Streaming recognition.** Voxmasq captures PipeWire audio and streams it
   live to either `qwen-live-worker` (Qwen3-ASR 1.7B or 0.6B on `llama.cpp`
   Vulkan/CPU) or a hosted real-time WebSocket API. Draft words appear in the
   overlay while you speak.
2. **In-flight patch correction.** When recording starts, Voxmasq warms up a
   `pi`, Claude Code, or Codex session (default: `gpt-6.1-terra` on Fast through
   `pi`). Finished sentences are patched while you talk, and the tail right
   after stop. Edits must match the draft verbatim, and oversized rewrites are
   dropped. If correction fails or times out, the draft is delivered as-is. Turn
   correction off to type live instead.
3. **Composable instructions.** Tables in `~/.config/voxmasq/instructions.toml`
   let you wrap text with keys or Keymasq macros, rewrite text with a prompt, or
   discard a dictation (`"scratch that"`). Changes hot-reload without a restart:

```toml
[party]
say = ["party chat"]
prompt = "Translate the text into English."
before = "/p "
after = "<enter>"
```

4. **Why Keymasq.** Wayland has no portable protocol for press-and-release
   push-to-talk across keyboards, mouse side buttons, and controllers, nor
   per-application profiles or tracked cross-compositor text injection. Keymasq
   handles all three at the evdev layer below the compositor, so Voxmasq gets
   interactive "press the key you want" setup, per-app overrides (`--with`),
   and ordered paste, Unicode typing, and macro playback. See
   [Keymasq integration](docs/keymasq.md).

## Benchmarks

On 91 English and German dictations, Sonnet 5.5 cut word error rate from
**6.2% to 2.4%** across seven live-draft backends. GPT-6.3 Astra through
Codex got **89 of 91** dictations fully right on Standard and **87 of 91**
on Fast. See the [benchmarks](docs/benchmarks.md#speech-backends) for all
nine backends, 20+ correction models, and timing details.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/correction-backends-dark.svg">
  <img alt="Speech backend accuracy, vocabulary, wait after stop and price for seven live-draft backends and GPT-6.3 Astra through Responses and Codex at Standard and Fast speeds." src="docs/images/correction-backends-light.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/correction-models-dark.svg">
  <img alt="Correction models: tier, fully right rate, WER, spoken instruction safety, median and p90 wait after stop, and API cost per 1,000 dictations." src="docs/images/correction-models-light.svg">
</picture>

## Privacy and limits

- **Local audio option.** `qwen-local` keeps audio on your machine and Voxmasq
  never saves audio to disk. With correction on, draft text, vocabulary terms,
  and instruction prompts go to your chosen correction provider through your own
  login. Turn correction off to keep everything local.
- **Credentials and logs.** API keys live in private `0600` credential files,
  never in `config.toml`. Logs record states and timings, never transcripts.
- **Desktop support.** Tested on x86_64 Wayland with PipeWire (AMD RX 7900 XT,
  Steam Deck, Intel Arc A310, and an NVIDIA RTX 5060 Ti with the 595 driver on
  Vulkan and CUDA). The overlay needs
  `wlr-layer-shell` (Hyprland, Sway, niri, KDE) and falls back to desktop
  notifications on GNOME.
- **Short dictations.** Recordings cap at 60 seconds (no continuous meeting
  mode). Line breaks and tabs normalize to spaces before delivery.

## Documentation

| Page | Covers |
| --- | --- |
| [Backends](docs/backends.md) | Speech models, pricing, languages, and privacy |
| [Correction pass](docs/correction.md) | S-tier models and setup for `pi`, Claude Code, Codex, OpenRouter, and TensorX |
| [Instructions](docs/instructions.md) | Spoken commands, prompts, macros, `--with`, and dedicated keys |
| [Benchmarks](docs/benchmarks.md) | Visual scorecards, full tables, streaming vs batch, and method |
| [Keymasq](docs/keymasq.md) | Push-to-talk, per-app profiles, paste, typing, and macros |
| [CLI and service](docs/cli.md) | Commands, AppImage, systemd unit, and NixOS / Home Manager |
| [Configuration](docs/configuration.md) | Settings app, Qwen models, overlay, notifications, and config files |
| [Vocabulary](docs/vocabulary.md) | Custom terms, replacements, microphone training, and hints |
| [Troubleshooting](docs/troubleshooting.md) | `voxmasq doctor` and fixes for common issues |
| [Architecture](docs/architecture.md) | Pipeline, control protocol, install layout, and adding a backend |
| [Contributing](CONTRIBUTING.md) | Development shell, host checks, and PR guidelines |
| [Security](SECURITY.md) | Private vulnerability reporting |

## License

[MIT](LICENSE). See [THIRD_PARTY.md](THIRD_PARTY.md) for bundled fonts,
models, and runtimes.
