# Troubleshooting

Start with `voxmasq doctor`. It always prints a JSON report, even on failure.
Exit 0 means every check passed; nonzero means something failed and the
report's `error` field says what. Paste the full report when asking for help.

```sh
voxmasq doctor
journalctl --user -u voxmasq.service -n 100
systemctl --user status voxmasq.service
```

The journal names the active providers when the daemon starts, after each
configuration change, and at the start of each recording, for example
`Voxmasq: recording with dictation qwen-local; correction pi, model openai-codex/gpt-6.1-terra, reasoning low, fast`.
Training recordings name only the dictation backend, since they skip correction.
`fast` or `ultrafast` means pi or Codex requests that tier, which only OpenAI
providers get. If your plan lacks Ultrafast, Codex logs
`Voxmasq: Codex offers no ultrafast tier for MODEL; using priority` at the
first recording.
`voxtral-api` also names its endpoint region, such as `region eu`.

## Service unit not found

Symptoms: `Failed to enable unit: Unit file voxmasq.service does not exist.`

No unit is installed where the user manager looks, as after a Nix profile or
source install. Write one for the `voxmasq` you run, which also enables and
starts it:

```sh
voxmasq service install
voxmasq service status
```

`systemctl --user link` fails with `Refusing to operate on linked unit file`
for the Nix profile's unit, because it is a symlink into the Nix store. See
[service](cli.md#service).

## Doctor reports a configuration error

`checks.configuration` is false and `error` names the problem. Common causes:

- Missing API key: run `voxmasq backend configure BACKEND` and enter the key,
  or check `api_key_file` and file permissions (`chmod 600`).
- Hand-edited `~/.config/voxmasq/config.toml` or
  `~/.config/voxmasq/instructions.toml` with an unknown field or value.
  `voxmasq backend configure BACKEND --set FIELD VALUE` and
  `voxmasq correction set` validate each change.
- Wrong backend selected: `qwen-local` needs the default or `#qwen-cuda`
  package, or a worker built from `native/qwen`. The `#api` package only
  supports hosted backends.

A saved `config.toml` or `instructions.toml` applies without a restart.
An invalid one shows a notification and keeps what was in use until it is
fixed. CLI configuration commands apply to an idle daemon immediately.
`voxmasq settings` prints every setting in use.

## No Qwen3-ASR model installed

`voxmasq status` or `doctor` reports No Qwen3-ASR model is installed, or that
a model is not installed. Download one, which `voxmasq setup` also offers:

```sh
voxmasq model list
voxmasq model use large-gpu   # or small-gpu, or small-cpu without a fitting GPU
```

The running service picks the model up once the download completes, without
a restart. A download that stopped resumes when run again. Other failures:

- Not enough free space: the error names the folder and how much it needs.
  Free space there, or set `XDG_DATA_HOME` for the service and the command to
  put models elsewhere.
- Busy: another `voxmasq model` command or the settings app is downloading or
  removing the same model. Wait for it to finish.
- Checksum mismatch: the damaged file was deleted. Run the download again.
- `voxmasq model verify NAME` exits 1: download it again with
  `voxmasq model remove NAME --force` and `voxmasq model download NAME`.
  `--force` is needed while the settings use the model.

## Missing PipeWire tools

`checks."pw-record"` or `checks."pw-dump"` is null. The AppImage and Nix
packages bundle those tools. If you ran `voxmasq` outside a Nix profile (custom
`ExecStart`, `nix run` without the wrapper, minimal `PATH` in bindings), use
the installed profile binary, usually `~/.nix-profile/bin/voxmasq`. AUR and
source installs need PipeWire's tools from the distribution, `pipewire` on Arch.

## No supported GPU for qwen-local

`doctor` prints `"device": "cpu"` where you expected `gpu`, or `checks.model`
is false with No supported GPU available. The default package's worker needs a
GPU with a Vulkan driver and about 2.8 GiB free VRAM. `doctor` prints the
devices the worker found. The package brings Mesa's drivers for AMD, Intel,
and NVIDIA (NVK), and also loads the system's drivers, such as NVIDIA's own.
To see why a driver did not load, add the Vulkan loader's errors to the check:

```sh
VK_LOADER_DEBUG=error voxmasq doctor
```

On NVIDIA, the experimental `#qwen-cuda` package uses CUDA instead and needs
the NVIDIA driver and a Turing or newer GPU (compute capability 7.5).

Without a GPU, `qwen-local` runs Qwen3-ASR 0.6B on the CPU. Switch to it with
`voxmasq model use small-cpu`, which downloads 0.6B if needed, see
[Qwen models](configuration.md#qwen-models). Hosted backends need no GPU:

```sh
voxmasq backend configure voxtral-api
voxmasq backend set voxtral-api
```

## Keymasq unavailable

`checks.keymasq` is false. With correction on, dictation fails with an error
saying the transcript is on the clipboard, and the overlay shows Copied to
clipboard; paste it yourself. With live typing, dictation fails when it starts
and nothing is typed. Start Keymasq 0.20.0 or newer so its daemon and
session socket exist, and check the socket path
(`$XDG_RUNTIME_DIR/keymasq/session.sock` by default). Use `output = "stdout"`
or `voxmasq demo` to verify recognition without Keymasq.

`checks."wl-copy"` false or `Clipboard copy failed` means `wl-copy` is missing
or cannot reach the compositor. Only delivery with correction on uses it. The
AppImage and Nix packages bundle `wl-copy`, and AUR/source installs need
`wl-clipboard`. Without a clipboard, paste and type delivery type the text
through Keymasq instead, `voxmasq status` reports it under `last dictation`,
and the overlay says clipboard failed. Clipboard-only delivery fails, and the
dictation is lost.

The service also needs a Wayland display. `voxmasq status` shows the one it
uses under `display`, or why it has none. A service that started before the
compositor exported `WAYLAND_DISPLAY` to the systemd user manager takes the
manager's at its next recording. If the manager has none either, see
[overlay not showing](#overlay-not-showing) for importing it.

## Push-to-talk key not captured

`voxmasq push-to-talk set` and the settings app capture inputs through Keymasq,
which only reports devices and buttons configured in its hardware files. If a
key, mouse button, or controller button is not recognized during capture, open
Keymasq and add the device or input first with **Add New Device** or
**Add Inputs**, then try again. Combinations and scroll wheel events are not
accepted as push-to-talk inputs.

## Paste does nothing in an application

The overlay says Pasted, but the text did not appear. The application ignores
Shift+Insert, the default paste shortcut. The text is still on the clipboard.
Shift+Insert was verified in foot and a GTK 4 text field. Alacritty ignored it on
Hyprland even with the primary selection set, while its Ctrl+Shift+V pasted.
Choose another shortcut or type the text instead:

```toml
[keymasq]
paste_shortcut = "ctrl+v" # or "ctrl+shift+v" for many terminals
# insert = "type"
```

The change applies when you save the file. Typing is slower for long
dictations and sends the text as key events. See [paste and typing](keymasq.md#paste-and-typing).

## Live typing garbles revisions

With correction off, `qwen-local`, Muse, Inworld, Vercel, and OpenAI fix earlier words with Backspaces. Text
ends up duplicated or cut when focus or the cursor moved during dictation, you
typed yourself, or the application autocorrected or deleted whole grapheme
clusters. Keep the cursor at the dictation's end until playback finishes, or
turn correction back on so text is pasted once after stop. See
[revisable dictation](keymasq.md#revisable-dictation).

## Correction skipped or "uncorrected"

The overlay shows an amber notice such as Pasted uncorrected, and the journal
has `Voxmasq: correction skipped: ...`. After a timeout or a failed session,
chunks corrected before it were kept and the rest of the draft was delivered
without correction. After a rejected reply, only that chunk kept its draft.
Check, in order:

- `voxmasq doctor`: `checks.correction` false means the engine command (`pi`,
  `claude`, or `codex`) is not on the daemon's `PATH`. Install it, or set `command`
  under `[correction]` to its absolute path. Doctor uses your terminal's
  `PATH`, which can differ from the service's; compare with
  `systemctl --user show-environment`.
- `voxmasq correct "test"`: runs one correction in your terminal and prints the
  error in its JSON report. Failures here usually mean the engine is not logged
  in. Run `pi` and log in with the `openai-codex` provider, run `claude` and
  log in, or run `codex login`, then retry.
- A timeout: `correction_error` is `Correction timed out`. Raise
  `timeout_seconds` or pick a faster model or lower `reasoning`.
- `Correction changed too much of the draft` or `Correction reply has no patch`:
  the model answered instead of patching. This is rare; that chunk keeps its
  draft, and the chunks around it are still corrected.
- Frequent timeouts or errors from one model: try another from
  [choose a model](correction.md#choose-a-model).

`voxmasq status --json` shows `correction_error` for the last recording. To
stop trying, set `enabled = false` under `[correction]`, which switches to live
typing, or run `voxmasq demo --no-correction` for terminal tests.

## Overlay not showing

Dictation works, but no overlay appears, and notifications show Listening and
Finishing instead.

- The compositor lacks wlr-layer-shell. GNOME does not support it; Hyprland,
  Sway, niri, and KDE do. `voxmasq overlay` reports this directly.
- The service has no `WAYLAND_DISPLAY`. `voxmasq status` shows it under
  `display`, and `systemctl --user show-environment` shows whether the user
  manager has one, which the service takes at its next recording. Import it with
  `systemctl --user import-environment WAYLAND_DISPLAY`, or have your
  compositor run `dbus-update-activation-environment --systemd WAYLAND_DISPLAY`
  at login, then restart the service.
- `checks.overlay` is false: `voxmasq-overlay` is not in `lib/voxmasq` under
  Voxmasq's prefix or on `PATH`, or `VOXMASQ_OVERLAY` names a missing program.
  Install it as in [from source](../README.md#from-source), or use the
  AppImage, AUR, or Nix package, which bring their own.
- The service log says `voxmasq-overlay: no font`: Inter is neither beside the
  program nor found through fontconfig, and fontconfig finds no sans-serif
  font. Install Inter, `inter-font` on Arch, or `fontconfig` and any font.
- Chinese, Japanese, or other characters show as boxes or not at all:
  fontconfig is missing, `libfontconfig.so.1` on the loader's path, or no
  installed font has them.
- `enabled = false` under `[overlay]`.

When the overlay fails to start or exits with an error once, the daemon stops
trying until it restarts or the overlay settings change, and logs
`Voxmasq: overlay failed; notifications take over`.

## AppImage

- **Will not start without FUSE:** Run it once with
  `APPIMAGE_EXTRACT_AND_RUN=1 ./Voxmasq-*-x86_64.AppImage` or
  `APPIMAGE_EXTRACT_AND_RUN=1 ./Voxmasq-*-x86_64.AppImage --install`. Once
  installed, the unpacked runtime in `~/.local/share/voxmasq/runtime` does not
  need FUSE.
- **`voxmasq: command not found` after install:** Add `~/.local/bin` to your
  shell's `PATH`.
- **Update check or `--self-update` fails:** Updating needs `gpg` and either
  `curl` or `wget` on the host.

## Busy, finishing, or demo lock

- Configuration commands report busy during a recording: finish with
  `voxmasq stop --wait` or discard with `voxmasq cancel`, then retry.
- `start` during flushing, correcting, or draining reports busy; `toggle`
  while finishing is a no-op. Wait for completion and try again.
- Demo and service share a single-instance lock and cannot run together.
  The second one fails with
  `Voxmasq is already running; use its recording controls or shut it down`.
  Stop the service before the demo:
  `systemctl --user stop voxmasq.service`.

## Empty transcript or API errors

- Say something after Listening appears; very short or silent takes flush empty.
- Test the mic without Keymasq: `voxmasq demo --seconds 5`, or list sources
  with `voxmasq microphone list` and set one explicitly.
- Hosted 401/credential errors mean the key is wrong or lacks access. Re-run
  `voxmasq backend configure BACKEND`, keep keys out of CLI arguments and TOML,
  and remember terminal env vars do not reach the existing systemd service.
- Invalid `~/.config/voxmasq/vocabulary.toml` blocks dictation until fixed.
  Check it with `voxmasq vocabulary list` and `voxmasq vocabulary test TEXT`.
- `inworld-api` does not send hints containing characters Inworld rejects,
  such as `&` or `_`, or beyond its first 100. `journalctl --user -u voxmasq`
  shows `Inworld skips vocabulary hints` or `Inworld uses the first 100`.
  The correction pass still uses every term.
- `openai-api` does not send hints containing `<` or `>`, which OpenAI
  rejects. The log shows `OpenAI skips vocabulary hints`. The correction pass
  still uses every term.
