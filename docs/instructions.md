# Instructions

An instruction tells Voxmasq what to do with a dictation. It can wrap the
text, change the text, or both:

- **Wrap**: press keys before or after the text, or choose how it is
  inserted. "Good morning, send" pastes `Good morning` and presses Enter.
- **Change**: have the correction model rewrite the text by a prompt.
  "Translate to English, guten Morgen" pastes `good morning`.

Each instruction is a table in one file, `instructions.toml`. You apply it
by saying its phrase, by choosing it when recording starts, or by setting it
to apply always.

Saying "in guild chat, good morning, send" with the
[guild instruction](#write-your-own) below delivers `good morning` in one
Keymasq request:

```text
<macro:Guild chat><shortcut:shift+insert><wait:150><enter>
```

That runs your saved Guild chat macro, pastes the text, waits for it to land,
and presses Enter.

Instructions need the [correction pass](correction.md), which is on by
default: the correction model decides which words were addressed to Voxmasq,
and it applies the prompts. With live typing, words are typed before they can
be recognized. Instructions chosen with `voxmasq start --with NAME` that only
add keys work with live typing too, see
[chosen instructions while typing live](keymasq.md#chosen-instructions-while-typing-live).

## What Voxmasq ships

| Name | Say | Does |
| --- | --- | --- |
| `send` | "send", at the end | Presses Enter after the text |
| `type` | "type", "type out" | Types the text instead of pasting it |
| `copy` | "copy", "to clipboard" | Only copies the text and sends nothing to Keymasq |
| `paste` | not spoken | Pastes, for when `insert` under `[keymasq]` is `type` or `clipboard` |
| `translate` | "translate to {language}", "translate into {language}" | Translates the text |
| `clean-up` | "clean up", "fix the grammar" | Rewrites rambling as clear prose |
| `path` | "path" | Writes the words as a file path |
| `address` | "address", "web address" | Writes the words as a web address |

| Dictated | Pasted |
| --- | --- |
| translate to English, guten Morgen zusammen, wie geht es euch heute | good morning everyone, how are you today? |
| clean up, so I was, um, thinking that we we could maybe fix the the bug tomorrow, if that's, like, okay | I was thinking that we could maybe fix the bug tomorrow, if that's okay. |
| path home anna projects voxmasq | /home/anna/projects/voxmasq |
| address httpx.com home | https://x.com/home |

These are real results through Codex with GPT-6.1 Sol. Instructions combine,
as in "translate to English, guild chat, guten Morgen, send", and a dictation
can be only instructions: "send" alone presses Enter.

`paste` has no phrase because pasting is already the default and "paste"
often starts a sentence.

## The instructions file

All instructions live in `instructions.toml` next to `config.toml`, by
default `~/.config/voxmasq/instructions.toml`. Each one is a table, and the
table name is the instruction's name:

```toml
# "Good morning, send" pastes "Good morning" and presses Enter.
[send]
say = ["send"]
at = "end"
after = "<enter>"
```

When the file does not exist, Voxmasq creates it with the eight instructions
above, each with a comment that explains it.

- Edit a table to change its phrases or what it does.
- Delete a table to remove that instruction. It stays deleted.
- Add a table for an instruction of your own.

```sh
voxmasq instructions list            # every instruction, what to say, what it does
voxmasq instructions restore         # add every shipped instruction that is missing
voxmasq instructions restore send    # replace the [send] table with the shipped one
```

The settings app's Instructions page edits the same tables: a list of every
instruction, and an editor for its phrases, where it is said, the prompt, how
the text is delivered, the keys before and after it, and the switches for
`always`, `stream = false`, and `discard`. It checks a change as the daemon
checks the whole file before it saves, and keeps the fields it does not show,
such as `down_ms`, which its **Open File** edits. Its Test field corrects a
typed dictation with the saved instructions and shows which applied, their
slot values, and the result, as `voxmasq correct` does. From the terminal:

```sh
voxmasq instructions set new-line --say "new line" --at end --after "<shortcut:shift+enter>"
voxmasq instructions rename new-line newline
voxmasq instructions remove newline
```

Both change only that table and keep the rest of the file, comments
included. See [instruction commands](cli.md#instruction-commands).

Saved changes apply to the next dictation without a restart, and a
notification says whether they loaded. An invalid file keeps the previous
instructions in use. `restore` keeps the rest of the file as it is: a named
table is replaced where it stands, and missing ones are added at the end. It
writes nothing if a shipped phrase would collide with one of yours, or if the
file is not valid TOML. Instructions added in later Voxmasq versions appear
in `list` as shipped but not in your file.

## Write your own

Add a table to `~/.config/voxmasq/instructions.toml`:

```toml
# "in guild chat, good morning, send" posts to guild chat.
[guild]
say = ["guild chat", "in guild chat"]
before = "<macro:Guild chat>"
```

[`examples/instructions.toml`](../examples/instructions.toml) holds commented
starting points.

| Field | Meaning |
| --- | --- |
| `say` | Up to 16 phrases that trigger the instruction. Matching ignores case and punctuation. Leave it out for an instruction that is only chosen or always on. |
| `at` | `"start"` or `"end"`: where in the dictation the phrase is said. Default `"start"`. |
| `before` | Keymasq controls played before the text. |
| `after` | Keymasq controls played after the text. |
| `insert` | `"paste"`, `"type"`, or `"clipboard"` for this dictation. |
| `paste_shortcut` | The paste key for this dictation, such as `"ctrl+v"`, in place of `[keymasq]`'s. |
| `paste_settle_ms` | The wait after pasting before `after` controls, in place of `[keymasq]`'s. |
| `down_ms`, `pause_ms` | How long Keymasq holds each key, and waits after it, for this dictation, in place of `[keymasq]`'s 2 ms. Raise them for a game that misses quick key presses. |
| `prompt` | A rule the correction model follows to change the text, in plain words, up to 2000 characters. |
| `always` | `true` applies the instruction to every dictation without saying it. Default `false`. |
| `stream` | With a `prompt`: `false` corrects the whole dictation in one turn after you stop, instead of sentence by sentence while you speak. Default `true`. |
| `discard` | `true` drops the dictation when the instruction is said. See [discard a dictation](#discard-a-dictation). |

An instruction needs at least one thing to do: `before`, `after`, `insert`,
a paste setting, `prompt`, or `discard`. Every other field is optional.

`before` and `after` use Keymasq's
[type macro syntax](https://github.com/nyrda/keymasq/blob/master/docs/macros.md#type-macro-inline-controls),
such as `<enter>`, `<wait:80>`, `<shortcut:ctrl+l>`, or `<macro:NAME>` for a
saved macro. Other characters in them are typed as written. `<macro:NAME>`
needs the Keymasq release after 0.20.0, and older versions type the control
as text. You write these controls. The dictated text itself is still pasted
or escaped, so it can never become keystrokes.

- Names use letters, digits, `-`, and `_`, as in `[to-party]`.
- Each phrase can belong to one instruction per edge.
- Each `<` in `before` and `after` must be closed with `>` or escaped as `\<`,
  and the value must not end with a backslash, so a control cannot run into
  the text or the next control.

### Change the text

A `prompt` makes the correction model rewrite the dictation:

```toml
[formal]
say = ["formal", "make it formal"]
prompt = "Rewrite the text in a formal, polite register. Keep the meaning and the language."
```

A word in braces in a phrase, such as `{language}`, stands for whatever you
say in its place, and the same word in `prompt` refers to it:

```toml
[translate]
say = ["translate to {language}", "translate into {language}"]
prompt = "Translate the text into {language}. Keep names, code, commands, paths, and URLs as they are."
```

An instruction with a prompt is said at the start, because the model rewrites
the text from the first sentence on. Two phrases that can match the same
words, such as "translate to {language}" and "translate to English", count as
the same phrase.

### Wrap and change at once

One instruction can do both. This one translates what you say, opens a
game's party chat, pastes with Ctrl+V, and sends:

```toml
# "party chat, bin gleich da" sends "/p I'll be right there"
[party]
say = ["party chat"]
prompt = "Translate the text into English."
before = "/<wait:110>p <wait:60>"
after = "<enter>"
paste_shortcut = "ctrl+v"
paste_settle_ms = 60
down_ms = 20
pause_ms = 20
```

Games often ignore Shift+Insert, and a short wait keeps the Enter quick,
while other applications keep the `[keymasq]` settings. Lower
`paste_settle_ms` until the game sends an empty line, then raise it a little.

A game reads the keyboard once a frame, so it can miss a key that is pressed
and released within 2 ms, and the key that opens its chat needs a moment
before the next one lands. Without `down_ms`, `pause_ms`, and the waits in
`before`, World of Warcraft can drop the `p` of `/p ` and answer
"Type '/help' for a listing of a few commands". Hold keys at least one frame,
16 ms at 60 frames per second. Opening chat with `/` takes longer when frames
slow down in busy scenes: 110 ms after it was reliable in World of Warcraft
at 120 frames per second, where 60 ms was not. For a game that ignores paste
shortcuts, use `insert = "type"` and leave out the paste settings.

A game key that opens the chat on the right channel avoids typing the
channel at all. In World of Warcraft, a macro with the line
`/run ChatFrame_OpenChat("/p ")`, bound to an unused key such as Ctrl+F12,
opens party chat in one press, so `before = "<shortcut:ctrl+f12><wait:50>"`
replaces typing `/p `. Only the wait for the chat box to open remains.

### Discard a dictation

An instruction with `discard = true` throws the dictation away when you say
it. Nothing is copied or sent, not even the keys of instructions chosen with
`--with`, said, or always on:

```toml
# "pull the boss, scratch that" sends nothing.
[scratch]
say = ["scratch that"]
at = "end"
discard = true
```

This is the quick way out of a dictation that sends itself, such as the
party chat instruction above bound to a push-to-talk key. When you misspeak,
or the overlay shows a misheard word, say "scratch that" before you let go.
The overlay then says Discarded. `voxmasq cancel` does the same from a key.

A discard is only said: it takes `say`, and no other field that acts, nor
`always`, and `--with` rejects it. Like every spoken instruction it needs the
correction pass. Pick a phrase you would never end a real message with,
because a match drops the message without asking.

### More examples

Start a new line in chat apps where Enter sends, to dictate a message in
several parts:

```toml
# "first point done, new line"
[new-line]
say = ["new line"]
at = "end"
after = "<shortcut:shift+enter>"
```

Search in the browser's address bar:

```toml
# "look up nix flake check"
[search]
say = ["look up"]
before = "<shortcut:ctrl+l><wait:100>"
after = "<enter>"
insert = "type"
```

## Apply without saying it

- **For one dictation**: `voxmasq start --with NAME` applies an instruction
  as if it were said first, and `--with translate:language=English` fills a
  slot. Bind it to a key in a Keymasq profile to choose per application, see
  [per-application choices](keymasq.md#per-application-choices) and
  [choices at start](cli.md#choices-at-start). An instruction without `say`
  can only be applied this way or with `always`.
- **With a key of its own**: the editor's **Own key**, or `voxmasq
  instructions key NAME`, makes a Keymasq superkey that dictates with the
  instruction applied while held, and can bind a key to it. See
  [own keys](keymasq.md#own-keys-for-instructions).
- **For every dictation**: add `always = true` to its table. To clean up
  every dictation, add it under `[clean-up]`. Saying "clean up" then changes
  nothing, but the words are still removed from the text.

## How instructions are recognized

- The correction model receives the instruction list and reports which
  phrases at the edges were addressed to Voxmasq, so "Send it to Anna." stays
  text while "Good morning, send." ends with `send`. "Path handling is broken"
  and "Address the review comments first" stay text too. Misheard phrases
  count. Voxmasq removes a reported phrase only if it is really at that edge
  of the corrected text.
- If correction fails or its answer cannot be used, the configured phrases are
  matched exactly, ignoring case and punctuation.
- A repeated instruction, as in "send send", applies once.
- A prompt covers the whole dictation. Finished sentences are still corrected
  while you speak: once the first sentence's reply names the instruction,
  every later sentence is sent with that name, so the model keeps applying it.
- With `stream = false`, nothing is corrected while you speak. If the
  instruction was heard in a sentence that was already sent, the whole
  dictation is sent again after you stop. `path` and `address` use this
  because a pause can make the recognizer end a sentence in the middle of a
  path. The wait after stop then grows with the dictation's length.

## How they combine

- The request plays every `before` in spoken order, then the text, then every
  `after`.
- Instructions that always apply come first, then the ones chosen with
  `--with`, then the spoken ones. One that is both chosen and said applies
  once, where it was said.
- Applications read pasted text asynchronously, so after a paste Voxmasq
  waits `paste_settle_ms`, 150 by default, before the `after` controls. Raise
  it under `[keymasq]` if an application sends before the text arrives.
- If several instructions set `insert`, `paste_shortcut`,
  `paste_settle_ms`, `down_ms`, or `pause_ms`, the last one wins.
- Clipboard mode sends no keystrokes at all, including `before` and `after`.
- A dictation of only instructions sends just their controls and leaves the
  clipboard unchanged.
- No trailing space is added when an instruction sends controls, so "send"
  does not send a space.
- The overlay result lists the applied instructions, such as
  Pasted · guild, send. `voxmasq correct` reports them too.

## When a prompt fails

If correction fails, times out, or a reply is rejected, a prompt you said or
chose may have changed only part of the text, or none of it. The same holds
when the model's reply named no instruction but the phrase is found exactly
as configured. Voxmasq then only copies the text to the clipboard and sends
nothing to the application, not even the keys of instructions such as
"send". The overlay says Copied uncorrected. A prompt with `always = true`
that fails is handled like a failed correction: what was corrected is kept,
and the rest is pasted as drafted.

## Safety rails

Without a prompt, the model can only make small exact-match edits, and a
reply that rewrites the text is rejected. While a prompt applies, the model
sends back the whole changed text, so Voxmasq checks less:

- A rewritten text is accepted only while a prompt applies: one that is
  always on, or one the model reported at the start. While a prompt you said
  or chose applies, a reply with only small edits counts as failed, since the
  prompt needs the whole text.
- A reported prompt counts only if the rewritten text starts with its phrase,
  after at most two words that lead into it, such as "okay" in
  "Okay, translate to English, …". Those words are removed with the phrase.
  Further into the text, the phrase is text, so a reply that applied it
  anyway is rejected and the dictation is pasted as you said it. A rewrite
  that drops a phrase you said at the start counts as failed.
- It must stay between a quarter and four times the length of what was
  dictated, counted in UTF-8 bytes, so a translation into Chinese passes but
  an emptied text or a long answer does not. An answer of similar length
  gets through.
- A prompt only changes text. Keystrokes come only from `before` and `after`,
  which you wrote, and the text is pasted or typed as literal text.

## Limits

- A wrong match is acted on like any other: "send" presses Enter, and a
  dictation that starts with "translate to English" as part of the text gets
  translated. Leave out instructions you are not sure the recording caught.
- If correction fails, exact matching cannot tell "copy the file" from the
  `copy` instruction, and a word in braces matches one word. The model also
  hears longer values, such as "Brazilian Portuguese".
- Text after a start phrase keeps the case the model gave it, so "translate
  to English, guten Morgen" pastes "good morning" with a lowercase g.
- Prompts are only recognized at the start, where the model may count a word
  or two such as "okay" as leading into them. At the end, they are text.
- Keymasq reads `\<` as a literal `<`, so typed text that ends in a backslash
  types the `after` controls as text.
- Spoken instructions and prompts need correction on. Each prompt goes to the
  correction engine's provider with every dictation.
- The [benchmark](benchmarks.md) does not cover prompts yet. See
  [validation](validation.md#modifiers-october-21-2026) for the checks so far.
