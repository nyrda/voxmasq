# CLI and service

`voxmasq --help` lists commands. `--config PATH` before the command selects a
configuration file. Settings are validated strictly; unknown fields are errors.

## Service

The package provides `share/systemd/user/voxmasq.service`, which runs
`voxmasq daemon` using the executable in `~/.nix-profile/bin`. The daemon stays
in the foreground, owns the selected backend, and listens on
`$XDG_RUNTIME_DIR/voxmasq/control.sock`. That directory is private to the user.
The demo and daemon share a single-instance lock.

```sh
systemctl --user daemon-reload
systemctl --user enable --now voxmasq.service
systemctl --user status voxmasq.service
journalctl --user -u voxmasq.service
```

If the user manager does not search the Nix profile's unit directory, link the
provided unit explicitly before enabling it:

```sh
systemctl --user link ~/.nix-profile/share/systemd/user/voxmasq.service
systemctl --user daemon-reload
```

Custom Nix profiles need an `ExecStart` override pointing at their `voxmasq` binary.
The standard unit uses the profile path so profile upgrades select the new binary
on restart. After upgrading, run `systemctl --user restart voxmasq.service`.

## Update and remove

Use `nix profile list` to find the installed Voxmasq entry. Its name depends on
where it was installed from. Upgrade that entry with `nix profile upgrade NAME`,
then run `systemctl --user restart voxmasq.service` when dictation is idle.

To remove Voxmasq, first run `systemctl --user disable --now voxmasq.service`,
then `nix profile remove NAME` using that entry's name. Run
`systemctl --user daemon-reload` afterward. Settings and credentials remain in
`~/.config/voxmasq` and can be removed separately if no longer needed.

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

## Recording controls

| Command | Meaning |
| --- | --- |
| `start` | Start recording; repeated start during connection/recording is a no-op |
| `stop` | Stop capture and flush remaining recognition and text output |
| `toggle` | Start while idle; stop while connecting/recording; no-op while finishing |
| `cancel` | Stop and discard pending text; already typed text remains |
| `status --json` | Machine-readable state and last recording metrics, without transcript text |
| `shutdown` | Cancel recording and exit the daemon |

Controls require a running daemon. They acknowledge acceptance by default.
`start --wait` waits for recording readiness. `stop --wait` and `cancel --wait`
wait for completion. `--timeout SECONDS` defaults to 30 and only limits waiting;
it does not cancel a recording or replay text. Another client can still cancel
while one client waits. Use a second start only after the previous recording has
finished; start during flushing/draining reports busy.

Exit status is 0 for success, 1 for an operational error, 2 for invalid CLI or
configuration, 3 for a wait timeout, and 130 for an interrupted CLI. Interrupting
a waiting control client leaves the daemon recording; use `cancel` explicitly.

## Configuration commands

`setup` asks for backend, backend-specific settings, and microphone, then installs
the [Voxmasq push-to-talk superkey](keymasq.md#push-to-talk) in Keymasq. It preserves
an existing superkey file. You map the superkey to a key or button and enable the
Voxmasq service yourself. Configuration commands save settings and
apply them to an idle daemon. During a recording they report busy.

```sh
voxmasq backend list
voxmasq backend configure voxtral-local
voxmasq backend configure voxtral-api
voxmasq backend set voxtral-api
voxmasq microphone list
voxmasq microphone set 'PIPEWIRE_NODE_NAME'
```

Use generic field assignment for noninteractive configuration:

```sh
voxmasq backend configure voxtral-local --set chunk_ms 320
voxmasq backend configure voxtral-api --set api_key_file /private/path/key
```

Credentials are entered interactively with hidden input, or read from a private
file. `MISTRAL_API_KEY` is read by the daemon process; a variable set only in a
separate terminal does not automatically reach an existing systemd service.
The credential file is usually simpler for service use.

Hand-editing TOML requires a service restart. Normal CLI configuration changes
persist and apply immediately while idle. Backend switches validate the target,
close the previous backend, then initialize the new one. Local inference loads
lazily on the next recording. Preparation failure leaves
an explicit error state; no cloud fallback or automatic retranscription occurs.
Select a backend again to retry. Cancelling local inference reaps its worker;
the next recording captures and buffers audio while reloading. Stop during reload
finishes captured speech once inference is ready; cancel discards it. An unloaded
backend reports `idle` with `ready: false`, and accepts recording commands normally.

## Terminal testing

```sh
voxmasq demo
voxmasq demo --backend voxtral-api
voxmasq demo --seconds 10
voxmasq demo --sample /path/to/mono-16khz-pcm16.wav
voxmasq demo --sample /path/to/mono-16khz-pcm16.wav --fast
voxmasq doctor
```

The interactive demo uses Enter to start and stop. Timings and prompts go to
stderr; transcript text goes to stdout. `--seconds` records once immediately.
WAV replay is paced by sample count unless `--fast` is selected. `doctor` checks
configured tools and the Keymasq connection when that output is selected; it
never types, loads the model, or makes a transcription API call.

## Vocabulary commands

`vocabulary add SOURCE TARGET`, `remove SOURCE`, `list`, and `test TEXT` manage
or preview corrections without inference. `add --force` overwrites a conflicting
rule. `vocabulary teach PHRASE` opens guided training through the running daemon.
See [Vocabulary](vocabulary.md) for the complete workflow and file format.
