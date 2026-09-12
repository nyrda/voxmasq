# Troubleshooting

Start with `voxmasq doctor`. It always prints a JSON report, even on failure.
Exit 0 means every check passed; nonzero means something failed and the
report's `error` field says what. Paste the full report when asking for help.

```sh
voxmasq doctor
journalctl --user -u voxmasq.service -n 100
systemctl --user status voxmasq.service
```

## Service unit not found

Symptoms: `Failed to enable unit: Unit file voxmasq.service does not exist.`

The user manager does not always search the Nix profile. Link, reload, then
enable:

```sh
systemctl --user link ~/.nix-profile/share/systemd/user/voxmasq.service
systemctl --user daemon-reload
systemctl --user enable --now voxmasq.service
```

Relink and daemon-reload after reinstalling or upgrading the profile. Custom
Nix profiles need an `ExecStart` override pointing at their `voxmasq` binary;
see [service](cli.md#service).

## Doctor reports a configuration error

`checks.configuration` is false and `error` names the problem. Common causes:

- Missing API key: run `voxmasq backend configure BACKEND` and enter the key,
  or check `api_key_file` and file permissions (`chmod 600`).
- Hand-edited `~/.config/voxmasq/config.toml` with an unknown field or value.
  `voxmasq backend configure BACKEND --set FIELD VALUE` validates each change.
- Wrong backend selected: `voxmasq backend set voxtral-local` needs the full
  package; the `#api` package only supports hosted backends.

Restart the service after hand-editing TOML. CLI configuration commands apply
to an idle daemon immediately.

## Missing PipeWire tools

`checks."pw-record"` or `checks."pw-dump"` is null. Those tools come with the
Nix package on `PATH`. If you ran `voxmasq` outside the profile (custom
`ExecStart`, `nix run` without the wrapper, minimal `PATH` in bindings), use
the installed profile binary, usually `~/.nix-profile/bin/voxmasq`.

## No Vulkan device

`checks.vulkan` is false on `voxtral-local`. Verify a Vulkan driver exists and
that the GPU has about 2.8 GiB free. Tested on NixOS with AMD RADV; NVIDIA is
untested and there is no CPU fallback. Hosted backends do not need Vulkan:

```sh
voxmasq backend configure voxtral-api
voxmasq backend set voxtral-api
```

## Keymasq unavailable

`checks.keymasq` is false, or dictation finishes without typed text. Start
Keymasq 0.20.0 or newer so its daemon and session socket exist, then check the
socket path (`$XDG_RUNTIME_DIR/keymasq/session.sock` by default). Use
`output = "stdout"` or `voxmasq demo` to verify recognition without typing.

## Busy, finishing, or demo lock

- Configuration commands report busy during a recording: finish with
  `voxmasq stop --wait` or discard with `voxmasq cancel`, then retry.
- `start` during flushing/draining reports busy; `toggle` while finishing is a
  no-op. Wait for completion and try again.
- Demo and service share a single-instance lock and cannot run together.
  The second one fails with
  `Voxmasq is already running; use its recording controls or shut it down`.
  Stop the service before the demo:
  `systemctl --user stop voxmasq.service`.

## Empty transcript or API errors

- Say something after Listening appears; very short or silent takes flush empty.
- Test the mic without typing: `voxmasq demo --seconds 5`, or list sources
  with `voxmasq microphone list` and set one explicitly.
- Hosted 401/credential errors mean the key is wrong or lacks access. Re-run
  `voxmasq backend configure BACKEND`, keep keys out of CLI arguments and TOML,
  and remember terminal env vars do not reach the existing systemd service.
- Invalid `~/.config/voxmasq/vocabulary.toml` blocks dictation until fixed.
  Check it with `voxmasq vocabulary list` and `voxmasq vocabulary test TEXT`.
