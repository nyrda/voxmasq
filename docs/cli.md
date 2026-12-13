# CLI and service

Run `voxmasq --help` for the full command list. Pass `--config PATH` before any
subcommand to target an alternate config file. Settings are strictly validated
and unknown fields are rejected.

**Exit codes:** `0` success, `1` operational error, `2` invalid CLI or
configuration, `3` wait timeout, `130` interrupted (interrupting a waiting
client leaves the daemon recording, so use `cancel` explicitly).

## Setup and diagnostics

| Command | Purpose |
| --- | --- |
| `gui [--setup]` | Open the GTK 4 / libadwaita 1.7+ settings app (single instance `tools.keymasq.Voxmasq`). `--setup` returns to [Home](configuration.md#set-up-from-home) even if another page is open. |
| `setup` | Interactive setup for backend, credentials, microphone, correction engine, push-to-talk key, and systemd service. |
| `doctor` | Print a JSON health report (config, tools, GPU/model, Keymasq, correction engine, overlay). Never pastes, loads models, or calls APIs. |
| `demo [OPTIONS]` | Terminal test pipeline (Enter to start/stop, draft/timings on stderr, final text on stdout). Options: `--backend NAME`, `--seconds N`, `--sample WAV` (mono PCM16 at backend rate), `--fast`, `--no-correction`, `--terms LIST`. |
| `correct TEXT` | Run the configured correction pass on one draft without delivering (even when correction is off). Options: `--with NAME[:SLOT=VALUE]`, `--terms LIST`, `--json`. |
| `overlay [--state S]` | Preview the Wayland overlay (`recording`, `correcting`, `done`, `error`, or cycling). Requires `wlr-layer-shell`. |

```sh
voxmasq demo --sample /path/to/mono-16khz-pcm16.wav
voxmasq correct --with translate:language=French "I'll be there at five"
voxmasq overlay --state correcting
```

To generate speech samples from text (optionally in a cloned voice), run
`nix run .#tts -- "TEXT" -o speech.wav` from the repository (see
[host and desktop checks](../CONTRIBUTING.md#host-and-desktop-checks)).

## Recording controls

Controls talk to a running daemon over `$XDG_RUNTIME_DIR/voxmasq/control.sock`
and acknowledge acceptance by default. Add `--wait` to wait for capture
readiness (`start`) or completion (`stop`, `cancel`), bounded by
`--timeout SECONDS` (default `30`, does not cancel recording).

| Command | Purpose |
| --- | --- |
| `start` | Start recording (repeated `start` while connecting/recording is a no-op, busy while finishing). |
| `stop` | Stop capture, flush recognition, correct and deliver final text (or finish live typing). |
| `toggle` | Start while idle, stop while connecting/recording, no-op while finishing. |
| `cancel` | Stop and discard dictation (pastes nothing when correction is on, leaves already-typed text in live mode). |
| `status [--json]` | Show daemon state, backend readiness, last dictation error/metrics (never transcript text), correction engine, Keymasq, superkey, Wayland display, and reload status. |
| `try [--json] [--timeout S]` | Capture the next dictation (from push-to-talk or `start`/`stop`) and print it instead of delivering. Default timeout `300` s. One capturing client at a time. |
| `events [--json]` | Stream daemon state, draft, result, backend, model, and reload events until Ctrl+C. |
| `shutdown` | Cancel active work and exit the daemon. |

See [the control protocol](architecture.md#control-protocol) for the JSON
schemas of `status --json`, `events --json`, `try --json`, and `correct --json`.

## Choices at start

`start` and `toggle` accept per-dictation overrides that apply to that recording
only:

| Option | Meaning |
| --- | --- |
| `--with NAME` | Apply an [instruction](instructions.md) as if spoken first (repeatable). |
| `--with NAME:SLOT=VALUE` | Apply an instruction and fill a `{slot}` in its prompt (quote values with spaces). |
| `--terms LIST` | Merge a named [term list](vocabulary.md#named-term-lists) on top of the default list (repeatable). |
| `--correction`, `--no-correction` | Force the [correction pass](correction.md) on or off for this dictation. |

```sh
voxmasq start --with type
voxmasq start --terms wow
voxmasq start --with guild --with send
voxmasq start --with "translate:language=Brazilian Portuguese"
voxmasq start --no-correction
```

Spoken instructions still apply on top, and a spoken insert mode overrides a
chosen one. Empty recordings send nothing. Unknown names and choices
incompatible with live typing (prompted, paste, or clipboard-only instructions)
are rejected before recording starts. Bind these in Keymasq profiles for
[per-application choices](keymasq.md#per-application-choices).

## Configuration commands

Configuration commands validate changes, save `config.toml` while preserving
comments and layout (writing only non-default values), and apply immediately to
an idle daemon (reporting busy during recording). Changes that leave backend
settings untouched keep a loaded local model in memory.

| Command | Purpose |
| --- | --- |
| `settings` | Print every active setting as TOML with `# default` comments. |
| `backend list [--json]` | List backends, models, hosts, saved keys, and the active backend. |
| `backend models NAME [--json]` | List selectable models or setups for a backend (e.g. Vercel AI Gateway streaming catalog). |
| `backend configure NAME [--set K V]` | Configure a backend interactively or via `--set`. Hosted keys are prompted hidden, verified with the provider, and stored in `credentials/` (`0600`). |
| `backend set NAME` | Switch active backend (closes previous backend, local model loads lazily on next recording). |
| `backend remove-key NAME [--force]` | Delete the saved key file in `credentials/` and its `api_key_file` entry (refuses active backend unless `--force`). |
| `model list [--json]` | List Qwen3-ASR models (`1.7b`, `0.6b`), download progress, and setups (`large-gpu`, `small-gpu`, `small-cpu`). |
| `model download NAME [--json]` | Download or resume `1.7b` or `0.6b` with SHA-256 verification (Ctrl+C preserves partial download, `--json` streams progress lines). |
| `model use SETUP` | Download if needed and configure `qwen-local` for `large-gpu`, `small-gpu`, or `small-cpu`. |
| `model verify NAME [--json]` | Re-verify installed model hashes (exit `1` on mismatch). |
| `model remove NAME [--force] [--json]` | Remove a model and partial files (refuses models in use unless `--force`). |
| `microphone list [--json]` | List PipeWire sources with connection type, vendor, and system default. |
| `microphone set NAME\|auto` | Select a validated PipeWire source or `auto` (PipeWire default). |
| `microphone level [NAME] [--seconds N]` | Show a live audio level bar for the configured or named source. |
| `correction show` | Show active `[correction]` settings with defaults marked. |
| `correction check [--json]` | Test the configured engine on a short draft (even while off) and print advice on failure. |
| `correction models [SEARCH]` | List engine-reported models (`--engine`, `--refresh`, `--json`). |
| `correction set [OPTIONS]` | Set `--engine`, `--model`, `--reasoning`, `--speed`, `--timeout`, or `--command` (`default` resets, changing `--engine` resets model/reasoning). |
| `correction on`, `correction off` | Enable correction or switch to live typing. |
| `output show`, `output set [OPTIONS]` | Show or update `--insert` (`paste`/`type`/`clipboard`), `--paste-shortcut`, `--[no-]trailing-space`, `--[no-]overlay`, `--overlay-position` (`top`/`bottom`), and `--[no-]notifications` (`default` resets). |
| `push-to-talk set [--timeout S]` | Capture one pressed key/button via Keymasq (default `60` s) and write the Voxmasq superkey and profile. |
| `push-to-talk show [--json]` | List all inputs bound to the Voxmasq superkey across Keymasq profiles. |
| `push-to-talk refresh`, `remove` | Repoint Voxmasq-managed superkeys to this executable, or remove unmodified Voxmasq profile/superkeys. |
| `vocabulary ...` | Manage term lists and replacements: `list [--list NAME]`, `terms create\|rename\|delete\|default`, `term add\|remove [--list NAME] TERM...`, `suggest [--list NAME] [--count N] [--yes] TOPIC`, `add SOURCE TARGET [--force]`, `remove SOURCE`, `test TEXT`, `teach PHRASE`. See [Vocabulary](vocabulary.md). |

**Common examples:**

```sh
voxmasq backend configure qwen-local --set idle_timeout_seconds 300
voxmasq backend configure voxtral-api --set region eu
voxmasq model use small-cpu
voxmasq correction set --engine codex --model gpt-6.2-sol --reasoning low
voxmasq output set --paste-shortcut ctrl+shift+v --overlay-position top
```

**Backend `--set` options:**

| Backend | Key settings and defaults | Env key override |
| --- | --- | --- |
| `qwen-local` | `model` (`auto`/`1.7b`/`0.6b`), `device` (`auto`/`gpu`/`cpu`), `threads` (`0`), `chunk_ms` (`160`), `idle_timeout_seconds` (`0`) | — |
| `voxtral-api` | `region` (`global`/`eu`/`us`), `api_key_file` | `MISTRAL_API_KEY` |
| `muse-api` | `sample_rate` (`24000` or `16000`), `chunk_ms` (`80` or `160`), `api_key_file` | `META_API_KEY` |
| `inworld-api` | 16 kHz, `chunk_ms` (`80` or `160`), `api_key_file` (Basic/Base64 credential) | `INWORLD_API_KEY` |
| `vercel-api` | `model` (`microsoft/mai-transcribe-2-streaming`), `sample_rate` (`16000`), `chunk_ms` (`80`), `mode` (`verbatim` or `smart`, Google's models only), `api_key_file` | `AI_GATEWAY_API_KEY` |
| `openai-api` | 24 kHz (`gpt-live-transcribe`), `chunk_ms` (`80` or `160`), `api_key_file` | `OPENAI_API_KEY` |
| `gemini-api` | 16 kHz (`gemini-transcribe-live-1`), `chunk_ms` (`80`, `100`, or `160`), `mode` (`verbatim` or `smart`), `api_key_file` | `GEMINI_API_KEY` |
| [`openai-responses`](backends.md#openai-responses) | 16 kHz, `model` (default `gpt-6.3-astra`), `speed` (`standard` or `fast`), `api_key_file`. One result at stop. | `OPENAI_API_KEY` |
| [`openai-codex`](backends.md#openai-codex) | 16 kHz, `model` (default `gpt-6.3-astra`), `command` (`codex`), `speed` (`standard`, `fast`, or `ultrafast` when offered). Check audio models and speeds with `voxmasq backend models openai-codex --json`. One audio turn at stop. | ChatGPT login in Codex |

Environment variables must be present in the daemon's environment to apply, so
credential files are usually simpler under systemd. See
[Qwen models](configuration.md#qwen-models) and [backends](backends.md).

### Instruction commands

All instruction commands validate the full `instructions.toml` file before
saving and edit only the target table, keeping comments and other tables intact.

| Command | Purpose |
| --- | --- |
| `instructions list` | List active instructions, phrases, missing shipped defaults, and own keys. |
| `instructions set NAME [OPTIONS]` | Add or update an instruction: `--say PHRASE` (repeatable), `--no-say`, `--at`, `--prompt`, `--insert`, `--paste-shortcut`, `--before`, `--after`, `--terms LIST` (repeatable), `--no-terms`, `--[no-]always`, `--[no-]stream`, `--[no-]discard`. Pass `""` or `default` to clear a field. |
| `instructions rename OLD NEW` | Rename an instruction table in place and update its own key if present. |
| `instructions remove NAME` | Remove an instruction table and its own key (refused if bound in a user Keymasq profile). |
| `instructions key NAME [OPTIONS]` | Create/update Keymasq superkey **Voxmasq NAME** (`--value SLOT=VALUE`, `--press` to bind in Voxmasq profile, `--remove` to delete). See [own keys](keymasq.md#own-keys-for-instructions). |
| `instructions restore [NAME ...]` | Restore named shipped instructions (replacing them) or add all missing shipped ones. |

```sh
voxmasq instructions set search --say "look up" --before "<shortcut:ctrl+l><wait:100>" --after "<enter>"
voxmasq instructions key translate --value language=German --press
```

## AppImage

Running the AppImage with no arguments opens the settings app. All commands run
per-user without root (and refuse to run as root).

| Command | Purpose |
| --- | --- |
| `./Voxmasq-VERSION-x86_64.AppImage --install [--no-service]` | Unpack into `~/.local/share/voxmasq/runtime/<sha256>`, update `current`, install `~/.local/bin/voxmasq`, desktop entry, icons, repoint superkeys, and install `voxmasq.service`. Run from installed `voxmasq` to repair. |
| `voxmasq --appimage-status` | Print installation state as `key=value` lines. |
| `voxmasq --check-update` | Check latest GitHub release (`installed_version`, `available_version`, `update_available`, `release_url`). |
| `voxmasq --self-update` | Verify GPG signature and SHA-256 (`gpg` + `curl`/`wget`), atomically switch `current`, refresh integration, and restart the service. Flags: `--allow-downgrade`, `--allow-unsigned` (only with `VOXMASQ_APPIMAGE_UPDATE_BASE_URL`). |
| `voxmasq --uninstall [--purge]` | Remove unit, wrapper, menu entry, and runtimes. Keeps config, models, and Keymasq files unless `--purge` is passed. |

`XDG_DATA_HOME`, `XDG_CONFIG_HOME`, and `VOXMASQ_APPIMAGE_BIN_DIR` relocate
install paths. Existing user-edited units, superkeys, or unrelated
`~/.local/bin/voxmasq` files are never overwritten. See
[packaging/appimage/README.md](../packaging/appimage/README.md#commands-for-the-settings-app).

## Service

`voxmasq daemon` runs the service in the foreground (`--backend`, `--output`
override config). It listens on `$XDG_RUNTIME_DIR/voxmasq/control.sock` and
shares a single-instance lock with `voxmasq demo`. The microphone stays closed
while idle.

```sh
voxmasq service install     # write ~/.config/systemd/user/voxmasq.service, enable, restart (--force overrides)
voxmasq service start       # start systemd's unit, or install if missing (--restart restarts running)
voxmasq service status      # report unit path, command, and state as JSON
voxmasq service uninstall   # stop, disable, and remove a Voxmasq-written unit
journalctl --user -u voxmasq.service
```

`service install` sets `ExecStart` to the running `voxmasq` (or
`VOXMASQ_EXECUTABLE`, preferring `PATH` such as `~/.nix-profile/bin/voxmasq`
over Nix store paths) and refuses to overwrite unmanaged units or shadow
distro/NixOS units without `--force`. Systemd services need `PATH` (for the
correction engine) and `WAYLAND_DISPLAY` (auto-imported from the user manager on
the next recording if exported after service start).

| Packaging | Unit location | Update | Remove |
| --- | --- | --- | --- |
| AppImage | Written by `--install` (`voxmasq service install`) | `voxmasq --self-update` | `voxmasq --uninstall` (add `--purge` for data) |
| AUR (`voxmasq` / `voxmasq-bin`) | `/usr/lib/systemd/user/voxmasq.service` | Upgrade with AUR helper, then `systemctl --user restart voxmasq.service` | `systemctl --user disable --now voxmasq.service`, then `pacman -R voxmasq` |
| [DEB / RPM](packages.md) | `/usr/lib/systemd/user/voxmasq.service` | Upgrade with the package manager, then restart the user service | Disable the user service, then remove `voxmasq` with the package manager |
| Nix profile | Written by `voxmasq service install` (systemd refuses linking store symlinks) | `nix profile upgrade NAME`, then restart service | `voxmasq service uninstall`, then `nix profile remove NAME` |
| Source / wheel | Written by `voxmasq service install` | Reinstall build, then restart service | `voxmasq service uninstall`, then remove package |

## Nix profile

If you use a NixOS or Home Manager module, follow the
[module instructions](#nixos-and-home-manager) instead.
For a standalone profile, [install and start Keymasq](https://github.com/nyrda/keymasq#quick-start)
first. Choose one package.

```sh
nix profile add github:nyrda/voxmasq            # Vulkan GPU or CPU, plus hosted backends
nix profile add github:nyrda/voxmasq#api        # hosted backends only
nix profile add github:nyrda/voxmasq#qwen-cuda  # NVIDIA CUDA, experimental
```

Run `voxmasq service install`, then follow [first run](../README.md#first-run).

## NixOS and Home Manager

Add both inputs to your existing flake. Keymasq's NixOS module provides
the system daemon, device rules and graphical session service. Set
`installPackage` to get its device setup app too.

```nix
inputs.keymasq.url = "github:nyrda/keymasq";
inputs.voxmasq.url = "github:nyrda/voxmasq";
```

With `outputs = inputs@{ nixpkgs, ... }: ...`, add these entries to your
host's `nixosSystem` modules list alongside your existing configuration:

```nix
modules = [
  ./configuration.nix
  inputs.keymasq.nixosModules.default
  inputs.voxmasq.nixosModules.default
  {
    services.keymasq.enable = true;
    services.keymasq.installPackage = true;
    services.voxmasq.enable = true;
  }
];
```

For **Home Manager**, keep Keymasq in the system configuration. Remove
the Voxmasq import and option there and add the following to the user's
Home Manager module, with `inputs` in scope:

```nix
imports = [ inputs.voxmasq.homeManagerModules.default ];
services.voxmasq.enable = true;
```

Either Voxmasq module accepts `services.voxmasq.package`, for example
`inputs.voxmasq.packages.x86_64-linux.api` for hosted backends only, or
`inputs.voxmasq.packages.x86_64-linux.qwen-cuda` for experimental CUDA.
Rebuild, sign back into your desktop and follow [first run](../README.md#first-run).
The module manages `voxmasq.service`. Don't run `voxmasq service install`.
Settings and downloaded models stay in your home directory.

For prebuilt binaries (including CUDA libraries for `qwen-cuda`), add the caches
below and leave `inputs.voxmasq.inputs.nixpkgs.follows` unset:

```nix
nix.settings = {
  extra-substituters = [
    "https://nyrda.cachix.org"
    "https://nix-community.cachix.org"
  ];
  extra-trusted-public-keys = [
    "nyrda.cachix.org-1:IKefPxDzPCAByUwqWZvj/cjAcH++i/fkImbQexBNQts="
    "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
  ];
};
```
