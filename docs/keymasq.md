# Keymasq connection

Voxmasq requires **Keymasq 0.20.0 or newer** for pasting or typing into applications.
It connects to an already-running Keymasq session and uses tracked playback,
completion events, ordering, cancellation, and Unicode typing from that release.
[Spoken instructions](#spoken-instructions) that call saved macros with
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
down_ms = 2
pause_ms = 2
```

Voxmasq delivers text in one of two modes:

- With correction on, the default, nothing is sent while you speak. After
  recognition and correction finish, Voxmasq sends one tracked, ordered request
  that pastes or types the final text, with the controls of any
  [spoken instructions](#spoken-instructions) around it. See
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
| Cancel the dictation | `voxmasq cancel` |

Use the installed executable, for example `~/.nix-profile/bin/voxmasq`, if the
shortcut environment needs an absolute path. Avoid `nix run` in bindings because
it can perform evaluation or builds. You control profiles, device grabbing, and
profile priority. Setup adds the superkey definition without changing bindings
or starting Keymasq services.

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

Spoken instructions can choose another mode for one dictation.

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

## Spoken instructions

With correction on, you can say instructions at the start or end of a
dictation. They are removed from the text and change how it is delivered.
Saying "in guild chat good morning send" with the guild instruction below
copies `good morning` and sends one request:

```text
<macro:Guild chat><shortcut:shift+insert><wait:150><enter>
```

Four instructions are built in:

| Name | Say | Where | Effect |
| --- | --- | --- | --- |
| `send` | "send" | end | Press Enter after the text |
| `type` | "type", "type out" | start | Type instead of pasting |
| `copy` | "copy", "to clipboard" | start | Only copy; send nothing to Keymasq |
| `paste` | off by default | start | Paste, for when `insert` is `type` or `clipboard` |

`paste` is off because pasting is already the default and "paste" often
starts a sentence. Turn it on with a `paste.toml` that sets `say = ["paste"]`.

Each instruction is a file in the `instructions` folder next to `config.toml`,
by default `~/.config/voxmasq/instructions/`. The file name is the
instruction's name. Add `guild.toml`:

```toml
say = ["guild chat", "in guild chat"]
at = "start"                     # "start" or "end" of the dictation
before = "<macro:Guild chat>"    # Keymasq controls before the text
after = ""                       # Keymasq controls after the text
insert = "type"                  # optional: paste, type, or clipboard
```

An instruction needs `say`, `at`, and at least one of `before`, `after`, or
`insert`. `before` and `after` use Keymasq's
[type macro syntax](https://github.com/nyrda/keymasq/blob/master/docs/macros.md#type-macro-inline-controls),
such as `<enter>`, `<wait:80>`, or `<macro:NAME>` for a saved macro. You write
these controls; the dictated text itself is still pasted or escaped, so it can
never become keystrokes. Each `<` must be closed with `>` or escaped as `\<`,
and the value must not end with a backslash, so a control cannot run into the
text or the next control. Keymasq reads `\<` as a literal `<`, so typed text
that ends in a backslash types the `after` controls as text. File names use
letters, digits, `-`, and `_` before `.toml`; hidden files are ignored. Each
phrase can belong to one instruction per edge. Saved changes apply to the next
dictation without a restart, and a notification says whether they loaded. An
invalid file keeps the previous instructions in use.

To change a built-in, give its file only the fields you want, for example
`send.toml` with `say = ["send it"]` keeps its Enter. `say = []` turns an
instruction off.

How instructions are recognized:

- The correction model receives the instruction list and reports which
  phrases at the edges were addressed to Voxmasq, so "Send it to Anna." stays
  text while "Good morning, send." ends with `send`. Misheard phrases count.
  Voxmasq removes a reported phrase only if it is really at that edge of the
  corrected text.
- If correction fails or its answer cannot be used, the configured phrases are
  matched exactly, ignoring case and punctuation. That fallback cannot tell
  "copy the file" from the `copy` instruction.
- Several instructions can follow each other, as in "guild chat type out good
  morning send", and a dictation can be only instructions: "send" alone
  presses Enter. A repeated instruction, as in "send send", applies once.

How they combine:

- The request plays every `before` in spoken order, then the text, then every
  `after`.
- Applications read pasted text asynchronously, so after a paste Voxmasq waits
  `paste_settle_ms`, 150 by default, before the `after` controls. Raise it
  under `[keymasq]` if an application sends before the text arrives.
- If several instructions set `insert`, the last one spoken wins.
- Clipboard mode sends no keystrokes at all, including `before` and `after`.
- No trailing space is added when an instruction sends controls, so "send"
  does not send a space.
- The overlay result lists the applied instructions, such as Pasted · guild, send.

A wrong match is acted on like any other: "send" presses Enter. Leave out
instructions you are not sure the recording caught. Instructions need
correction on; with live typing, the words are typed before they can be
recognized.

## Live typing

This mode applies when correction is off, including `voxmasq demo
--no-correction`. Text is typed through Keymasq as it is recognized, escaped as
literal text; inline macro controls are not interpreted. The clipboard is not
used, and `insert` and `paste_shortcut` have no effect.

Ordering follows the `ordered` setting for append-only backends. Muse and
Inworld always use ordered requests because corrections depend on previous
playback. Voxmasq sends at most one tracked request at a time and merges text
arriving during playback into the next request. Pending text is bounded to
16,384 characters.

With `output = "stdout"`, local and Mistral output streams append-only text.
Muse and Inworld print only the final transcript, since stdout cannot patch
previously written bytes. A newline follows each recording.

### Revisable dictation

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

## Spacing between recordings

By default, nonempty Keymasq dictation receives a trailing space unless it
already ends in whitespace. Consecutive recordings therefore produce
`First sentence. Next sentence.`. Training transcripts and stdout keep their
existing formatting.

With correction on, the space is added to the final text after vocabulary
replacement and correction, before it is copied, so it is part of the
clipboard contents too. Clipboard mode and spoken instructions with controls
add no space. Empty recordings, failures, and cancelled recordings paste
nothing.

With live typing, the space is typed after recognition finishes successfully,
after vocabulary replacement and final transcript corrections. Empty recordings
and recognition failures add no separator. Cancellation does not undo any
separator already typed. Muse queues the separator with its final transcript.
Inworld queues it when its stream completion event confirms the final
transcript. Both happen before WebSocket cleanup, while respecting any typing
already queued. Local and Mistral queue it when their backend finish call
returns.

Set `trailing_space = false` under `[keymasq]` in
`~/.config/voxmasq/config.toml` to disable this. Restart the service after editing.
