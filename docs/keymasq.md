# Keymasq connection

Voxmasq uses an already-running Keymasq session for literal text output. Keymasq
must support tracked playback requests with completion events, ordering, and
cancellation. These were introduced by
[Keymasq PR #262](https://github.com/nyrda/keymasq/pull/262).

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

## Your bindings

Configure any preferred hotkeys in Keymasq to execute these commands:

| Action | Command |
| --- | --- |
| Start | `voxmasq start` |
| Stop and finish | `voxmasq stop` |
| Toggle | `voxmasq toggle` |
| Cancel pending output | `voxmasq cancel` |

Use the installed executable, for example `~/.nix-profile/bin/voxmasq`, if the
shortcut environment needs an absolute path. Avoid `nix run` in bindings because
it can perform evaluation or builds. Choosing keys, press/release actions,
profiles, device grabbing, and profile priority is entirely your responsibility.
Voxmasq has no Keymasq configuration writer.

Text goes to whichever application has focus when Keymasq plays the request.
Voxmasq does not switch or pin focus. Text is escaped as literal text; inline
macro controls are not interpreted. Line breaks and tabs become spaces.

A playback acknowledgement confirms acceptance. A completion event confirms
Keymasq finished emitting its events; it does not prove the application consumed
them. On disconnect or cancellation, Voxmasq drops pending output and closes its
owner connection, cancelling owned requests. It never retries uncertain output.

Use `output = "stdout"` or the terminal demo to run without Keymasq.
