# Troubleshooting

Start with `voxmasq doctor` and the service logs. `doctor` always prints JSON
(exit `0` = all checks passed, nonzero = read the `error` field).

```sh
voxmasq doctor
journalctl --user -u voxmasq.service -n 100
systemctl --user status voxmasq.service
```

The journal logs active dictation and correction providers on startup, config
reload, and each recording (including `fast`/`ultrafast` tiers and Mistral's
region, never transcript text).

## Service unit not found

**Symptom:** `Unit file voxmasq.service does not exist.` (after Nix profile or
source installs).
**Fix:** Run `voxmasq service install` and `voxmasq service status`. Do not use
`systemctl --user link` on Nix profile units, as systemd refuses symlinks into
the Nix store. See [service](cli.md#service).

## Configuration or model errors

**Symptom:** `checks.configuration` is `false`, or `doctor`/`status` says no
Qwen3-ASR model is installed.
**Fix:**
- **Missing API key:** run `voxmasq backend configure BACKEND`, or check
  `api_key_file` permissions (`chmod 600`).
- **Invalid TOML or unknown key:** inspect `voxmasq settings` and fix
  `config.toml` / `instructions.toml`. Invalid hot-reloads notify you and keep
  previous settings.
- **Wrong package for `qwen-local`:** `#api` supports hosted backends only. Use
  the default package, `#qwen-cuda`, or build `native/qwen`.
- **Missing Qwen model:** run `voxmasq model list` and
  `voxmasq model use large-gpu` (or `small-gpu` / `small-cpu`). The daemon picks
  up finished downloads automatically, and interrupted downloads resume.
- **Download/verify issues:** free disk space (or set `XDG_DATA_HOME`), wait if
  another process holds the model lock, re-run on checksum mismatch, or repair
  failed `model verify NAME` with `voxmasq model remove NAME --force` and
  `voxmasq model download NAME`.

## Missing PipeWire or clipboard tools

**Symptom:** `checks."pw-record"`, `checks."pw-dump"`, or `checks."wl-copy"` is
`false`/`null`, or `Clipboard copy failed`.
**Fix:**
- Nix and AppImage bundle these tools. Ensure bindings and units invoke the
  installed binary (e.g. `~/.nix-profile/bin/voxmasq`), not an unwrapped path.
- AUR and source installs require `pipewire` and `wl-clipboard`.
- If `wl-copy` cannot reach Wayland, check `display` in `voxmasq status` (see
  [Overlay not showing](#overlay-not-showing)). Without a clipboard, paste and
  type fall back to typing via Keymasq (overlay warns `clipboard failed`), while
  clipboard-only mode fails.

## No supported GPU for qwen-local

**Symptom:** `doctor` reports `"device": "cpu"` unexpectedly, or `checks.model`
fails with `No supported GPU available`.
**Fix:**
- Local GPU inference needs a Vulkan driver and ~2.8 GiB free VRAM. Debug driver
  loading with `VK_LOADER_DEBUG=error voxmasq doctor`.
- On NVIDIA, the experimental `#qwen-cuda` package requires the NVIDIA driver
  and a Turing+ GPU (compute capability 7.5+).
- Without a GPU, switch to CPU (`voxmasq model use small-cpu`, see
  [Qwen models](configuration.md#qwen-models)) or a hosted backend
  (`voxmasq backend configure voxtral-api && voxmasq backend set voxtral-api`).

## Keymasq unavailable or push-to-talk not captured

**Symptom:** `checks.keymasq` is `false`, or pressing a button during setup does
nothing.
**Fix:**
- Start Keymasq and check `$XDG_RUNTIME_DIR/keymasq/session.sock`.
  With correction on, text stays on the clipboard (`Copied to clipboard`). Test
  without Keymasq using `output = "stdout"` or `voxmasq demo`.
- Keymasq only captures buttons listed in its device hardware files. Add missing
  devices or inputs in Keymasq (**Add New Device** / **Add Inputs**) and retry.
  Combinations and scroll wheels are rejected.

## Paste does nothing

**Symptom:** Overlay shows `Pasted` and text is on the clipboard, yet nothing
appears (for example Alacritty on Hyprland ignores `Shift+Insert`).
**Fix:** Set another shortcut or switch to typing with
`voxmasq output set --paste-shortcut ctrl+shift+v` (or `ctrl+v`) or
`--insert type` (or edit `[keymasq]` in `config.toml`). See
[paste and typing](keymasq.md#paste-and-typing).

## Live typing garbles revisions

**Symptom:** With correction off, words duplicate or disappear during speech.
**Fix:** Revisable backends patch earlier words with Backspaces. Keep focus and
cursor at the end without typing, or avoid apps that autocorrect or delete
grapheme clusters. Re-enable correction to paste once after stop. See
[revisable dictation](keymasq.md#revisable-dictation).

## Correction skipped or "uncorrected"

**Symptom:** Amber overlay notice (`Pasted uncorrected`), journal log
`Voxmasq: correction skipped: ...`, or `correction_error` in
`voxmasq status --json`. Corrected chunks are kept and the rest fall back to the
draft.
**Fix (check in order):**
1. **`checks.correction` is `false`:** `pi`, `claude`, or `codex` is missing
   from the daemon's `PATH` (compare `systemctl --user show-environment`).
   Install it, import `PATH`, or set `[correction] command` to an absolute path.
2. **`voxmasq correct "test"` fails:** usually not logged in. Log into `pi`
   (`openai-codex`), `claude`, or `codex login`, then retry.
3. **`Correction timed out`:** raise `timeout_seconds`, pick a faster model, or
   lower `reasoning` (see [choose a model](correction.md#choose-a-model)).
4. **Rejected reply** (`changed too much` / `no patch`): rare, only that chunk
   keeps its draft. Disable correction via `voxmasq correction off`.

## Overlay not showing

**Symptom:** Dictation works, but desktop notifications appear instead.
**Fix:**
- **Compositor support:** needs `wlr-layer-shell` (Hyprland, Sway, niri, KDE,
  not GNOME). Run `voxmasq overlay` to verify.
- **Missing `WAYLAND_DISPLAY`:** check `display` in `voxmasq status` and
  `systemctl --user show-environment`. Run
  `systemctl --user import-environment WAYLAND_DISPLAY` (or
  `dbus-update-activation-environment --systemd WAYLAND_DISPLAY` at login) and
  restart the service.
- **`checks.overlay` is `false`:** `voxmasq-overlay` is missing from
  `lib/voxmasq`, `PATH`, or `VOXMASQ_OVERLAY` (see
  [install layout](architecture.md#install-layout)).
- **Missing fonts (`voxmasq-overlay: no font` or CJK boxes):** install
  `inter-font` or `fontconfig` (`libfontconfig.so.1`) and fonts for your script.
- **Disabled:** verify `[overlay] enabled = true`. After one startup failure
  (`Voxmasq: overlay failed`), the daemon disables the overlay until restart or
  an overlay config change.

## AppImage

- **No FUSE:** run once with
  `APPIMAGE_EXTRACT_AND_RUN=1 ./Voxmasq-*-x86_64.AppImage --install` (the
  unpacked runtime in `~/.local/share/voxmasq/runtime` needs no FUSE).
- **`voxmasq: command not found`:** add `~/.local/bin` to `PATH`.
- **Updates fail:** `--check-update` and `--self-update` require `gpg` and
  `curl` or `wget` on the host.

## Busy, finishing, or demo lock

- **Config commands report busy:** run `voxmasq stop --wait` or `cancel` first.
- **`start` busy during finishing:** wait for flushing, correcting, and draining
  to complete (`toggle` is a no-op while finishing).
- **`Voxmasq is already running`:** daemon and `voxmasq demo` share a
  single-instance lock. Run `systemctl --user stop voxmasq.service` first.

## Empty transcript or API errors

- Speak after `Listening` appears, and test the mic with
  `voxmasq demo --seconds 5` or `voxmasq microphone list` / `set`.
- **401 / auth errors:** re-run `voxmasq backend configure BACKEND`. Terminal
  env vars do not reach an already-running systemd service.
- **Invalid `vocabulary.toml`:** blocks dictation until fixed (`vocabulary list`
  and `vocabulary test TEXT`).
- **Skipped hints:** `inworld-api` skips unsupported chars (`&`, `_`) and >100
  hints, `openai-api` skips `<` and `>`, and `gemini-api` skips hints past 1000. Correction still uses every term.
