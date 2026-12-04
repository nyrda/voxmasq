# Voxmasq

Real-time dictation for Linux that fixes its own mistakes. Hold a key, speak,
release: the transcript is ready as you stop, a language model corrects it, and
the text is pasted into the focused app.

![The Voxmasq overlay: a waveform and the live draft while recording, then Correcting, then Pasted](docs/images/overlay.gif)

Speech recognizers hear the sound right and write the wrong words, especially
names, commands, and technical terms. Voxmasq streams your speech to a
real-time recognizer, running locally on your GPU or through a hosted API,
that transcribes while you talk, and shows the draft in a small overlay. When
you release the key, the transcript is already done; a
[correction pass](docs/correction.md) fixes what the recognizer misheard,
finished sentences while you talk and the rest right after, and the final
text is pasted once:

| The recognizer heard | Voxmasq pasted |
| --- | --- |
| Bump the version to zero dot two dot zero in PipeProject dot toml and add a changelog entry. | Bump the version to 0.2.0 in pyproject.toml and add a changelog entry. |
| Rhetapite is the Stubs WL copy and checks the clipboard gets the same text as the paste. | Write a pytest that stubs wl-copy and checks the clipboard gets the same text as the paste. |
| Can you make open code use the same agents MD as codex? | Can you make OpenCode use the same AGENTS.md as Codex? |
| Don't touch the Nixx OS module yet. Just update flake.log and check that Nixx build still works. | Don't touch the NixOS module yet. Just update flake.lock and check that nix build still works. |

## Why the correction pass

In a benchmark of 90 dictations in English and German, much of it technical,
the correction pass with GPT-6.1 Terra (the default):

- cut the word error rate across all six active speech backends from 6.7% to
  2.3% (1.5% to 3.0% per backend)
- raised the share of dictations that came out fully right from 67% to 88%
  (and from 62% to 84 to 89% on the five-backend model comparison set)
- acted on 98 to 100% of [spoken instructions](#instructions) correctly across
  the S-tier models, against 67% for exact phrase matching
- took a median of 0.8 to 1.2 seconds after you stop with the recommended
  models
- cost nothing extra with a ChatGPT or Claude subscription, or $0.15 to $0.26
  per 1,000 dictations with open-weight DeepSeek V4.1 Flash through OpenRouter
  (or $0.82 through EU-only TensorX)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/correction-backends-dark.svg">
  <img alt="Word error rate by backend with GPT-6.1 Terra correction. Uncorrected drafts: qwen-local 6.1%, vercel-api with MAI-Transcribe-2 5.5%, openai-api with GPT Live Transcribe 5.6%, inworld-api with hints 6.2%, voxtral-api with Realtime 3 6.4%, muse-api 10.1%. After correction: 2.0%, 2.0%, 2.6%, 1.5%, 2.8%, and 3.0%." src="docs/images/correction-backends-light.svg">
</picture>

The model sends back edits to the draft, not a new text. Edits that do not
match the draft exactly are dropped, and a reply that shrinks or grows the
draft too much is rejected, so a model that answers or summarizes your
dictation gets nowhere; the rails cannot catch an edit that swaps a sentence
for different text of similar length. It receives text, never audio. If it
fails or takes longer than 20 seconds, whatever it has not corrected is pasted
as drafted. See [benchmarks](docs/benchmarks.md) for the method and every
model compared.

## Transcribed while you speak

Voxmasq only uses real-time speech models. A model that transcribes a finished
recording can only start when you stop, so every second you speak adds to the
wait. A streaming model transcribes while you speak, and as long as it runs
faster than real time, the transcript is done the moment you stop, however
long you talked. The correction session also starts with the recording and
corrects finished sentences while you talk, so after you stop, only the last
fraction of a second of audio and the correction of the last sentences remain.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/streaming-wait-dark.svg">
  <img alt="Waiting for the transcript after you stop, qwen-local on an RX 7900 XT. Transcribed after you stop: 1.67 s for an 11-second dictation, 5.49 s for 33 seconds, 9.40 s for 55 seconds. Transcribed while you speak: 0.23 s, 0.24 s, and 0.37 s." src="docs/images/streaming-wait-light.svg">
</picture>

On an RX 7900 XT, `qwen-local` finished a 55-second dictation 0.37 seconds
after it ended. The same model, given the finished recording, took 9.4
seconds. `qwen-local` streams at about an eighth of real time on that GPU, and
the hosted backends deliver their final text a median 0.2 to 2.3 seconds after
the audio ends. See [benchmarks](docs/benchmarks.md#transcribing-while-you-speak).

## Instructions

Say what to do with the text at the start or end of a dictation. An
instruction wraps the text with keys, changes the text itself, or both. The
correction pass tells instructions apart from ordinary text, so "Send it to
Anna." stays text while "Good morning, send." presses Enter.

| Say | Effect |
| --- | --- |
| "send", at the end | Press Enter after the text |
| "type", "type out" | Type instead of pasting |
| "copy", "to clipboard" | Only copy and send nothing to Keymasq |
| "translate to English" | Translate a German dictation |
| "clean up" | Turn rambling into clear prose |
| "path home anna projects voxmasq" | Paste `/home/anna/projects/voxmasq` |
| "address github dot com slash nyrda" | Paste `https://github.com/nyrda` |

All instructions live in one file, `~/.config/voxmasq/instructions.toml`,
one table each. Voxmasq creates it with the ones above. Edit them, delete
them, or add your own. This one translates what you say and posts it to a
game's party chat, so "party chat, bin gleich da" sends
`/p I'll be right there`:

```toml
[party]
say = ["party chat"]
prompt = "Translate the text into English."
before = "/p "
after = "<enter>"
```

`before` and `after` are Keymasq controls, so `<macro:NAME>` runs a saved
macro, which needs a Keymasq release after 0.20.0. Games often need keys held
longer and a paste shortcut of their own, see the
[full party chat example](docs/instructions.md#wrap-and-change-at-once). To take
back a dictation that sends itself, an instruction with `discard = true`, said
as "scratch that" at the end, drops it, see
[discard a dictation](docs/instructions.md#discard-a-dictation). Saved changes apply to the
next dictation without a restart, and `voxmasq instructions list` shows what
you have. See [instructions](docs/instructions.md) for every field.

## Choices per application

`voxmasq start --with NAME` applies an instruction without saying it, and
`--no-correction` types live. Bind `voxmasq start --with type` or
`--with clean-up` in a Keymasq profile to type or clean up in that
application only. `always = true` in an instruction applies it to
every dictation. See [choices at start](docs/cli.md#choices-at-start).

## Which speech backend

Every backend transcribes in real time; the tiers say which to pick. After
correction the top backends land within a point of each other, so choose by
your GPU or budget.

Hosted backends work with every package and need an API key from the
provider; `qwen-local` is free and keeps audio on your machine.

| Tier | Backend | Use it when |
| --- | --- | --- |
| **S** | `qwen-local` | You have a GPU with a Vulkan driver. Free and local, takes your vocabulary as spelling hints, 2.0% WER after correction, 30 languages |
| **S** | `vercel-api`, MAI-Transcribe-2 | You want the best balance of draft quality and speed. 5.5% draft WER without hints, 2.0% after correction, ready 0.4 s after you stop. Vercel lists no price for it yet |
| **S** | `openai-api`, GPT Live Transcribe | You have ChatGPT Pro or Business. Draft level with MAI's, spells your vocabulary best of all backends (36 of 37), 2.6% WER after correction (2.2% with GPT-6.2 Sol), ready 0.8 s after you stop. $1.02 per hour, covered by the API credits these plans include |
| **A** | `inworld-api` | You want the lowest error rate at low cost and do not mind a ~2 s wait. Takes your vocabulary as hints and reached 1.5% WER after correction (1.3% with GPT-6.2 Sol) at $0.10 to $0.15 per hour, waiting 2.3 s after you stop |
| **A** | `muse-api` | You want it cheap and quick. Weakest draft, reaches 3.0% WER after correction (2.7% with GPT-6.2 Sol), ready 0.2 s after you stop, $0.18 per hour, with free credit for new accounts |
| **A** | `voxtral-api` | You want an EU endpoint, or dictate with correction off. Realtime 3 takes your vocabulary as context bias and spells your terms second best of all backends, reaches 2.8% WER after correction, waits about 2 s after you stop, and costs $0.48 per hour, $0.53 on the EU endpoint |
| **B** | `qwen-local`, 0.6B on the CPU | You have no fitting GPU and want it local. Ready 0.7 s after you stop on an 8-core desktop CPU, with twice the word errors after correction |

Whisper, Parakeet, and other models were tested too and rank C or D: most
cannot transcribe while you speak. See
[backends](docs/backends.md#which-backend-to-use) for every tier and reason,
and for access, pricing, languages, and privacy.

## Requirements

| You need | Notes |
| --- | --- |
| x86_64 Linux with PipeWire and Wayland | No aarch64 package |
| The AppImage, Nix with flakes, the AUR on Arch Linux, or a build from source | See [install](#install) |
| For `qwen-local`: a GPU with a Vulkan driver | About 2.8 GiB VRAM. Tested on an AMD RX 7900 XT, a Steam Deck, and an Intel Arc A310; NVIDIA is untested |
| For `qwen-local` without a GPU: the small model on the CPU | Runs Qwen3-ASR 0.6B on the CPU with about 1.5 GB RAM. Kept up with speech on an 8-core Ryzen 7 5800X3D |
| For `qwen-local`: 1.2 to 2.8 GB of disk space | For the model, which Voxmasq downloads on first run |
| For `#qwen-cuda`: an NVIDIA GPU, Turing or newer | NVIDIA driver, about 3 GiB VRAM. Experimental, untested on NVIDIA hardware |
| [Keymasq](https://github.com/nyrda/keymasq) 0.20.0 or newer | Push-to-talk across devices, per-app profiles, and tracked paste, typing, and macros |
| pi, Claude Code, or Codex, logged in | For the correction pass. See [choose a model](#choose-a-correction-model). Not packaged |
| A compositor with wlr-layer-shell | Optional, for the overlay: Hyprland, Sway, niri, or KDE. GNOME does not support it |

### Why Keymasq

Wayland has no portable protocol for press-and-release push-to-talk across
keyboards, mouse side buttons, and game controllers, and compositor keybinds do
not provide per-application profiles or tracked cross-compositor text
injection. Keymasq works at the evdev layer below the compositor, so Voxmasq
gets interactive "press the key you want" setup, per-app dictation overrides
(`--with`), and tracked, ordered paste, Unicode typing, and macro playback in
one place. See [Keymasq connection](docs/keymasq.md).

## Install

Install the AppImage on any distribution, install with Nix, install from the
AUR on Arch Linux, or build from source. There are no deb or Flatpak packages
yet.

### AppImage

The AppImage includes everything except a model, the correction engine, and
Keymasq: Python, the settings app with GTK 4 and libadwaita, the overlay with
its font, the PipeWire tools, `wl-clipboard`, `notify-send`, and the Vulkan
worker, which uses your system's GPU driver. Download
`Voxmasq-VERSION-x86_64.AppImage` from the
[releases](https://github.com/nyrda/voxmasq/releases), make it executable,
and open it:

```sh
chmod +x Voxmasq-*-x86_64.AppImage
./Voxmasq-*-x86_64.AppImage
```

The settings app opens and offers to install Voxmasq for your user, then
goes on with its [first run](#first-run). In a terminal, `--install` does the
same without the app:

```sh
./Voxmasq-*-x86_64.AppImage --install
```

Neither needs root. Installing unpacks the AppImage once into
`~/.local/share/voxmasq/runtime`, adds the `voxmasq` command to `~/.local/bin`
and Voxmasq to your applications menu, points Keymasq superkeys that Voxmasq
wrote for another installation at that command, and installs and starts the
`voxmasq.service` user unit. Add `~/.local/bin` to your `PATH` if your shell
does not have it. Afterwards the downloaded file can go.

The settings app checks for a new release once a day and offers it on Home,
with its release notes. Updates are signed and checked before anything
changes, using `gpg` and `curl` (or `wget`) on the host. The same in a terminal:

```sh
voxmasq --check-update    # show whether a newer release is out
voxmasq --self-update     # install the newest release, after checking its signature
voxmasq --uninstall       # remove it, keeping settings, credentials, and models
```

`voxmasq --uninstall --purge` removes those too, with the Keymasq profile and
superkeys Voxmasq wrote. See [AppImage](docs/cli.md#appimage) for the details.

### With Nix

Nix pins the Python environment, builds the llama.cpp inference worker, and
provides PipeWire tools, `wl-clipboard`, `notify-send`, the native overlay, and the
systemd unit. If you do not have
Nix, install it from the [Nix download page](https://nixos.org/download/) and
add `experimental-features = nix-command flakes` to `~/.config/nix/nix.conf`.

Pick the package for your GPU:

```sh
nix profile add github:nyrda/voxmasq             # any Vulkan GPU: qwen-local
nix profile add github:nyrda/voxmasq#qwen-cuda   # NVIDIA through CUDA, experimental
nix profile add github:nyrda/voxmasq#api         # hosted backends only
```

Every package includes the hosted backends. The default package includes
Mesa's Vulkan drivers, and `#qwen-cuda`
downloads NVIDIA's CUDA runtime and cuBLAS, which are unfree software. When Nix asks whether to trust the flake's
`nyrda.cachix.org` and `nix-community.cachix.org` caches, answer yes to
download the prebuilt Vulkan worker and NVIDIA's libraries instead of
compiling them. The CUDA worker is not prebuilt: `#qwen-cuda` compiles it
locally, which can take an hour or more. No package includes a model:
the settings app or `voxmasq setup` downloads one on first run, see
[first run](#first-run).

On NixOS or Home Manager, import the flake's module and set
`services.voxmasq.enable = true` instead. With a Nix profile install, start the
service from the settings app's first run or run `voxmasq service install`. See
[NixOS and Home Manager](docs/cli.md#nixos-and-home-manager).

To try Voxmasq without installing, run
`nix run github:nyrda/voxmasq -- demo`.

### On Arch Linux

The AUR has two packages that install the same files. `voxmasq` builds from
the release's source, which takes about 7 minutes on an 8-core laptop, most of
it for the Vulkan worker. `voxmasq-bin` installs the release's prebuilt
worker and overlay with its Python package. Install one with your AUR helper:

```sh
yay -S voxmasq       # or voxmasq-bin
```

Both depend on [Keymasq](https://aur.archlinux.org/packages/keymasq), also
in the AUR. For `qwen-local`, install your GPU's Vulkan driver, such as
`vulkan-radeon`, `vulkan-intel`, or `nvidia-utils`. `inter-font` gives the
overlay its typeface, and `pi-coding-agent`, `claude-code`, or `openai-codex`
runs the correction pass. The packages install the service as
`/usr/lib/systemd/user/voxmasq.service`. The settings app's first run starts
it, or start it yourself:

```sh
systemctl --user enable --now voxmasq.service
```

### From source

Voxmasq is a Python package, a C++ worker for `qwen-local` built with CMake,
and the recording overlay, a Rust program built with Cargo. Install the
dependencies, shown with their Arch Linux package names:

| For | Needs |
| --- | --- |
| Running | Python 3.13 or newer, `python-websockets`, `python-tomlkit`, `pipewire` for `pw-record` and `pw-dump`, `wl-clipboard`, `libnotify`, and [Keymasq](https://github.com/nyrda/keymasq) 0.20.0 or newer |
| The overlay | `fontconfig`, and optionally `inter-font`. It links only `glibc`, and loads `libfontconfig.so.1` when needed. It needs no GTK, `libwayland-client`, or `libxkbcommon` |
| The settings app | `python-gobject`, `gtk4`, `libadwaita` |
| `qwen-local` | `vulkan-icd-loader` and your GPU's Vulkan driver, such as `vulkan-radeon` |
| Building | `base-devel`, `cmake`, `ninja`, `shaderc`, `spirv-headers`, `vulkan-headers`, `rust` 1.88 or newer with `cargo`, `python-build`, `python-installer`, `python-setuptools`, `python-wheel` |

Build and install the worker, which downloads the pinned llama.cpp and checks
its hash, then the app. `scripts/build-native.sh /usr` runs the first five
commands, as the AppImage and `scripts/check-arch.sh` build them:

```sh
cmake -S native/qwen -B build -G Ninja -DCMAKE_INSTALL_PREFIX=/usr \
  -DGGML_NATIVE=OFF -DGGML_VULKAN=ON
cmake --build build
sudo cmake --install build --component worker
cargo build --release --locked --manifest-path native/overlay/Cargo.toml
sudo install -Dm755 native/overlay/target/release/voxmasq-overlay -t /usr/lib/voxmasq
python -m build --wheel --no-isolation
sudo python -m installer dist/voxmasq-*.whl
```

The worker, its llama.cpp libraries, the ggml backends, and the overlay go to
`/usr/lib/voxmasq`, apart from any llama.cpp your distribution installs.
Skip the worker for hosted backends only. A venv or `--prefix ~/.local` works
the same way, see [install layout](docs/architecture.md#install-layout).
Packagers can run `cargo fetch --locked` first and build with `--offline`,
since `native/overlay/Cargo.lock` pins every crate.

The overlay takes Inter from `InterVariable.ttf` beside it, then from
fontconfig. What it needs at runtime depends on the packaging method:

| Packaging | The overlay's runtime needs |
| --- | --- |
| Nix | Nothing outside the package: Inter's file is installed beside the binary, and fontconfig's path is compiled in |
| Arch Linux, AUR | `glibc` and `fontconfig`, with `inter-font` optional. Without it, the overlay uses fontconfig's default sans-serif font, so another font such as `ttf-dejavu` must be installed. Linking Inter as `/usr/lib/voxmasq/InterVariable.ttf` skips fontconfig until a draft has a character Inter lacks |
| AppImage | Nothing outside the AppImage: it runs on the bundled C library, with `InterVariable.ttf` and its OFL license, `LICENSE.Inter.txt`, beside the binary. For characters Inter lacks it loads the bundled fontconfig, which reads the host's `/etc/fonts` and so finds the host's fonts |

### First run

Open the settings app, Voxmasq in your application menu or `voxmasq gui`. Its
first run checks that Keymasq runs, asks where speech is transcribed, lets you
press the key to hold while you speak, starts the service, and lets you try a
dictation without pasting it. Home then shows whether everything works and
what fixes it, and the other pages set up the microphone and transcription,
correction, instructions, vocabulary, and how the text goes in. Transcription
shows the microphone's level as you speak, names the model of every choice,
and links each provider to its console and to its section in these docs.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/settings-home-dark.png">
  <img alt="The settings app's Home page showing status rows and Try it" src="docs/images/settings-home-light.png">
</picture>

The same steps work in the terminal:

```sh
voxmasq setup
voxmasq doctor
voxmasq demo
```

For `qwen-local`, both offer three setups and download the model of the
one you pick from Hugging Face, at a pinned revision, checking its SHA-256:

| Setup | Model | Download |
| --- | --- | --- |
| `large-gpu`, the large model on the GPU | Qwen3-ASR 1.7B | 2.8 GB |
| `small-gpu`, the small model on the GPU | Qwen3-ASR 0.6B | 1.2 GB |
| `small-cpu`, the small model on the CPU, without a fitting GPU | Qwen3-ASR 0.6B | 1.2 GB |

Ctrl+C pauses the download, and running setup again resumes it. In the settings
app the download continues while you finish setting up, and Cancel keeps what
it fetched. Switch later on its Transcription page or with `voxmasq model use
SETUP`, see [Qwen models](docs/configuration.md#qwen-models). For a hosted
backend, both ask for your API key and check it with the provider before
saving it. `doctor` checks
the GPU, credentials, tools, correction engine, overlay, and Keymasq without
loading the model, and prints a JSON report; a nonzero exit means a check
failed. The demo loads the model first, then Enter starts and stops recording
and `q` quits. It prints the uncorrected draft on stderr and the final text on
stdout.

## Choose a correction model

The correction pass runs through [pi](https://github.com/badlogic/pi-mono),
[Claude Code](https://docs.anthropic.com/en/docs/claude-code), or
[Codex](https://developers.openai.com/codex/cli), using a login you already
have. Dictation needs a model that is both fast and reliable. The S-tier models
below are within noise on accuracy and ran in a median 0.8 to 1.2 seconds side
by side, so pick by access and price:

| Tier | Model | Access | Fully right | Median wait |
| --- | --- | --- | --- | --- |
| **S** | GPT-6.1 Terra (default) | ChatGPT subscription through pi or Codex (Fast tier) | 88% | 1.0 s |
| **S** | GPT-6.2 Sol | ChatGPT subscription through pi or Codex (Fast tier) | 89% | 1.2 s |
| **S** | Sonnet 5.5 | Claude subscription through Claude Code, or Anthropic API through pi | 85 to 87% | 0.8 s |
| **S** | DeepSeek V4.1 Flash | OpenRouter API through pi ($0.15 to $0.26 per 1,000), or TensorX EU ($0.82 per 1,000) | 84 to 86% | 0.8 to 0.9 s |
| **A** | Opus 5.5 | Claude subscription or Anthropic API (slower, very reliable) | 86 to 87% | 2.0 s |

The default is GPT-6.1 Terra through pi (`openai-codex/gpt-6.1-terra`), which
needs only `pi` logged in with the `openai-codex` provider. To use Claude Code
(which defaults to Sonnet 5.5) or Codex instead:

```sh
voxmasq correction set --engine claude
voxmasq correction set --engine codex
```

`voxmasq correction show` prints the settings in use, and
`voxmasq correction models` lists what your installed engine offers.

Test it with `voxmasq correct "the draft I want to check"`. Without an engine,
dictation still works and pastes the uncorrected draft. See
[the correction pass](docs/correction.md#choose-a-model) for all tested models
including Gemini 4 Neon, Opus 5.5, and lower tiers, and
[setup](docs/correction.md#set-it-up) for each login, including OpenRouter ZDR
and EU-only TensorX routing.

## Dictate into applications

Install and start [Keymasq 0.20.0 or newer](https://github.com/nyrda/keymasq),
then install and start the Voxmasq service:

```sh
voxmasq service install
```

It writes `~/.config/systemd/user/voxmasq.service` for the `voxmasq` you ran,
such as `~/.nix-profile/bin/voxmasq` or `/usr/bin/voxmasq`, then enables and
starts it. After upgrading, run `systemctl --user restart voxmasq.service`.
The NixOS and Home Manager modules set up and update the service for you. See
[service](docs/cli.md#service).

For push-to-talk, the settings app, `voxmasq setup`, or `voxmasq push-to-talk
set` asks you to press a key, mouse button, or controller button, and creates a
profile named Voxmasq in Keymasq that binds it, active in every app. Hold it to
dictate and release it to finish. See [push-to-talk](docs/keymasq.md#push-to-talk)
for the devices it works with and other bindings.

| Command | Action |
| --- | --- |
| `voxmasq start` / `stop` / `toggle` | Start or stop recording; stop finishes recognition, correction, and pasting |
| `voxmasq cancel` | Discard the dictation |
| `voxmasq status` | Show the state, the backend, correction, and Keymasq |
| `voxmasq try` | Capture the next dictation and print it instead of pasting it |

After stop, Voxmasq copies the final text to the clipboard and primary
selection, and Keymasq presses Shift+Insert. Under `[keymasq]`, set
`insert = "type"` to type the text instead, `insert = "clipboard"` to only copy
it, or change `paste_shortcut`. Text goes to whichever app has focus.
Recordings stop after 60 seconds.

With correction off, Keymasq types words live as they are recognized instead.
See [paste and typing](docs/keymasq.md#paste-and-typing).

## Names and spellings

List names you often say in `~/.config/voxmasq/vocabulary.toml`. They guide the
correction pass, and `qwen-local`, `voxtral-api`, `inworld-api`, and
`openai-api` also use them as spelling hints:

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

Settings live in `~/.config/voxmasq/config.toml`. Change them with the CLI or
edit the file. Either way they apply to the running service right away, and
the CLI keeps your comments:

```sh
voxmasq settings                      # every setting in use, defaults marked
voxmasq backend configure voxtral-api
voxmasq backend set voxtral-api
voxmasq microphone set
voxmasq correction set --engine codex
```

See [configuration](docs/configuration.md) for the overlay, unloading
the model while idle, notifications, and credentials, and the
[example configuration](examples/config.toml) for every key.

## Privacy

- `qwen-local` keeps audio on your machine. Hosted backends upload audio to
  their provider during dictation and bill your account there. Voxmasq never
  saves audio to disk.
- With correction on, the draft text, your vocabulary terms and replacement
  targets, and the phrases and prompts of your instructions go to the
  correction engine's provider through your own pi, Claude Code, or Codex
  login, even with local recognition. Turn correction off to keep transcripts
  local.
- Logs contain state and timings, not transcripts. Pasting replaces your
  clipboard with the dictation.
- API keys are stored in private credential files, never in `config.toml`.

## Limits

- Recordings stop after 60 seconds; there is no continuous meeting mode.
- With correction on, text reaches the application only after you stop.
- Line breaks and tabs become spaces before pasting or typing.
- With live typing, `qwen-local`, Muse, Inworld, Vercel, and OpenAI revise earlier
  words with Backspaces. Keep the cursor at the end of the dictation until it
  finishes.
- Dictation is tested on NixOS with an AMD RX 7900 XT. The local worker also
  ran on a Steam Deck and an Intel Arc A310; reports from other GPUs are
  welcome.

## Documentation

- [The correction pass](docs/correction.md)
- [Benchmarks](docs/benchmarks.md)
- [CLI and service](docs/cli.md)
- [Configuration](docs/configuration.md)
- [Keymasq connection and bindings](docs/keymasq.md)
- [Instructions](docs/instructions.md)
- [Vocabulary and training](docs/vocabulary.md)
- [Backends, access, and privacy](docs/backends.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Architecture and adding a backend](docs/architecture.md)
- [Validation](docs/validation.md)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security issues privately as
described in [SECURITY.md](SECURITY.md).

## License

Voxmasq is [MIT licensed](LICENSE). See [third-party sources and
licenses](THIRD_PARTY.md) for the models and inference runtimes.
