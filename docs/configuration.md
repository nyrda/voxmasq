# Configuration

Open **Voxmasq** from your application menu (or run `voxmasq gui`). Every change
validates automatically and applies to the running service without a restart.
For headless or scripted setup, every page has matching
[CLI commands](cli.md#configuration-commands).

## First run

After you choose a speech model and push-to-talk key, the wizard offers two
ways to deliver live drafts. You can reopen it from **Set Up Again…** in
the main menu.

- **Correct the text and follow spoken instructions** uses an installed
  [correction engine](correction.md#set-it-up). **Check and Continue** sends
  a sample sentence with your [vocabulary hints and instructions](backends.md#privacy)
  to the selected provider. The wizard saves the choice only if the check
  succeeds. If it fails, you can retry or **Continue Without Correction**.
- **Type as I speak** skips the check and turns correction off. The wizard
  suggests this when it finds no engine or you previously disabled correction.
  You can enable correction later on the **Correction** page.

The wizard shows the model before you check it. It keeps an explicitly
configured model. Otherwise, Codex uses the latest Terra it lists and Claude
Code uses its Sonnet alias when available. You can change either model later
on the **Correction** page.

With **pi**, open **Model** to search by name or provider, browse the available
models, or enter a model ID. For [fast, accurate correction](benchmarks.md#correction-models),
the wizard recommends **DeepSeek V4.1 Flash** whenever pi lists it and you
haven't already chosen a model. If several providers or variants are available,
**Choose…** lets you pick one. Speed and cost depend on the provider.
Selecting a model sends nothing until **Check and Continue**. If the default
ChatGPT model is unavailable and you have no saved choice, select a model
before continuing. Voxmasq won't choose a different provider for you.

One-pass models skip the engine choice and use the current correction setting.
With **Try it** in focus, test your key without copying text or sending keys to
another app. With correction on, try “Good morning, send” to preview both the
message and the Enter key.

## Settings app

| Page | Configure |
| --- | --- |
| **Home** | Service status, push-to-talk key capture, and **Try it** without pasting |
| **Transcription** | Microphone and level meter, local Qwen3-ASR setups and downloads, provider keys, OpenAI models and speeds, Mistral region, Vercel model, and Google's Smart transcription |
| **Correction** | Enable/disable correction, choose engine (`pi`, Claude Code, Codex), pick a model and OpenAI speed tier, and run **Check correction** |
| **Instructions** | Create, edit, and rename spoken or `--with` [instructions](instructions.md) and assign dedicated keys |
| **Vocabulary** | Manage custom terms, phrase [replacements](vocabulary.md), and guided microphone training (**Teach**) |
| **Output** | Delivery mode (`paste`, `type`, `clipboard`), paste shortcut, trailing space, overlay toggle/position, and notifications |

In **Transcription**, click a provider’s name to expand its settings. Use the
circle on the left to choose which provider receives your audio. You can edit
an inactive provider without switching to it. **OpenAI via Codex** and
**OpenAI Responses** each remember their own model and speed, independent of
the **Correction** page. Both default to GPT-6.3 Astra. Codex lists models
with audio input and shows **Ultrafast** only when available for the selected
model. For the Responses API you can enter another compatible model ID.

Hosted provider keys are checked with the provider on save and stored in private
`0600` files under `~/.config/voxmasq/credentials/`, never in `config.toml`.
Environment variables (`MISTRAL_API_KEY`, `META_API_KEY`, `INWORLD_API_KEY`,
`AI_GATEWAY_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`) override saved files
when set in the daemon's environment.

## Qwen models

On the **Transcription** page (or via `voxmasq model use`), pick one of three
local setups. With `model` and `device` on `auto`, Voxmasq picks 1.7B on a GPU
and 0.6B on the CPU.

| Setup | Model | Device | Download |
| --- | --- | --- | --- |
| `large-gpu` | Qwen3-ASR 1.7B | Vulkan GPU | 2.8 GB |
| `small-gpu` | Qwen3-ASR 0.6B | Vulkan GPU | 1.2 GB |
| `small-cpu` | Qwen3-ASR 0.6B | CPU | 1.2 GB |

Models download from pinned Hugging Face revisions
([1.7B](https://huggingface.co/ggml-org/Qwen3-ASR-1.7B-GGUF),
[0.6B](https://huggingface.co/ggml-org/Qwen3-ASR-0.6B-GGUF)) with SHA-256
verification into `~/.local/share/voxmasq/models` (or `$XDG_DATA_HOME/voxmasq/models`,
overridden by `VOXMASQ_QWEN_MODELS`). Downloads check free space, resume after
interruption, and respect `HF_ENDPOINT`, `https_proxy`, and `no_proxy`. The
daemon detects added or removed models without a restart. See
[models and devices](backends.md#models-and-devices) for speed and memory usage.

Switching to a hosted backend releases the local worker and its GPU memory. By
default `qwen-local` stays loaded after the first dictation. To unload GPU
memory automatically after idle time, set `idle_timeout_seconds` (for example
`voxmasq backend configure qwen-local --set idle_timeout_seconds 300`). The next
dictation buffers speech in RAM while reloading (`Loading model` in the overlay).

## Overlay and notifications

Configure both on the **Output** page:

![Voxmasq settings app Output page showing delivery mode, paste shortcut, overlay, and notifications](images/settings-output.png)

- **Overlay:** spawns only while recording and exits after the result fades out.
  Requires a `wlr-layer-shell` compositor (Hyprland, Sway, niri, KDE, not
  GNOME). On Hyprland, add `layerrule = blur, voxmasq` for background blur. Nix
  and AppImage bundle Inter beside the binary, while other installs use system
  Inter or fontconfig's default sans-serif. Preview with `voxmasq overlay`.
- **Notifications:** show recording states and errors, never transcript text.
  While the overlay runs, it replaces all notifications except errors.

## Config files and advanced options

Use the header menu's **Open Config Folder** or **Open Config File** to inspect
or version-control your files under `~/.config/voxmasq/` (or
`$XDG_CONFIG_HOME/voxmasq/`):

- `config.toml` — main settings (see [examples/config.toml](../examples/config.toml)
  for every key and default, or run `voxmasq settings` to print active values)
- `instructions.toml` — [instructions](instructions.md), seeded with defaults when missing
- `vocabulary.toml` and `terms/*.txt` — [vocabulary](vocabulary.md) replacements and named term lists
- `credentials/` — private `0600` provider keys

Hand-edited files hot-reload automatically when idle (`Settings loaded`
notification for `config.toml`, keeping the previous settings if invalid).
Leaving backend settings untouched keeps a loaded local model in memory.

A few fine-tuning options live in `config.toml` or the CLI rather than the
settings app: `idle_timeout_seconds`, CPU `threads`, and `chunk_ms` under
`[backends.qwen-local]`, `reasoning`, `command`, and `timeout_seconds` under
`[correction]`, `margin` under `[overlay]`, key timings (`paste_settle_ms`,
`down_ms`, `pause_ms`, `ordered`, `session_socket`) under `[keymasq]`, and
`output = "stdout"`.
