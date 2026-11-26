# Keymasq connection

Voxmasq requires **Keymasq 0.20.0 or newer** for pasting or typing into applications.
It connects to an already-running Keymasq session and uses tracked playback,
completion events, ordering, cancellation, and Unicode typing from that release.
[Instructions](instructions.md) that call saved macros with
`<macro:NAME>` need the next Keymasq release after 0.20.0; older versions type
the control as text.

Default session socket: `$XDG_RUNTIME_DIR/keymasq/session.sock`. To select another:

```toml
[keymasq]
session_socket = "/path/to/session.sock"
insert = "paste" # or "type" or "clipboard"; with correction on
paste_shortcut = "shift+insert" # with correction on
paste_settle_ms = 150 # wait after pasting before instruction controls
ordered = true # live typing of append-only backends
down_ms = 2 # how long each key is held
pause_ms = 2 # the wait after each key
```

Voxmasq delivers text in one of two modes:

- With correction on, the default, nothing is sent while you speak. After
  recognition and correction finish, Voxmasq sends one tracked, ordered request
  that pastes or types the final text, with the controls of any
  [instructions](instructions.md) around it. See
  [paste and typing](#paste-and-typing).
- With correction off (`enabled = false` under `[correction]`), text is typed
  while you speak. See [live typing](#live-typing).

Ordered requests participate in Keymasq's shared FIFO; other configured work
may delay output. The connection remains open through completion or
cancellation.

## Push-to-talk

`voxmasq setup` installs `~/.config/keymasq/superkeys/voxmasq.toml`, respecting
`XDG_CONFIG_HOME`. It creates a superkey named **Voxmasq** in overload mode:

- On press, run `voxmasq start`.
- On release, run `voxmasq stop --wait`.

Overload mode fires the press action immediately, without waiting for a hold
threshold. The release action finishes recognition, then correction and
pasting, or the remaining live typing.

In your Keymasq profile, select a key or button, choose **Super Keys** in the action
picker, and select **Voxmasq**. Hold that key to dictate and release it to finish.
Use a profile active across your applications for global push-to-talk.

Setup uses the absolute path of the `voxmasq` that ran it, or of `voxmasq` on
your `PATH`, such as `~/.nix-profile/bin/voxmasq` or `/usr/bin/voxmasq`. Under
`nix run` nothing is installed, so the superkey runs `voxmasq` from `PATH` and
setup warns that it is not installed yet. It preserves an existing `voxmasq.toml`, including
any edits you made in Keymasq. To change its commands later, edit the Voxmasq
superkey in Keymasq's **Super Keys** dialog.

## Other bindings

You can also configure hotkeys in Keymasq to execute these commands:

| Action | Command |
| --- | --- |
| Start | `voxmasq start` |
| Stop and finish | `voxmasq stop` |
| Toggle | `voxmasq toggle` |
| Cancel the dictation | `voxmasq cancel` |

Use the installed executable, for example `~/.nix-profile/bin/voxmasq` or
`/usr/bin/voxmasq`, if the
shortcut environment needs an absolute path. Avoid `nix run` in bindings because
it can perform evaluation or builds. You control profiles, device grabbing, and
profile priority. Setup adds the superkey definition without changing bindings
or starting Keymasq services.

### Per-application choices

Keymasq switches profiles with the focused application, so a binding in a
profile can start Voxmasq with [choices for that dictation](cli.md#choices-at-start).
For a game that ignores paste shortcuts, add a second superkey in Keymasq's
**Super Keys** dialog, or as `~/.config/keymasq/superkeys/voxmasq-type.toml`:

```toml
name = "Voxmasq (type)"
mode = "overload"

[[actions.overload_down]]
action = "exec"
cmd = "/home/you/.nix-profile/bin/voxmasq start --with type"

[[actions.overload_up]]
action = "exec"
cmd = "/home/you/.nix-profile/bin/voxmasq stop --wait"
```

Bind it to your push-to-talk key in the game's profile and keep the
**Voxmasq** superkey in the others. `--with clean-up` cleans up every
dictation in a chat application, and `--with send` presses Enter after
each one. The choices are made when recording starts, so if you switch
applications during a recording, the first application's choices apply.

Text goes to whichever application has focus when Keymasq plays the request.
Voxmasq does not switch or pin focus. With correction on, nothing is sent
while you speak, so you can switch windows during a recording; the text lands
where focus is after stop. Line breaks and tabs become spaces.

A playback acknowledgement confirms acceptance. A completion event confirms
Keymasq finished emitting its events; it does not prove the application consumed
them. On disconnect or cancellation, Voxmasq drops pending output and closes its
owner connection, cancelling owned requests. It never retries uncertain output.

## Paste and typing

This mode applies when correction is on. After stop, Voxmasq copies the final text to both the Wayland clipboard and the
primary selection with the bundled `wl-copy`. Then Keymasq inserts it:

- `insert = "paste"`, the default, presses `paste_shortcut`, sent as a
  `<shortcut:shift+insert>` control. The text itself never passes through
  keystrokes, so long dictations and any Unicode paste at once.
- `insert = "type"` types the text as escaped literal text. Inline macro
  controls in the transcript are not interpreted. Use it for applications
  that ignore paste shortcuts.
- `insert = "clipboard"` only copies the text. Nothing is sent to Keymasq, so
  this mode works without a Keymasq session, and the overlay shows Copied.

[Instructions](instructions.md) can choose another mode for one dictation.

Shift+Insert is the default because it pastes in terminals and most GUI apps.
Ctrl+V does not paste in most terminals. Some terminals paste the primary
selection on Shift+Insert, which is why both selections are set. If an
application ignores Shift+Insert, set `paste_shortcut` to `"ctrl+v"` or
`"ctrl+shift+v"`, or use `insert = "type"`. The shortcut is Keymasq shortcut
syntax without angle brackets or spaces.

Your clipboard and primary selection keep the dictation afterward. If Keymasq
is unavailable or playback fails, the recording fails with an error saying the
transcript is on the clipboard, and the overlay shows Copied to clipboard, so
you can paste it yourself. Nothing is retried.

Use `output = "stdout"` or the terminal demo to run without Keymasq. Stdout
prints the final text once, followed by a newline.

## Instructions

[Instructions](instructions.md) add Keymasq controls before or after the
final text in the same request, or choose the insert mode for one dictation.
After a paste, Voxmasq waits `paste_settle_ms`, 150 by default, before the
controls that follow, because applications read pasted text asynchronously.
Raise it if an application sends before the text arrives. An instruction can
set its own `paste_shortcut`, `paste_settle_ms`, `down_ms`, and `pause_ms`, for
example Ctrl+V, a shorter wait, and keys held long enough for one game's chat
to see them. Clipboard mode sends no keystrokes,
including instruction controls.

## Live typing

This mode applies when correction is off, including `voxmasq demo
--no-correction`. Text is typed through Keymasq as it is recognized, escaped as
literal text; inline macro controls are not interpreted. The clipboard is not
used, and `insert` and `paste_shortcut` have no effect.

### Chosen instructions while typing live

Spoken instructions need the correction model, but instructions chosen with
[`voxmasq start --with NAME`](cli.md#choices-at-start) do not, so they work
with live typing too:

```sh
voxmasq start --no-correction --with to_party --with send
```

Their `before` controls play with the first typed words and their `after`
controls once the last words are typed, so nothing plays if nothing was
recognized. No trailing space is added. Backspace revisions only erase
dictated text, never what the controls typed, but they assume the cursor
stays where the controls left it. `--with type` changes nothing here, since
live typing always types. Instructions with a prompt, and ones that paste or
only copy, are rejected because they need the correction pass. Cancelling a
recording skips the `after` controls.

Ordering follows the `ordered` setting for append-only backends. `qwen-local`, Muse,
Inworld, Vercel, and OpenAI always use ordered requests because corrections depend on previous
playback. Voxmasq sends at most one tracked request at a time and merges text
arriving during playback into the next request. Pending text is bounded to
16,384 characters.

With `output = "stdout"`, `voxtral-api` streams append-only text.
`qwen-local`, Muse, Inworld, Vercel, and OpenAI print only the final transcript, since stdout cannot patch
previously written bytes. A newline follows each recording.

### Revisable dictation

`qwen-local`, Muse, Inworld, Vercel, and OpenAI can revise earlier words or punctuation. Voxmasq compares the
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

## Spacing between recordings

By default, nonempty Keymasq dictation receives a trailing space unless it
already ends in whitespace. Consecutive recordings therefore produce
`First sentence. Next sentence.`. Training transcripts and stdout keep their
existing formatting.

With correction on, the space is added to the final text after vocabulary
replacement and correction, before it is copied, so it is part of the
clipboard contents too. Clipboard mode and instructions with controls
add no space. Empty recordings, failures, and cancelled recordings paste
nothing.

With live typing, the space is typed after recognition finishes successfully,
after vocabulary replacement and final transcript corrections. Empty recordings
and recognition failures add no separator. Cancellation does not undo any
separator already typed. Muse, Vercel, and OpenAI queue the separator with their
final transcript.
Inworld queues it when its stream completion event confirms the final
transcript. Both happen before WebSocket cleanup, while respecting any typing
already queued. Local and Mistral queue it when their backend finish call
returns.

Set `trailing_space = false` under `[keymasq]` in
`~/.config/voxmasq/config.toml` to disable this.
