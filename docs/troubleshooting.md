# Troubleshooting

Start with `voxmasq doctor`. It always prints a JSON report, even on failure.
Exit 0 means every check passed; nonzero means something failed and the
report's `error` field says what. Paste the full report when asking for help.

```sh
voxmasq doctor
journalctl --user -u voxmasq.service -n 100
systemctl --user status voxmasq.service
```

The journal names the active providers when the daemon starts and after each
configuration change, for example
`Voxmasq: dictation qwen-local; correction pi, model openai-codex/gpt-6.1-sol, reasoning low, fast`.
`fast` means pi requests the priority tier, which only OpenAI providers get.

## Service unit not found

Symptoms: `Failed to enable unit: Unit file voxmasq.service does not exist.`

The user manager does not search the Nix profile. Copy the unit, reload, then
enable:

```sh
install -Dm644 -t ~/.config/systemd/user ~/.nix-profile/share/systemd/user/voxmasq.service
systemctl --user daemon-reload
systemctl --user enable --now voxmasq.service
```

`systemctl --user link` fails with `Refusing to operate on linked unit file`
because the profile's unit is a symlink into the Nix store; copy it instead.
Custom Nix profiles need an `ExecStart` override pointing at their `voxmasq`
binary; see [service](cli.md#service).

## Doctor reports a configuration error

`checks.configuration` is false and `error` names the problem. Common causes:

- Missing API key: run `voxmasq backend configure BACKEND` and enter the key,
  or check `api_key_file` and file permissions (`chmod 600`).
- Hand-edited `~/.config/voxmasq/config.toml` or a file in
  `~/.config/voxmasq/instructions/` with an unknown field or value.
  `voxmasq backend configure BACKEND --set FIELD VALUE` validates each change.
- Wrong backend selected: `qwen-local` needs the default package,
  `voxtral-local` needs the `#voxtral` package, and the `#api` package only
  supports hosted backends.

Restart the service after hand-editing `config.toml`. Instruction files apply
when saved; an invalid one shows a notification and keeps the previous
instructions until fixed. CLI configuration commands apply to an idle daemon
immediately.

## Missing PipeWire tools

`checks."pw-record"` or `checks."pw-dump"` is null. Those tools come with the
Nix package on `PATH`. If you ran `voxmasq` outside the profile (custom
`ExecStart`, `nix run` without the wrapper, minimal `PATH` in bindings), use
the installed profile binary, usually `~/.nix-profile/bin/voxmasq`.

## No supported GPU for qwen-local

`checks.gpu` is false on `qwen-local`. The default package's worker needs a
wave32 AMD GPU (RDNA 3 or newer), the `amdgpu` kernel driver with `/dev/kfd`,
and about 2.8 GiB free VRAM. It builds for gfx1100 through gfx1102, gfx1150,
gfx1151, gfx1200, and gfx1201. On NVIDIA, install the experimental
`#qwen-cuda` package, which needs the NVIDIA driver and a Turing or newer GPU
(compute capability 7.5). On other GPUs, install the `#voxtral` package and
run `voxmasq backend set voxtral-local`, or use a hosted backend.

## No Vulkan device

`checks.vulkan` is false on `voxtral-local`. Verify a Vulkan driver exists and
that the GPU has about 2.8 GiB free. Tested on NixOS with AMD RADV; NVIDIA is
untested and there is no CPU fallback. Hosted backends do not need Vulkan:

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
or cannot reach the compositor. Only pasting with correction on uses it. The package puts it on `PATH`; the service
also needs `WAYLAND_DISPLAY` in its environment. See
[overlay not showing](#overlay-not-showing) for importing it.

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

Restart the service after editing. Typing is slower for long dictations and
sends the text as key events. See [paste and typing](keymasq.md#paste-and-typing).

## Live typing garbles revisions

With correction off, `qwen-local`, Muse, Inworld, and Vercel fix earlier words with Backspaces. Text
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

- `voxmasq doctor`: `checks.correction` false means the engine command (`pi`
  or `claude`) is not on the daemon's `PATH`. Install it, or set `command`
  under `[correction]` to its absolute path. Doctor uses your terminal's
  `PATH`, which can differ from the service's; compare with
  `systemctl --user show-environment`.
- `voxmasq correct "test"`: runs one correction in your terminal and prints the
  error in its JSON report. Failures here usually mean the engine is not logged
  in. Run `pi` and log in with the `openai-codex` provider, or run `claude` and
  log in, then retry.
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
- The service has no `WAYLAND_DISPLAY`. Check with
  `systemctl --user show-environment`. Import it with
  `systemctl --user import-environment WAYLAND_DISPLAY`, or have your
  compositor run `dbus-update-activation-environment --systemd WAYLAND_DISPLAY`
  at login, then restart the service.
- `checks.overlay` is false: `voxmasq-overlay` is missing. Use the packaged
  `voxmasq`, which sets `VOXMASQ_OVERLAY`.
- `enabled = false` under `[overlay]`.

When the overlay fails to start once, the daemon stops trying until it restarts.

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
