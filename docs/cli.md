# CLI and service

`voxmasq --help` lists commands. `--config PATH` before the command selects a
configuration file. Settings are validated strictly; unknown fields are errors.

## Service

`voxmasq daemon` runs the dictation service in the foreground. It owns the
selected backend and listens on `$XDG_RUNTIME_DIR/voxmasq/control.sock`. That
directory is private to the user. The demo and daemon share a single-instance
lock. A systemd user unit runs it:

```sh
voxmasq service install     # write the unit for this voxmasq, enable and start it
voxmasq service start       # start the unit systemd has, or install this one
voxmasq service status      # the unit, the command it runs, and its state, as JSON
voxmasq service uninstall   # stop, disable, and remove the unit
journalctl --user -u voxmasq.service
```

`install` writes `~/.config/systemd/user/voxmasq.service`, or under
`$XDG_CONFIG_HOME`, with `ExecStart` set to the `voxmasq` that ran it, then
reloads systemd, enables the unit, and restarts it so a changed executable
takes over. That is the script that started the command, or else `voxmasq` on
`PATH` as found there, so `~/.nix-profile/bin/voxmasq` stays valid across
profile upgrades. `VOXMASQ_EXECUTABLE` names another one. The command marks
the file it writes and refuses to replace or remove a unit it did not write,
such as one Home Manager links. It also refuses to shadow a unit systemd
already loads from elsewhere, such as a distribution's or the NixOS module's.
`install --force` overrides both. `start` starts the unit systemd loads,
enabling it first when it is disabled, and runs `install` when systemd has none;
`--restart` restarts a running service. The settings app and `setup` start the
service the same way. `status` reports which file systemd loads the unit from
and exits nonzero when it cannot reach the user manager.

Packages may ship the unit instead, from `packaging/systemd/voxmasq.service`
with their own executable path:

| Packaging | Unit | `ExecStart` |
| --- | --- | --- |
| Distribution package | `/usr/lib/systemd/user/voxmasq.service` | `/usr/bin/voxmasq daemon` |
| Nix package | `share/systemd/user/voxmasq.service` in the package | `%h/.nix-profile/bin/voxmasq daemon` |
| NixOS and Home Manager modules | Defined by the module | The package's store path |
| Any other install | Written by `voxmasq service install` | The running `voxmasq` |

A distribution's unit needs only `systemctl --user enable --now voxmasq.service`.
The user manager does not search the Nix profile's unit directory, so Nix
profile installs use `voxmasq service install`, or copy the packaged unit with
`install -Dm644 -t ~/.config/systemd/user ~/.nix-profile/share/systemd/user/voxmasq.service`.
`systemctl --user link` refuses the profile's file, which is a symlink into the
Nix store.

## NixOS and Home Manager

The flake provides `homeManagerModules.default` and `nixosModules.default`.
Both install the package and define `voxmasq.service` with the package's store
path, so there is no link step and rebuilds pick up upgrades. Add the flake as
an input and enable the service:

```nix
{
  inputs.voxmasq.url = "github:nyrda/voxmasq";
  # In your Home Manager or NixOS configuration:
  imports = [ inputs.voxmasq.homeManagerModules.default ]; # or nixosModules.default
  services.voxmasq.enable = true;
}
```

To run `qwen-local` through CUDA on NVIDIA, set
`services.voxmasq.package = inputs.voxmasq.packages.x86_64-linux.qwen-cuda;`
(experimental), or `.api` for hosted backends only. The modules install no
Qwen3-ASR model: `voxmasq setup` or `voxmasq model download` fetches one into
your home folder, see [model commands](#model-commands).
The NixOS module defines the user service for every user; the Home Manager
module covers one. Configuration and credentials stay in `~/.config/voxmasq`
and are managed with `voxmasq setup` and the configuration commands, not by
the modules.

To use the prebuilt Vulkan worker, add the caches to your NixOS
configuration and leave `inputs.voxmasq.inputs.nixpkgs.follows` unset; a
different nixpkgs changes the runtime's hash and rebuilds it. The
nix-community cache provides NVIDIA's CUDA libraries for `qwen-cuda`:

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

## AppImage

The AppImage runs every `voxmasq` command, and these of its own. Started
without arguments, it opens the settings app, which runs them for you:
installing a loose AppImage, and checking for and installing updates.

```sh
./Voxmasq-VERSION-x86_64.AppImage             # the settings app
./Voxmasq-VERSION-x86_64.AppImage --install   # install for this user, or repair
voxmasq --appimage-status                     # the installation's state, as key=value lines
voxmasq --check-update                        # whether a newer release is out
voxmasq --self-update                         # install it
voxmasq --uninstall                           # remove it
```

`--install` unpacks the AppImage into
`~/.local/share/voxmasq/runtime/<sha256>` and points
`~/.local/share/voxmasq/runtime/current` at it. It writes the `voxmasq`
wrapper in `~/.local/bin` and the menu entry and icons in `~/.local/share`,
runs `voxmasq push-to-talk refresh`, which points the Keymasq superkeys
Voxmasq wrote for another installation at the wrapper, and runs
`voxmasq service install`. The unit, the menu entry, and the superkeys all run
the wrapper, so they survive updates and never point into the AppImage.
`--install --no-service` skips the unit. Run from the installed `voxmasq`,
`--install` repairs the installation from the active runtime. It refuses to
replace a `~/.local/bin/voxmasq` from another installation, keeps a unit it did
not write, and keeps a superkey you changed. `XDG_DATA_HOME`,
`XDG_CONFIG_HOME`, and `VOXMASQ_APPIMAGE_BIN_DIR` move these places.

`--self-update` reads the manifest of the latest GitHub release, checks its
signature with the key the AppImage carries, downloads the AppImage, and
checks its SHA-256. It needs `gpg` and `curl` (or `wget`) on the host. Only then does it unpack the release, switch `current` to
it in one step, refresh the wrapper, menu entry, and superkeys, and restart a
service that was enabled or running. `--allow-downgrade` installs an older
release. `--allow-unsigned` skips the signature check, is meant for testing
only, and works only with a test channel in `VOXMASQ_APPIMAGE_UPDATE_BASE_URL`. `--check-update` prints `installed_version`, `available_version`,
`update_available`, and `release_url`, the release's page with its notes.

`--uninstall` stops and removes the unit when it runs the wrapper, then
removes the wrapper, the menu entry, and the runtimes. Settings and credentials
in `~/.config/voxmasq`, models in `~/.local/share/voxmasq/models`, and the
Keymasq superkeys and Voxmasq profile stay. `--uninstall --purge` removes them
as well, with `voxmasq push-to-talk remove`, which keeps a profile changed in
Keymasq and each superkey another profile runs. None of these commands needs root, and they
refuse to run as root. The settings app runs the same commands, see
[packaging/appimage](../packaging/appimage/README.md#commands-for-the-settings-app).

## Update and remove

With the AppImage, use `voxmasq --self-update` and `voxmasq --uninstall`, see
[AppImage](#appimage). On Arch Linux, upgrade `voxmasq` or `voxmasq-bin` with
your AUR helper and run `systemctl --user restart voxmasq.service` when
dictation is idle. With Nix, use `nix profile list` to find the installed
Voxmasq entry. Its name depends on where it was installed from. Upgrade that
entry with `nix profile upgrade NAME`, then run
`systemctl --user restart voxmasq.service` when dictation is idle. A unit
copied from the package instead needs copying again and
`systemctl --user daemon-reload` first, in case it changed. After a build from
source, install the new build and restart the service the same way.

To remove Voxmasq, first run `voxmasq service uninstall`, or
`systemctl --user disable --now voxmasq.service` for a unit you did not write
with it. Then remove the package: with Nix `nix profile remove NAME` using that
entry's name, or on Arch Linux `pacman -R voxmasq` (or `voxmasq-bin`). Settings
and credentials remain in `~/.config/voxmasq` and can be removed separately if
no longer needed.

## Foreground operation

```sh
voxmasq daemon
voxmasq daemon --backend voxtral-api --output stdout
```

The microphone stays closed while idle. Local mode loads the model on first
dictation and keeps it loaded by default; `idle_timeout_seconds` can unload it
after an idle interval. API mode has no idle inference connection. Service stop, SIGTERM, or
`voxmasq shutdown` cancels active work and releases resources. To finish pending
text first, call `voxmasq stop --wait` before stopping the service.

The service inherits the systemd user manager's environment. The correction
engine (`pi`, `claude`, or `codex`) must be on that `PATH`, and the overlay and
the clipboard need `WAYLAND_DISPLAY`. Many sessions import these at login; if
yours does not, run `systemctl --user import-environment PATH WAYLAND_DISPLAY`
and restart the service, or set `command` under `[correction]` to an absolute
path. A service that started before the compositor exported `WAYLAND_DISPLAY`
takes the user manager's at its next recording, without a restart.

## Recording controls

| Command | Meaning |
| --- | --- |
| `start` | Start recording; repeated start during connection/recording is a no-op |
| `stop` | Stop capture, flush recognition, then correct and deliver the final text, or finish live typing |
| `toggle` | Start while idle; stop while connecting/recording; no-op while finishing |
| `cancel` | Stop and discard the dictation; with correction on nothing is pasted, with live typing already typed text remains |
| `status` | The state, the backend and whether it is loaded, why the last dictation failed or what went wrong in its delivery, the correction engine and whether its command is found, the Keymasq session, the push-to-talk superkey, the Wayland display for the clipboard and the overlay, and a configuration file that failed to load |
| `status --json` | The same as JSON, with the last recording's metrics but no transcript text, see [the control protocol](architecture.md#commands) |
| `shutdown` | Cancel recording and exit the daemon |

Controls require a running daemon. They acknowledge acceptance by default.
`start --wait` waits for capture readiness. API connection setup can still be
running; opening audio is buffered and sent when the session is ready. `stop --wait` and `cancel --wait`
wait for completion. `--timeout SECONDS` defaults to 30 and only limits waiting;
it does not cancel a recording or replay text. Another client can still cancel
while one client waits. Use a second start only after the previous recording has
finished; start during flushing, correcting, or draining reports busy.

### Choices at start

`start` and `toggle` take options for the dictation they start:

| Option | Meaning |
| --- | --- |
| `--with NAME` | Apply an [instruction](instructions.md) as if it were said first. Repeat it for several. |
| `--with NAME:SLOT=VALUE` | Apply an instruction and fill a slot of its prompt, such as `translate:language=English` |
| `--correction`, `--no-correction` | Turn the [correction pass](correction.md) on or off for this dictation |

```sh
voxmasq start --with type             # type instead of paste
voxmasq start --with clean-up         # clean up without saying "clean up"
voxmasq start --with guild --with send
voxmasq start --with translate:language=English
voxmasq start --no-correction         # type live while you speak
```

An instruction whose `prompt` has a word in braces, such as `{language}`,
needs a value for each one, given once per slot as `--with NAME:SLOT=VALUE`.
Voxmasq writes the value into the prompt, so the model gets a fixed
instruction such as "Translate the text into English". Quote values with
spaces: `--with "translate:language=Brazilian Portuguese"`.

Instructions without phrases can be chosen too, such as the shipped `paste`.
`voxmasq instructions list` shows every name. Spoken instructions still apply
on top, and a spoken insert mode wins over a chosen one. A chosen prompt
applies like a spoken one: it is named to the model with every sentence, and
a reply that does not rewrite the text counts as failed. A recording that heard nothing sends nothing, so chosen
controls such as Enter never play on their own. With correction off, chosen
instructions still apply to the live typing, see
[live typing](keymasq.md#chosen-instructions-while-typing-live). Unknown names
are rejected before recording starts, and so are choices live typing cannot
honor: instructions with a prompt, and ones that paste or only copy. The choices
last for this dictation only. Bind them in Keymasq profiles to choose per
application, see [Keymasq bindings](keymasq.md#per-application-choices).

### Watching and trying dictation

```sh
voxmasq events            # states, drafts, results, backend changes, and reloads
voxmasq events --json     # the same as JSON lines
voxmasq try               # capture the next dictation and print it
voxmasq try --json --timeout 60
```

`events` prints the daemon's [event stream](architecture.md#events) until
you press Ctrl+C or the daemon stops: one line per state change, draft
update, result with its final text, backend readiness change, and reload of
the configuration folder, which names a file that failed to load.

`try` captures the next dictation, however it is started: hold your
push-to-talk key, or run `voxmasq start` and `voxmasq stop` elsewhere. The
whole pipeline runs, with the overlay, correction, and instructions, but the
final text goes to `try` instead of the focused application. It prints the
draft while you speak and then the final text on stdout, with the draft, the
instructions heard with their slot values, and what delivery would have done
on stderr. Instructions that only change delivery, such as send, type, and
copy, are reported and not carried out. `--json` prints the events instead,
`--timeout` limits the wait for a dictation to the given seconds, 300 by
default. Only one client captures at a time, so a second `try` fails while
one waits. Capture ends when `try` exits. See
[capture](architecture.md#capture).

Exit status is 0 for success, 1 for an operational error, 2 for invalid CLI or
configuration, 3 for a wait timeout, and 130 for an interrupted CLI. Interrupting
a waiting control client leaves the daemon recording; use `cancel` explicitly.

## Settings app

`voxmasq gui` opens the settings app, which the desktop entry
`tools.keymasq.Voxmasq` starts too. It runs once per user: starting it again
shows the open window. `--setup` opens its first run, which it also opens by
itself for a new user, one without `config.toml` who has not finished or
skipped it. It needs PyGObject, GTK 4, and libadwaita 1.7 or newer.

The app is a front end to the commands on this page. It writes the same files,
which a running daemon picks up by itself, downloads models in-process like
`voxmasq model`, and talks to the daemon only through the
[control protocol](architecture.md#control-protocol), so it works whether or
not the daemon runs:

| In the app | From the CLI |
| --- | --- |
| Home: service state, Start, Restart, Install | `voxmasq service status`, `start`, `install` |
| Home: Keymasq, transcription, and correction state | `voxmasq status`, `voxmasq doctor` |
| Home and first run: Try it | `voxmasq try` |
| Transcription: microphone | `voxmasq microphone list`, `microphone set NAME` |
| Transcription: the microphone's level | `voxmasq microphone level` |
| Transcription: the setups on this computer, download, cancel, remove | `voxmasq model use SETUP`, `model download`, Ctrl+C, `model remove` |
| Transcription: each provider's model and key | `voxmasq backend list` |
| Transcription: a provider, Set Up, Change Key, region | `voxmasq backend configure NAME`, `backend set NAME` |
| Transcription: Remove Key | `voxmasq backend remove-key NAME` |
| Transcription: Vercel AI Gateway's Model | `voxmasq backend models vercel-api`, `backend configure vercel-api --set model MODEL`, with `--set sample_rate RATE` for a model that takes one rate |
| Push-to-talk: press the key | `voxmasq push-to-talk set`, `push-to-talk show` |
| Correction: on or off, engine, model, speed | `voxmasq correction on`, `off`, `set --engine`, `--model`, `--speed` |
| Correction: the model picker and its search | `voxmasq correction models [SEARCH]` |
| Correction: Check correction | `voxmasq correction check` |
| Instructions: the list, New, Save, Delete | `voxmasq instructions list`, `instructions set NAME`, `remove NAME` |
| Instructions: a new name in the editor | `voxmasq instructions rename OLD NEW` |
| Instructions: Restore Shipped | `voxmasq instructions restore` |
| Instructions: Own key | `voxmasq instructions key NAME`, `--value SLOT=VALUE`, `--press`, `--remove` |
| Instructions: Test | `voxmasq correct TEXT` |
| Vocabulary: terms | `voxmasq vocabulary term add TERM`, `term remove TERM` |
| Vocabulary: replacements and their test | `voxmasq vocabulary add`, `remove`, `test` |
| Vocabulary: Teach a word | `voxmasq vocabulary teach WORD` |
| Output: delivery, overlay, notifications | `voxmasq output show`, `output set` |
| AppImage, before the settings: Install, Install Again | `./Voxmasq-VERSION-x86_64.AppImage --install` |
| AppImage, Home and Updates: Check Now, Update, release notes | `voxmasq --check-update`, `--self-update`, the `release_url` it prints |

Picking a setup whose model is not installed downloads it first and selects
it once installed, as `model use` does, while the download continues in the
background. Closing the app stops a download, which resumes from where it
stopped next time. A provider without a key shows Set Up, which names its
model and where it is hosted, links to the provider's console and to its
section in [backends](backends.md), and checks the key with the provider before
it saves it, as `backend configure` does. Remove Key deletes the key Voxmasq
saved, and warns first when the provider is the one in use, since dictation
then stops until it has a key again.

The microphone's level shows below its name while the page is on screen and
the app has the focus, its own menus and dialogs included. It reads the
microphone through a `pw-record` stream of its own, 20 times a second, which
PipeWire mixes beside any other, so it never takes the microphone from a
dictation. It stops when the page is hidden, the daemon starts a dictation,
or, after a moment, another app takes the focus or the window is minimized,
and starts again after. While it is stopped, or when the level cannot be read,
the meter stays in its place, empty and dimmed.

Correction says which engines are installed, as the daemon finds them on its
`PATH`, and links to their setup. It installs and logs into none. Check
correction corrects a short sentence, in the daemon or, without one, in the
app. The instruction editor checks a change with the checks the daemon runs on
the whole file before it saves, and keeps fields it does not show, such as key
timing, which **Open File** edits. Teach a word needs the daemon, as `vocabulary
teach` does. Output leaves fine timing to `config.toml`, which the menu's
**Open Config File** opens.

## Push-to-talk commands

```sh
voxmasq push-to-talk set      # press the key, mouse button, or controller button
voxmasq push-to-talk show     # what is bound to the Voxmasq superkey, and where
voxmasq push-to-talk refresh  # point Voxmasq's superkeys at this installation
voxmasq push-to-talk remove   # remove the Voxmasq profile and superkeys
```

`push-to-talk set` waits until you press and release one input on a device set
up in Keymasq, then binds it in the Voxmasq profile of Keymasq, creating the
Voxmasq superkey first when it is missing. `--timeout` sets how long it waits,
60 seconds by default. `show` lists every input bound to the Voxmasq superkey,
in the Voxmasq profile or your own, and `--json` prints them with their
profile, device, and button, and `superkey_state`. See
[push-to-talk](keymasq.md#push-to-talk).

A superkey names the `voxmasq` it runs. `refresh` points every superkey that
holds exactly what Voxmasq writes, the push-to-talk one and each instruction's
own key, at this installation's `voxmasq`, keeping its file and name, as after
moving from a wheel to the AppImage. The AppImage's installer runs it. A
superkey you changed stays. `remove` deletes the Voxmasq profile while it holds
only what Voxmasq wrote, then each superkey Voxmasq wrote that no remaining
profile runs, as `--uninstall --purge` does.

## Configuration commands

`setup` asks for backend, backend-specific settings, microphone, and the
correction engine, then installs
the [Voxmasq push-to-talk superkey](keymasq.md#push-to-talk) in Keymasq, preserving
an existing superkey file. Unless an input is bound to it already, it asks you
to press one, as `push-to-talk set` does, and then starts the service as
`service start` does. A hosted backend's key is checked with the provider
before anything is saved: `backend configure` opens a session without sending
audio and refuses a key the provider rejects. Configuration commands save settings and
apply them to an idle daemon. During a recording they report busy.
Configuring an inactive backend validates and saves that backend independently;
the selected backend can remain unconfigured or in an error state. Select the
configured backend with `backend set` when ready to use it.

```sh
voxmasq backend list
voxmasq backend models vercel-api
voxmasq backend remove-key voxtral-api
voxmasq backend configure qwen-local
voxmasq backend configure voxtral-api
voxmasq backend configure muse-api
voxmasq backend configure inworld-api
voxmasq backend configure vercel-api
voxmasq backend configure openai-api
voxmasq backend set voxtral-api
voxmasq microphone list
voxmasq microphone set 'PIPEWIRE_NODE_NAME'
voxmasq microphone level
voxmasq correction show
voxmasq correction check
voxmasq correction models
voxmasq correction set --engine codex --model gpt-6.1-sol
voxmasq correction off
voxmasq instructions list
voxmasq instructions restore
voxmasq settings
```

| Command | What it does |
| --- | --- |
| `backend list` | Lists every backend with the model it transcribes with, who hosts it, whether a key is saved, and the one in use. `--json` prints the same, with `model_id` for Vercel's `model` |
| `backend models NAME` | Lists the models a backend can use: the streaming transcription models in Vercel AI Gateway's public catalog by ID and name, the Qwen3-ASR setups, or the one model of another backend, marking the one in use. `--json` prints the same |
| `backend remove-key NAME` | Deletes the key Voxmasq saved for a hosted backend, in `credentials/`, and the `api_key_file` that names it. It refuses the backend in use, which would stop working, unless `--force`, also when a key is set in the environment, which the service may not have. It leaves a key file of your own and the environment alone |
| `correction show` | Prints the correction settings in use, with defaults marked |
| `correction check` | Runs the configured engine once on a short draft and prints the correction and how long it took, also while the pass is off. A failure prints the engine's error and what to do about it. `--json` prints the whole result with `advice` |
| `correction models [SEARCH]` | Lists the models the configured engine offers, as the engine reports them, and marks the one in use. `--engine` lists another engine's, `--refresh` asks again instead of using the list kept for five minutes, and `--json` prints the list with `error`, why the engine could not list, and `note`. See [choosing a model](correction.md#choose-a-model) |
| `correction set` | Changes `--engine`, `--model`, `--reasoning`, `--speed`, `--timeout`, or `--command`. The value `default` resets one. A new engine starts with its own model and reasoning level |
| `correction on`, `correction off` | Turns the correction pass on, or off for live typing |
| `instructions list` | Lists every [instruction](instructions.md) with its phrases and what it does, and names shipped ones missing from your file |
| `instructions restore [NAME ...]` | Puts shipped instructions back into `instructions.toml`: the named ones, replacing their tables, or every missing one |
| `settings` | Prints every setting in use as TOML, with `# default` on the ones you left alone |

Commands that write `config.toml` keep its comments, order, and layout, and
write only what you chose. A change that leaves the backend alone keeps a
loaded local model loaded.

`microphone list` prints each PipeWire source's node name and description,
then how it is connected or that it is a virtual source such as a filter, its
card or vendor, and which one is the system default now. `--json` prints the
same. `microphone set` validates the name against these sources, and `auto`
always selects the PipeWire default. `microphone level` draws the configured
microphone's level, or that of the source it names, as a bar until Ctrl+C or
for `--seconds`, as the settings app shows it.

Use generic field assignment for noninteractive configuration:

```sh
voxmasq backend configure qwen-local --set idle_timeout_seconds 300
voxmasq backend configure qwen-local --set device cpu --set model 0.6b
voxmasq backend configure voxtral-api --set api_key_file /private/path/key
voxmasq backend configure voxtral-api --set region eu
```

`chunk_ms` controls how audio is delivered to the backend, 160 ms by default
for `qwen-local`. It does not change how often the local model decodes, which
is once a second, or every few seconds on a slow GPU.

`qwen-local`'s `model`, `device`, and `threads` choose the Qwen3-ASR model,
the GPU or the CPU, and the CPU threads. See
[Qwen models](configuration.md#qwen-models).

Credentials are entered interactively with hidden input, or read from a private
file. `MISTRAL_API_KEY`, `META_API_KEY`, `INWORLD_API_KEY`, `AI_GATEWAY_API_KEY`, and
`OPENAI_API_KEY` are read by the daemon process for Mistral, Muse, Inworld, Vercel, and OpenAI
respectively; a variable set only in a
separate terminal does not automatically reach an existing systemd service.
The credential file is usually simpler for service use. Each API has its own
credential files under `~/.config/voxmasq/credentials/`. Interactive key changes
use a new private file named `BACKEND-UNIQUE_ID`; the configuration points to it
only after the change succeeds. Rejected changes leave the current key intact.
Previous credential files remain available for other configurations. A lost
daemon reply also retains the new file because the daemon may have accepted it.

Mistral's `region` defaults to `global`; `eu` and `us` use Mistral's regional
endpoints, which keep inference in the EU and EFTA or in the US at 1.1 times
list price. See [backends](backends.md#voxtral-api).

Muse defaults to `sample_rate = 24000` and `chunk_ms = 80`. Configure them with
`backend configure muse-api --set sample_rate 16000` or `--set chunk_ms 160`.
All hosted backends capture during connection setup, then send buffered audio.
Stop during setup finishes captured speech once connected; cancel discards it.
No connection or silence is kept running between recordings.

Inworld uses 16 kHz audio and defaults to 80 ms chunks; `--set chunk_ms 160`
is also supported. Enter the Basic / Base64 credential with STT access during
`backend configure inworld-api`. It uses automatic turn detection
within recordings of up to 60 seconds; Stop explicitly flushes the last turn.
Vocabulary terms are sent as key-term hints; see
[vocabulary](vocabulary.md#recognition-hints).

Vercel AI Gateway defaults to `model = "microsoft/mai-transcribe-2-streaming"`,
`sample_rate = 16000`, and `chunk_ms = 80`. Choose another streaming model with
`backend configure vercel-api --set model spacexai/grok-stt`; configuration
looks the model up in the gateway's public catalog and rejects batch-only models.

OpenAI uses `gpt-live-transcribe` with 24 kHz audio and defaults to 80 ms
chunks, and `--set chunk_ms 160` is also supported. Vocabulary terms are sent
as keywords. See [backends](backends.md#openai-api).

With correction on, `qwen-local`, Muse, Inworld, Vercel, and OpenAI revisions update the draft shown in the
overlay, and only the final text is delivered. With correction off, they apply
live corrections through [ordered Keymasq macros](keymasq.md#revisable-dictation),
and their stdout output prints only the final transcript.

CLI configuration changes persist and apply immediately while idle, and a
hand-edited `config.toml` applies when saved, see
[configuration](configuration.md). Backend switches validate the target,
close the previous backend, then initialize the new one. Local inference loads
lazily on the next recording. Preparation failure leaves
an explicit error state; no cloud fallback or automatic retranscription occurs.
Select a backend again to retry. Cancelling local inference reaps its worker;
the next recording captures and buffers audio while reloading. Stop during reload
finishes captured speech once inference is ready; cancel discards it. An unloaded
backend reports `idle` with backend status `unloaded`, and accepts recording commands normally.

## Model commands

`qwen-local` needs a Qwen3-ASR model, which Voxmasq downloads from Hugging
Face at a pinned revision and checks against pinned SHA-256 hashes. See
[Qwen models](configuration.md#qwen-models) for the models, the setups, and
where they are stored.

```sh
voxmasq model list
voxmasq model download 1.7b
voxmasq model use large-gpu
voxmasq model verify 1.7b
voxmasq model remove 0.6b
```

| Command | What it does |
| --- | --- |
| `model list` | Shows each model's size and whether it is installed, partly downloaded, or in use, and the setups with the one selected |
| `model download NAME` | Downloads `1.7b` or `0.6b`, resuming a partial download, and installs it once every file matched its checksum. An installed model is left as it is |
| `model use SETUP` | Downloads the model of `large-gpu`, `small-gpu`, or `small-cpu` if needed, then selects `qwen-local` with that setup's `model` and `device` |
| `model verify NAME` | Hashes an installed model's files again, and exits 1 when one is missing or differs |
| `model remove NAME` | Deletes the model and any partial download of it. It refuses the model the settings use, unless `--force` |

A download shows its progress on stderr. Ctrl+C stops it and keeps what
arrived, and exits with status 130. Running the same command again resumes
it. Another download, check, or removal of the same model fails while one
runs, also from another process. The service picks up a downloaded or
removed model without a restart.

`list --json` prints one object with `root`, the models folder, `models`, and
`choices`, the setups:

```json
{
  "root": "/home/me/.local/share/voxmasq/models",
  "models": [
    {"name": "1.7b", "label": "Qwen3-ASR 1.7B", "size": 2806808928, "installed": false,
     "downloaded": 0, "in_use": false, "path": "/home/me/.local/share/voxmasq/models/1.7b"}
  ],
  "choices": [
    {"id": "large-gpu", "label": "Qwen3-ASR 1.7B on the GPU", "description": "…",
     "model": "1.7b", "device": "gpu", "size": 2806808928, "installed": false,
     "selected": false}
  ]
}
```

`downloaded` counts the bytes a previous download left. `download`, `verify`,
and `remove` take `--json` too, and print one JSON object per line on stdout:
progress events while they run, then the result, or an error with exit
status 1:

```json
{"event": "progress", "model": "0.6b", "phase": "downloading", "file": "Qwen3-ASR-0.6B-Q8_0.gguf", "done": 52428800, "total": 1183324768}
{"event": "installed", "model": "0.6b", "path": "/home/me/.local/share/voxmasq/models/0.6b"}
{"event": "verified", "model": "0.6b", "ok": true, "bad": []}
{"event": "removed", "model": "0.6b", "removed": true}
{"event": "error", "model": "0.6b", "code": "space", "message": "…"}
```

`phase` is `checking` while a partial or installed file is hashed and
`downloading` while bytes arrive. `done` and `total` count the bytes of all
of the model's files, at most ten events a second. `code` is `busy`,
`cancelled`, `checksum`, `space`, `network`, `in-use`, `not-installed`, or
`error`.

## Terminal testing

```sh
voxmasq demo
voxmasq demo --backend voxtral-api
voxmasq demo --seconds 10
voxmasq demo --sample /path/to/mono-16khz-pcm16.wav
voxmasq demo --sample /path/to/mono-16khz-pcm16.wav --fast
voxmasq demo --no-correction
voxmasq doctor
```

From the repository, `nix run .#tts -- "TEXT" -o speech.wav` generates a
sample from text, optionally in a cloned voice. See
[generated speech](validation.md#generated-speech).

The interactive demo uses Enter to start and stop. Timings, prompts, and the
uncorrected draft, as `Draft: ...`, go to stderr; the final text goes to stdout.
The demo shows the overlay and runs the correction pass when they are enabled.
`--no-correction` skips correction and prints text live as it is recognized,
like `output = "stdout"` with correction off: `voxtral-api` streams text, and
`qwen-local`, Muse, Inworld, Vercel, and OpenAI print their final transcript once.
The timing JSON includes the correction metrics. `--seconds` records once immediately.
WAV replay is paced by sample count unless `--fast` is selected. Use paced
replay for hosted realtime APIs. WAVs must be mono PCM16 at the backend's sample
rate: 16 kHz for Qwen, Voxtral, and Inworld, 24 kHz for OpenAI and for Muse by default,
and Vercel's configured `sample_rate`. Select Muse's 16 kHz setting
to replay existing 16 kHz fixtures; Voxmasq does not resample WAV files. `doctor` validates
the selected backend's configuration, including credentials, then checks
configured tools, a supported GPU (`gpu`) when `qwen-local` is selected, the streaming model (`model`) for
`vercel-api`, and the
Keymasq connection when that output is selected. It also checks that the
correction engine's command is on `PATH` (`correction`) and the overlay can
start (`overlay`), meaning `voxmasq-overlay` is found, when those are enabled, and that `wl-copy` is on
`PATH` (`wl-copy`) when correction delivers to Keymasq output. With correction
on and `insert = "clipboard"`, it skips the Keymasq connection check. Doctor always prints its JSON
report, even on failure; a nonzero status means something failed and the
report's `error` field says what. If the configuration cannot be loaded, the
report has `backend: null`, `checks.configuration: false`, and exit status 1. Doctor
never pastes, loads the model, makes a transcription API call, or starts a
correction session.

## Correction and overlay commands

```sh
voxmasq correct "the draft to fix"
voxmasq correct "translate to German I'll be there at five"
voxmasq correct --with translate:language=French "I'll be there at five"
voxmasq correct --json "the draft to fix"
voxmasq overlay
voxmasq overlay --state correcting
```

`correct TEXT` runs the configured correction pass on one draft, as if it were
the text of a recording that just stopped, and delivers nothing. It runs the
configured engine also while the correction pass is off. `--with NAME` and
`--with NAME:SLOT=VALUE` choose instructions as `start --with` does. It prints
the result on stdout, with [instructions](instructions.md) removed, and a JSON
report on stderr with the engine, model, `warm_seconds` for session startup
and warm-up, the correction metrics, `correction_tier`, the service tier
Codex used, `instructions`, each instruction that applied with how it was
given, the phrase said, and its slot values, and `delivery`, what a dictation
would have done with the text. `--json` prints the whole
[result](architecture.md#text-correction) on stdout instead. Vocabulary
replacements apply to the text first, and terms and replacement targets are
included as known terms. With the daemon running, it corrects there, with the
daemon's settings and its running Codex app server, and fails while a
dictation or training runs. Without the daemon, or with another `--config`
than the daemon's, it corrects in the command itself. Exit status is 1 when
correction failed or a spoken prompt was not applied. The text is still
printed. It sends the text to the engine's provider.

`overlay` previews the overlay with synthetic speech and levels, without a
microphone or daemon, at the configured position and margin. `--state` holds one of `recording`,
`correcting`, `done`, or `error`; without it the preview loops through
recording, correcting, and done. Press Ctrl+C to close it. It needs a Wayland
compositor with wlr-layer-shell and says so when that is missing.

`[correction]` has its own [commands](#configuration-commands), and the
output settings their own [output commands](#output-commands). Edit the rest of
`[overlay]` and `[keymasq]`, such as the timing, in `config.toml`, and it
applies when you save. See the [example configuration](../examples/config.toml).

## Output commands

```sh
voxmasq output show
voxmasq output set --insert type
voxmasq output set --paste-shortcut ctrl+v --no-trailing-space
voxmasq output set --no-overlay --overlay-position top --no-notifications
voxmasq output set --insert default
```

`output show` prints `[keymasq]`, `[overlay]`, and `[notifications]` as
`settings` does. `output set` changes how the text goes in, `--insert` with
`paste`, `type`, or `clipboard`, the `--paste-shortcut`, and
`--trailing-space`, whether the overlay shows and at the `top` or `bottom`,
and desktop `--notifications`. `default` resets a value, and a value equal to
its default is written only where the file has the key already. Like
`correction set`, it applies the change to a running daemon or saves it.

## Instruction commands

```sh
voxmasq instructions list
voxmasq instructions set search --say "look up" --before "<shortcut:ctrl+l><wait:100>" --after "<enter>"
voxmasq instructions set formal --say formal --prompt "Rewrite the text formally." --no-stream
voxmasq instructions set search --after "" --insert type
voxmasq instructions set party --paste-shortcut ctrl+v
voxmasq instructions rename search lookup
voxmasq instructions remove lookup
voxmasq instructions key translate --value language=German --press
voxmasq instructions key translate --remove
voxmasq instructions restore
```

`instructions set NAME` adds an instruction or changes the fields named,
leaving the rest of its table as it is. `--say` replaces the phrases, once for
each, and `--no-say` removes them. `--at`, `--prompt`, `--insert`,
`--paste-shortcut`, `--before`, and `--after` set a field, and an empty value
or `default` removes it. A paste shortcut applies whenever the dictation
pastes, also when another instruction or `[keymasq]` chooses pasting.
`--always`, `--stream`, and `--discard` turn a flag on or off with their `--no-`
forms. The result is checked as the daemon checks the whole file, and nothing is
written when it would not load. Only the table changes: comments and the other
tables stay as they are. `rename` keeps the table where it stands, with the
comment above it, and `remove` deletes it with that comment. Both take the
instruction's own key along, and `remove` refuses while a profile of yours runs
that key.

`instructions key NAME` writes a Keymasq superkey named **Voxmasq NAME** that
dictates with the instruction applied while held, as `start --with NAME` and
`stop --wait`. `--value SLOT=VALUE` fills each word in braces of its prompt,
checked as `start --with` checks it. `--press` waits for one input, as
`push-to-talk set` does, and binds it in the Voxmasq profile. Without it, bind
the superkey in Keymasq. Running it again replaces the superkey Voxmasq wrote,
and `--remove` deletes it with its binding. A superkey or profile changed in
Keymasq is left alone, and so is one that a profile of yours binds. `list`
ends with the own keys and what is bound to them. See
[own keys](keymasq.md#own-keys-for-instructions).

## Vocabulary commands

`vocabulary add SOURCE TARGET`, `remove SOURCE`, `list`, and `test TEXT` manage
or preview corrections without inference. `add --force` overwrites a conflicting
rule. `vocabulary term add TERM` and `term remove TERM` change the terms, which
ignore case when matched, and keep the rest of the file. `vocabulary teach
PHRASE` opens guided training through the running daemon.
See [Vocabulary](vocabulary.md) for the complete workflow and file format.
