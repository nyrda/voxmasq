# Keymasq connection

Voxmasq requires **Keymasq 0.20.0 or newer** for typing into applications.
It connects to an already-running Keymasq session and uses tracked playback,
completion events, ordering, cancellation, and Unicode typing from that release.

Default session socket: `$XDG_RUNTIME_DIR/keymasq/session.sock`. To select another:

```toml
[keymasq]
session_socket = "/path/to/session.sock"
ordered = true
down_ms = 2
pause_ms = 2
```

Ordering is user configuration. Voxmasq forwards that choice to Keymasq without
inspecting other clients or profiles. Ordered requests participate in Keymasq's
shared FIFO; other configured work may delay typing. Voxmasq sends at most one
tracked request at a time and merges text arriving during playback into the next
request. The connection remains open through completion or cancellation.

## Push-to-talk

`voxmasq setup` installs `~/.config/keymasq/superkeys/voxmasq.toml`, respecting
`XDG_CONFIG_HOME`. It creates a superkey named **Voxmasq** in overload mode:

- On press, run `voxmasq start`.
- On release, run `voxmasq stop --wait`.

Overload mode fires the press action immediately, without waiting for a hold
threshold. The release action finishes recognition and typing.

In your Keymasq profile, select a key or button, choose **Super Keys** in the action
picker, and select **Voxmasq**. Hold that key to dictate and release it to finish.
Use a profile active across your applications for global push-to-talk.

Setup uses the absolute path of `voxmasq` on your `PATH`, falling back to
`~/.nix-profile/bin/voxmasq`. It preserves an existing `voxmasq.toml`, including
any edits you made in Keymasq. To change its commands later, edit the Voxmasq
superkey in Keymasq's **Super Keys** dialog.

## Other bindings

You can also configure hotkeys in Keymasq to execute these commands:

| Action | Command |
| --- | --- |
| Start | `voxmasq start` |
| Stop and finish | `voxmasq stop` |
| Toggle | `voxmasq toggle` |
| Cancel pending output | `voxmasq cancel` |

Use the installed executable, for example `~/.nix-profile/bin/voxmasq`, if the
shortcut environment needs an absolute path. Avoid `nix run` in bindings because
it can perform evaluation or builds. You control profiles, device grabbing, and
profile priority. Setup adds the superkey definition without changing bindings
or starting Keymasq services.

Text goes to whichever application has focus when Keymasq plays the request.
Voxmasq does not switch or pin focus. Text is escaped as literal text; inline
macro controls are not interpreted. Line breaks and tabs become spaces.

A playback acknowledgement confirms acceptance. A completion event confirms
Keymasq finished emitting its events; it does not prove the application consumed
them. On disconnect or cancellation, Voxmasq drops pending output and closes its
owner connection, cancelling owned requests. It never retries uncertain output.

Use `output = "stdout"` or the terminal demo to run without Keymasq.
