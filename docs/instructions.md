# Spoken instructions

Words at the start or end of a dictation can tell Voxmasq what to do with the
text: press Enter after it, open a chat channel first, type it instead of
pasting it, or only copy it. Voxmasq removes those words from the text and
acts on them.

Saying "in guild chat, good morning, send" with the
[guild instruction](#your-own-instructions) below delivers `good morning` in
one Keymasq request:

```text
<macro:Guild chat><shortcut:shift+insert><wait:150><enter>
```

That runs your saved Guild chat macro, pastes the text, waits for it to land,
and presses Enter.

To change the text itself, for example to translate it, use
[modifiers](modifiers.md) instead.

Instructions need the [correction pass](correction.md),
which is on by default: the correction model decides which words were
addressed to Voxmasq. With live typing, words are typed before they can be
recognized. Instructions chosen with `voxmasq start --with NAME` work with
live typing too, see
[chosen instructions while typing live](keymasq.md#chosen-instructions-while-typing-live).

## Built-in instructions

| Name | Say | Where | Effect |
| --- | --- | --- | --- |
| `send` | "send" | end | Press Enter after the text |
| `type` | "type", "type out" | start | Type instead of pasting |
| `copy` | "copy", "to clipboard" | start | Only copy; send nothing to Keymasq |
| `paste` | off by default | start | Paste, for when `insert` is `type` or `clipboard` |

`paste` is off because pasting is already the default and "paste" often
starts a sentence. Any instruction, including `paste`, can also be chosen when
recording starts, without saying it, with
[`voxmasq start --with NAME`](cli.md#choices-at-start). Several instructions can follow each other, as in "guild
chat type out good morning send", and a dictation can be only instructions:
"send" alone presses Enter.

## Your own instructions

Each instruction is a file in the `instructions` folder next to `config.toml`,
by default `~/.config/voxmasq/instructions/`. The file name is the
instruction's name. Create `~/.config/voxmasq/instructions/guild.toml`:

```toml
say = ["guild chat", "in guild chat"]
at = "start"
before = "<macro:Guild chat>"
```

Saved changes apply to the next dictation without a restart, and a
notification says whether they loaded. An invalid file keeps the previous
instructions in use. [`examples/instructions/guild.toml`](../examples/instructions/guild.toml)
is a commented starting point.

| Field | Meaning |
| --- | --- |
| `say` | Up to 16 phrases that trigger the instruction. Matching ignores case and punctuation. |
| `at` | `"start"` or `"end"`: where in the dictation the phrase is said. |
| `before` | Keymasq controls played before the text. |
| `after` | Keymasq controls played after the text. |
| `insert` | Optional: `"paste"`, `"type"`, or `"clipboard"` for this dictation. |
| `paste_shortcut` | Optional: the paste key for this dictation, such as `"ctrl+v"`, in place of `[keymasq]`'s. |
| `paste_settle_ms` | Optional: the wait after pasting before `after` controls, in place of `[keymasq]`'s. |

An instruction needs `say`, `at`, and at least one of `before`, `after`, or
`insert`. With `say = []` it is never heard, but
[`voxmasq start --with NAME`](cli.md#choices-at-start) can still apply it. `before` and `after` use Keymasq's
[type macro syntax](https://github.com/nyrda/keymasq/blob/master/docs/macros.md#type-macro-inline-controls),
such as `<enter>`, `<wait:80>`, `<shortcut:ctrl+l>`, or `<macro:NAME>` for a
saved macro; other characters in them are typed as written. `<macro:NAME>`
needs the Keymasq release after 0.20.0; older versions type the control as
text. You write these controls; the dictated text itself is still pasted or
escaped, so it can never become keystrokes.

- File names use letters, digits, `-`, and `_` before `.toml`. Hidden files
  are ignored.
- Each phrase can belong to one instruction per edge.
- Each `<` in `before` and `after` must be closed with `>` or escaped as `\<`,
  and the value must not end with a backslash, so a control cannot run into
  the text or the next control.

### Change a built-in

Give a file with the built-in's name only the fields you want to change.
`send.toml` with `say = ["send it"]` keeps its Enter. `say = []` turns an
instruction off, and `paste.toml` with `say = ["paste"]` turns on the paste
instruction.

### Examples

Adapt these to your applications.

Open a game's party chat with a typed command, paste with Ctrl+V, and send.
Games often ignore Shift+Insert, and a short wait keeps the Enter quick, while
other applications keep the `[keymasq]` paste settings. Lower
`paste_settle_ms` until the game sends an empty line, then raise it a little:

```toml
# party.toml: "party chat, on my way"
say = ["party chat"]
at = "start"
before = "/p "
after = "<enter>"
insert = "paste"
paste_shortcut = "ctrl+v"
paste_settle_ms = 40
```

Bind `voxmasq start --with party` to a key to use it without saying "party
chat". If the game drops the keys right after the one that opens chat, wait a
frame there, as in `/<wait:16>p `. For a game that ignores paste shortcuts,
use `insert = "type"` and leave out the paste settings.

Start a new line in chat apps where Enter sends, to dictate a message in
several parts:

```toml
# new-line.toml: "first point done, new line"
say = ["new line"]
at = "end"
after = "<shortcut:shift+enter>"
```

Search in the browser's address bar:

```toml
# search.toml: "look up nix flake check"
say = ["look up"]
at = "start"
before = "<shortcut:ctrl+l><wait:100>"
after = "<enter>"
insert = "type"
```

## How instructions are recognized

- The correction model receives the instruction list and reports which
  phrases at the edges were addressed to Voxmasq, so "Send it to Anna." stays
  text while "Good morning, send." ends with `send`. Misheard phrases count.
  Voxmasq removes a reported phrase only if it is really at that edge of the
  corrected text.
- If correction fails or its answer cannot be used, the configured phrases are
  matched exactly, ignoring case and punctuation.
- A repeated instruction, as in "send send", applies once.

## How they combine

- The request plays every `before` in spoken order, then the text, then every
  `after`.
- Applications read pasted text asynchronously, so after a paste Voxmasq
  waits `paste_settle_ms`, 150 by default, before the `after` controls. Raise
  it under `[keymasq]` if an application sends before the text arrives.
- If several instructions set `insert`, `paste_shortcut`, or
  `paste_settle_ms`, the last one spoken wins.
- Clipboard mode sends no keystrokes at all, including `before` and `after`.
- A dictation of only instructions sends just their controls and leaves the
  clipboard unchanged.
- No trailing space is added when an instruction sends controls, so "send"
  does not send a space.
- The overlay result lists the applied instructions, such as
  Pasted · guild, send. `voxmasq correct` reports them too.

## Limits

- A wrong match is acted on like any other: "send" presses Enter. Leave out
  instructions you are not sure the recording caught.
- If correction fails, exact matching cannot tell "copy the file" from the
  `copy` instruction.
- Keymasq reads `\<` as a literal `<`, so typed text that ends in a backslash
  types the `after` controls as text.
- Spoken instructions need correction on.
