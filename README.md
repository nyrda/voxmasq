# Voxmasq

[![CI](https://img.shields.io/github/actions/workflow/status/nyrda/voxmasq/check.yml?branch=main&style=flat-square&label=ci)](https://github.com/nyrda/voxmasq/actions/workflows/check.yml)
[![Latest release](https://img.shields.io/github/v/release/nyrda/voxmasq?style=flat-square)](https://github.com/nyrda/voxmasq/releases/latest)
[![License](https://img.shields.io/github/license/nyrda/voxmasq?style=flat-square)](LICENSE)

**Linux dictation that understands both what you say and what you want done with it.**

Say **“Good morning, send”** and Voxmasq pastes “Good morning” and presses
Enter. Say **“Send it to Anna”** and the whole sentence stays intact.

[Install](#install) · [Spoken instructions](#spoken-instructions) · [How it works](#how-it-works) · [Benchmarks](#benchmarks) · [Privacy and limits](#privacy-and-limits)

<picture>
  <source type="image/webp" srcset="docs/images/how-it-works.webp">
  <img alt="Four recorded dictations show Voxmasq correcting text while you speak, formatting a terminal command for the clipboard, and recognizing “send” as Enter at the end of a message." src="docs/images/how-it-works.gif">
</picture>

Hold a key to dictate and release it to paste corrected text into the focused app.
You can [add your own spoken instructions](#spoken-instructions) to rewrite
text, press keys, or run macros.

| What you say | What Voxmasq delivers |
| --- | --- |
| Clean up, so I was, um, thinking that we we could fix this. | I was thinking that we could fix this. |
| Good morning, send | Good morning *(then presses Enter)* |
| Path home Anna projects voxmasq | `/home/anna/projects/voxmasq` |
| Can you make open code use the same agents MD as codex? | Can you make OpenCode use the same AGENTS.md as Codex? |
| Bump the version to zero dot two dot zero in pie project dot toml. | Bump the version to 0.2.0 in pyproject.toml. |

Run speech recognition on an AMD, Intel, or NVIDIA Vulkan GPU, on your CPU,
or through a [hosted service](docs/backends.md).
Correction is on by default. You can use your existing ChatGPT or Claude
subscription or an API key for [correction and spoken instructions](docs/correction.md).

**Prefer to see words appear as you speak?** Turn off correction to
[type live](docs/keymasq.md#live-typing) with any model that shows a live draft.
Choose local speech recognition as well to keep both audio and text
[on your machine](docs/backends.md#privacy).

## Install

Voxmasq runs on x86_64 Linux with Wayland and PipeWire. It requires
[Keymasq](#why-keymasq) for push-to-talk and text delivery. The DEB, RPM,
and AUR packages include Keymasq as a dependency.

**Use your distribution’s native package when available.** If you already
use the Keymasq AppImage, [switch to a native Keymasq package](https://github.com/nyrda/keymasq/blob/master/docs/install.md#switching-between-the-appimage-and-a-native-package)
or use the [Voxmasq AppImage](#appimage) too.

| Distribution | Installation guide |
| --- | --- |
| Debian 13, Ubuntu 26.04 | [DEB with APT](docs/packages.md#debian-13-and-ubuntu-2604) |
| Fedora 43, 44, 45 | [RPM with DNF](docs/packages.md#fedora-43-44-and-45) |
| Bazzite | [RPM with rpm-ostree](docs/packages.md#bazzite) |
| openSUSE Leap 16.0, Tumbleweed | [RPM with Zypper](docs/packages.md#opensuse-leap-160-and-tumbleweed) |
| Arch Linux | [AUR packages](docs/packages.md#arch-linux) |
| NixOS | [NixOS and Home Manager modules](docs/cli.md#nixos-and-home-manager) |
| Ubuntu 24.04 and other distributions | [AppImage](#appimage) |

After installing a DEB, RPM, or AUR package, [start the Keymasq services](docs/packages.md#start-dictating).

You can also use a [Nix profile](docs/cli.md#nix-profile) or
[build from source](docs/architecture.md#install-layout).

### AppImage

[Install Keymasq](https://github.com/nyrda/keymasq#quick-start) first if you
don't already have it. That step requires administrator privileges.

[Download the latest Voxmasq AppImage](https://github.com/nyrda/voxmasq/releases/latest),
make it executable, and open it to install for your user account without root.
Or run these commands in your download folder. Make sure it contains
only one Voxmasq AppImage.

```sh
chmod +x Voxmasq-*-x86_64.AppImage
./Voxmasq-*-x86_64.AppImage --install
```

The installer adds Voxmasq to your app menu and sets up the background
service. Voxmasq checks for [signed updates](docs/cli.md#appimage) daily.

## First run

Open **Voxmasq** from your app menu or run `voxmasq gui`. **Home** shows
what’s ready and what still needs attention.

1. **Choose a speech model.** Download a local model or connect a provider.
   Back on **Home**, install or start the Voxmasq service if prompted.
   Once the model is ready, you can use **Hold to Talk** to try dictation.
2. **Choose a push-to-talk key.** If prompted, open Keymasq, click **+**,
   choose your keyboard, mouse or controller, and save its layout. You can
   leave the keys as they are. Back in Voxmasq, click **Choose Key**.
3. **Choose how your words appear.** For automatic edits and spoken
   instructions, [set up `pi`, Claude Code, or Codex](docs/correction.md#set-it-up)
   and click **Check**. Choose **Type Live** to turn correction off and type
   as you speak. One-pass models handle correction themselves.
4. **Try it.** Keep **Home** in focus, hold your key and say “Good morning,
   send” with correction on, or “Good morning” with live typing. Release to
   see the result without sending anything to another app. Then switch to
   a text editor and dictate “Good morning” to type it at the cursor.

![Voxmasq Home shows the active model, push-to-talk button, and corrected text in Try it](docs/images/settings-home.png)

![The Voxmasq overlay shows a live draft while recording, then Correcting, then Pasted](docs/images/overlay.gif)

Prefer the terminal? See the [CLI setup guide](docs/cli.md#setup-and-diagnostics).

## Spoken instructions

With correction on, you can tell Voxmasq how to rewrite your words, which
keys to press, or which macros to run. Start with the [built-in instructions](docs/instructions.md#shipped-instructions)
or create your own on the **Instructions** page in the settings app.

For example, the custom **chat** instruction below turns your words into a
casual message. Say “Chat, see you in five minutes” and Voxmasq pastes
“see you in five minutes” without a final period, then presses Enter.

![The instruction editor with “chat” and “casual” as trigger phrases and a rule for rewriting messages](docs/images/settings-instruction-editor.png)

- **By voice** — say the trigger phrase at the start or end of a dictation.
- **By key** — give an instruction its [own push-to-talk button](docs/keymasq.md#own-keys-for-instructions).
- **By app** — use a [Keymasq profile](docs/keymasq.md#per-application-choices) to apply an instruction automatically in one app.
- **Always** — apply an instruction to every dictation.

Changes take effect when you save. See the [instructions guide](docs/instructions.md)
for more examples, including game macros and a custom “scratch that” command.

## Why Keymasq?

Wayland desktops handle global shortcuts and text entry differently.
[Keymasq](https://github.com/nyrda/keymasq) works at the Linux input layer,
so you can use the same controls across desktops.

- Hold a keyboard key, mouse side button, or controller button to dictate.
- Use [different shortcuts and instructions in each app](docs/keymasq.md#per-application-choices).
- Paste text, type it character by character, or combine it with macros.

Voxmasq creates and manages its own [Keymasq profile](docs/keymasq.md#push-to-talk).
Once you've added your device, you don't need to set up any remappings yourself.

## How it works

**With live drafts, most of the work happens while you speak.** When
correction is on, Voxmasq starts transcribing audio and warming up the
correction model together. Once a sentence stays unchanged for 2.5 seconds,
the model can check it while you dictate the next one.

The model returns short edits and identifies spoken instructions in the same
pass. Voxmasq checks each edit against the draft. When you release the key,
it finishes the remaining text and hands the result to Keymasq. If correction
times out, Voxmasq keeps completed edits and delivers the rest as drafted.

In the **Message** replay at the top (“Can you send me the train tickets? …”),
Voxmasq checked two sentences before the recording ended. The message and
Enter command were ready **430 ms** later.
These replays use generated speech and stop before sending any keys.
Download the [interactive replay](docs/how-it-works.html) and open it in a
browser to pause, scrub, or switch examples.

**One-pass dictation** combines transcription, correction, and spoken
instructions in one request. [Codex](docs/backends.md#openai-codex) submits
the recording when you release the key. The [OpenAI Responses API](docs/backends.md#openai-responses)
uploads audio while you speak. Both return the finished text after you stop.

## Benchmarks

We scored the text and spoken instructions together. **Correction fixed
106 drafts** without introducing errors in any that were already right.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/correction-impact-dark.svg">
  <img alt="Of 455 drafts from 91 English and German recordings by one speaker, 281 were already right, correction fixed 106, and 68 still had an error. DeepSeek V4.1 Flash Ultra Fast on the direct Fireworks API took a median of 329 ms for correction alone across 60 timed runs." src="docs/images/correction-impact-light.svg">
</picture>

<details>
<summary>How fast does local speech recognition run on my hardware?</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/local-hardware-dark.svg">
  <img alt="Local Qwen3-ASR wait after stop across AMD, NVIDIA, and Intel desktop GPUs, Steam Deck, AMD Vega iGPU, and an 8-core CPU" src="docs/images/local-hardware-light.svg">
</picture>

</details>

<details>
<summary>How much time does streaming save?</summary>

We tested one local speech model on an RX 7900 XT with correction off.
We repeated the same sample to get 11, 33, and 55 seconds of speech.
For each length, one run started transcribing as the audio played.
The other waited until the end.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/streaming-wait-dark.svg">
  <img alt="Wait after 11, 33, and 55 seconds of speech with correction off. Streaming took 0.08, 0.08, and 0.10 seconds. Starting after recording took 0.24, 0.62, and 0.89 seconds." src="docs/images/streaming-wait-light.svg">
</picture>

</details>

<details>
<summary>Compare speech models by accuracy, speed, and cost</summary>

In one pass, GPT-6.3 Astra through Codex got **89 of 91** dictations
fully right on Standard and **87 of 91** on Fast.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/correction-backends-dark.svg">
  <img alt="Accuracy, wait after release, and price by speech backend" src="docs/images/correction-backends-light.svg">
</picture>

</details>

<details>
<summary>Compare correction models by accuracy, speed, and cost</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/correction-models-dark.svg">
  <img alt="Correction model accuracy, spoken instruction safety, response times, and cost per 1,000 dictations" src="docs/images/correction-models-light.svg">
</picture>

</details>

See the [full results and methodology](docs/benchmarks.md).

## Privacy and limits

**By default, Voxmasq sends your draft to your correction provider, even
when speech recognition runs locally.** To keep both audio and text on
your machine, choose local speech recognition and turn off correction.

- **Speech recognition** — Local models process audio on your machine. Hosted
  providers receive your audio and, where supported, vocabulary hints.
- **Correction** — Your correction provider also receives vocabulary hints,
  trigger phrases, and instruction prompts.
- **Storage** — Voxmasq keeps recordings in memory. By default, service logs
  include states and timings but omit transcripts.
- **Clipboard** — With correction enabled, Voxmasq copies the final text to
  your clipboard before pasting or typing it, so you can recover it if
  delivery fails. Live typing leaves your clipboard untouched.

See [what each provider receives](docs/backends.md#privacy).

### Current limitations

- Each dictation lasts up to **60 seconds**.
- Voxmasq converts line breaks and tabs to spaces before delivery.
- The recording overlay works on Hyprland, Sway, niri, and KDE. On GNOME,
  Voxmasq uses desktop notifications instead.

## Documentation

| Guide | What you'll learn |
| --- | --- |
| [Speech recognition](docs/backends.md) | Compare models, languages, hardware requirements, and pricing |
| [Correction](docs/correction.md) | Choose a model and connect your existing subscription or API key |
| [Spoken instructions](docs/instructions.md) | Create voice commands, rewrite text, and trigger macros |
| [Vocabulary](docs/vocabulary.md) | Teach Voxmasq names, technical terms, and custom spellings |
| [Settings](docs/configuration.md) | Configure your microphone, overlay, notifications, and models |
| [Keymasq](docs/keymasq.md) | Set up shortcuts, per-app profiles, and text delivery |
| [CLI and service](docs/cli.md) | Control Voxmasq from the terminal and manage the background service |
| [Troubleshooting](docs/troubleshooting.md) | Diagnose and fix common problems |
| [Security](SECURITY.md) | Report a vulnerability privately |

## Development

Run `nix flake check` for linting and tests. See [Contributing](CONTRIBUTING.md)
for build and desktop checks and [Architecture](docs/architecture.md) for
the recording pipeline, control protocol, and backend interface.

## License

[MIT](LICENSE). See [third-party licenses](THIRD_PARTY.md) for fonts, models, and runtimes.
