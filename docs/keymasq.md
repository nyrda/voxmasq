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

Ordering follows user configuration for append-only backends. Muse and Inworld
always use ordered requests because corrections depend on previous playback. Ordered requests participate in Keymasq's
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
`~/.nix-profile/bin/voxmasq`. Under `nix run` nothing is installed, so setup
warns that the superkey's command does not exist yet. It preserves an existing `voxmasq.toml`, including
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

## Revisable dictation

Muse and Inworld can revise earlier words or punctuation. Voxmasq compares the
latest transcript to the last completed playback, preserves the common prefix,
and sends `<backspace:N>` followed by literal replacement text. For example,
`And so.` becoming `And so, my fellow Americans.` produces
`<backspace:1>, my fellow Americans.`. Larger deletions use multiple controls,
each with at most 100 presses. Only generated Backspace controls are interpreted;
transcript content remains escaped.

Keep the target textbox focused with the cursor at the dictated text's end until
recording and playback finish. Voxmasq does not detect focus changes, cursor
movement, selections, independent typing, or application autocorrection.
Backspace counts use Unicode code points. Editors that delete whole grapheme
clusters, such as combined accents or emoji sequences, can delete a different
amount. This path assumes ordinary Backspace behavior. GUI textboxes qualify,
and terminal inputs work as well: Backspace corrections have been verified
while dictating into a terminal coding-harness prompt.

Use `output = "stdout"` or the terminal demo to run without Keymasq. For Muse
and Inworld, stdout prints only the final transcript; it cannot patch previously
written bytes. Local and Mistral stdout output still streams append-only text.

## Spacing between recordings

By default, after recognition finishes successfully, nonempty dictation receives a trailing
space unless it already ends in whitespace. This applies to all Keymasq backends,
after vocabulary replacement and final transcript corrections. Consecutive
recordings therefore produce `First sentence. Next sentence.`. Empty recordings
and recognition failures add no separator. Training transcripts and stdout keep
their existing formatting. Cancellation does not undo any separator already typed.

Set `trailing_space = false` under `[keymasq]` in
`~/.config/voxmasq/config.toml` to disable this. Restart the service after editing.
Muse queues the separator with its final transcript. Inworld queues it when its
stream completion event confirms the final transcript. Both happen before
WebSocket cleanup, while respecting any typing already queued. Local and Mistral
queue it when their backend finish call returns.
