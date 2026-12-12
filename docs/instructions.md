# Instructions

Instructions tell Voxmasq what to do with a dictation: **wrap** it with Keymasq
keys or macros, **change** the text with a correction prompt, or both. All
instructions live as TOML tables in `~/.config/voxmasq/instructions.toml`
(auto-created on first run, hot-reloaded on save, invalid files keep the
previous setup active).

Spoken instructions and prompts require the [correction pass](correction.md),
which distinguishes spoken commands from normal text (*"Good morning, send"*
presses Enter, while *"Send it to Anna."* stays text). Key-only instructions
chosen with `voxmasq start --with NAME` also work with
[live typing](keymasq.md#chosen-instructions-while-typing-live).

## Shipped instructions

Manage instructions on the **Instructions** page in `voxmasq gui` or in
`instructions.toml`:

![Voxmasq settings app Instructions page listing shipped and custom instructions](images/settings-instructions.png)

| Name | Say | Does |
| --- | --- | --- |
| `send` | `"send"` (at end) | Presses Enter after the text |
| `type` | `"type"`, `"type out"` | Types text instead of pasting |
| `copy` | `"copy"`, `"to clipboard"` | Copies to clipboard only, sends nothing to Keymasq |
| `paste` | *(not spoken)* | Pastes when `[keymasq] insert` is `type` or `clipboard` |
| `translate` | `"translate to {language}"`, `"translate into {language}"` | Translates the text into `{language}` |
| `clean-up` | `"clean up"`, `"fix the grammar"` | Rewrites rambling speech as clear prose |
| `path` | `"path"` | Formats spoken words as a file path (`stream = false`) |
| `address` | `"address"`, `"web address"` | Formats spoken words as a URL (`stream = false`) |

Instructions combine (*"translate to English, guild chat, guten Morgen, send"*),
and a dictation can consist solely of instructions (*"send"* alone presses
Enter without touching the clipboard). `paste` has no spoken phrase because
pasting is already the default.

## Configuration fields

Add or edit tables in `~/.config/voxmasq/instructions.toml` (see
[`examples/instructions.toml`](../examples/instructions.toml) for more starting
points):

| Field | Meaning |
| --- | --- |
| `say` | Up to 16 trigger phrases (case and punctuation ignored, supports `{slot}` placeholders). Omit for `--with` or `always` only. |
| `at` | `"start"` (default) or `"end"`. Prompt instructions are always at `"start"`. |
| `prompt` | Rewrite instruction for the correction model (up to 2000 chars). May reference `{slot}` names from `say`. |
| `before` | Keymasq [type macro controls](https://github.com/nyrda/keymasq/blob/master/docs/macros.md#type-macro-inline-controls) sent before the text (`<enter>`, `<wait:80>`, `<shortcut:ctrl+l>`, `<macro:NAME>`). |
| `after` | Keymasq controls sent after the text. |
| `insert` | Delivery mode for this dictation: `"paste"`, `"type"`, or `"clipboard"`. |
| `paste_shortcut` | Override `[keymasq]` paste shortcut (such as `"ctrl+v"`). |
| `paste_settle_ms` | Override wait after paste before `after` controls (default 150 ms under `[keymasq]`). |
| `down_ms`, `pause_ms` | Override Keymasq key hold and pause duration in ms (default 2 ms). Raise for games that drop fast presses. |
| `always` | `true` applies to every dictation without saying it (default `false`). |
| `stream` | `false` waits until stop to rewrite the full dictation in one turn instead of sentence by sentence (default `true`). |
| `terms` | Named [term lists](vocabulary.md#named-term-lists) merged when this instruction applies via `--with` or `always = true`. |
| `discard` | `true` throws the dictation away completely when said. |

Rules: every table needs at least one action (`before`, `after`, `insert`, paste
settings, `prompt`, `terms`, or `discard`). Table names use letters, digits, `-`, and
`_`. Each phrase belongs to at most one instruction per edge (overlapping
patterns like `"translate to {language}"` and `"translate to English"` collide).
Every `<` in `before`/`after` must be closed with `>` or escaped as `\<`, and
neither field may end with `\`. Dictated text is always pasted or escaped
literally so spoken words cannot inject keystrokes.

## Recipes

Create or edit instructions on the **Instructions** page in `voxmasq gui`, or
add a table to `instructions.toml`.

### Casual chat message

Rewrite dictated text in a natural chat style and send it with Enter:

![Voxmasq instruction editor dialog configured for the chat instruction](images/settings-instruction-editor.png)

```toml
[chat]
say = ["chat", "casual"]
prompt = "Write the text as a casual chat message. Start it with a lowercase letter, unless the first word is a name, leave out the period at the end. Keep question marks. Avoid dashes or commas in short sentences."
after = "<enter>"
```

### Wrap and change at once

Combine a rewrite prompt with keys before and after the text, such as opening a
game's party chat, pasting with Ctrl+V, and sending:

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

Games often ignore Shift+Insert and sample the keyboard once per frame, missing
2 ms presses. Hold keys for at least one frame (16 ms at 60 fps) and wait after
opening chat (110 ms after `/` was reliable in World of Warcraft). You can also
bind an in-game macro such as `/run ChatFrame_OpenChat("/p ")` to an unused key
(`before = "<shortcut:ctrl+f12><wait:50>"`), or trigger a saved Keymasq macro
with `before = "<macro:Guild chat>"`. If a game ignores paste shortcuts
entirely, use `insert = "type"` instead. Lower `paste_settle_ms` until the app
sends an empty line, then raise it slightly.

### Discard a dictation

Drop a dictation before delivery when you misspeak or spot an error in the
overlay:

```toml
# "pull the boss, scratch that" sends nothing
[discard]
say = ["scratch that"]
at = "end"
discard = true
```

Nothing is copied or sent, including keys from `--with` or `always`
instructions, and the overlay shows `Discarded` (`voxmasq cancel` does the same
from a key). A discard table takes only `say`, `at`, and `discard` (no `always`,
and `--with` rejects it). Pick a phrase you will never end a real message with.

## Apply without saying it and manage

- **Per recording or per app:** `voxmasq start --with NAME` (or
  `--with translate:language=English` to fill a slot). Bind in Keymasq profiles
  for per-app defaults. See [per-application choices](keymasq.md#per-application-choices)
  and [choices at start](cli.md#choices-at-start).
- **Dedicated push-to-talk key:** Run `voxmasq instructions key NAME` or click
  **Own key** in the settings app to bind a Keymasq superkey that applies the
  instruction while held. See [own keys](keymasq.md#own-keys-for-instructions).
- **Every dictation:** Set `always = true` in a table (for example under
  `[clean-up]`). Saying its phrase still strips the phrase cleanly.

Manage tables from the CLI (atomic edits that preserve comments and other
tables) or the settings app's **Instructions** page (validates on save, keeps
extra fields like `down_ms`, includes a live **Test** field and **Open File**):

```sh
voxmasq instructions list
voxmasq instructions set new-line --say "new line" --at end --after "<shortcut:shift+enter>"
voxmasq instructions rename new-line newline
voxmasq instructions remove newline
voxmasq instructions restore [NAME]     # add missing shipped tables, or reset one named table
```

See [instruction commands](cli.md#instruction-commands). Deleted shipped tables
stay deleted until restored.

## Behavior and limits

- **One-pass dictation.** Voxmasq checks each reported instruction against
  one configured phrase at the correct edge, in spoken order. In *“Copy,
  copy the config file”* the first *“copy”* chooses clipboard delivery and
  the second stays in the text. A modifier's final slot can contain up to
  three words when the model marks its end with a colon, as in *“Translate
  to Brazilian Portuguese: Olá a todos.”*
- **Order and merging:** `always` runs first, then `--with`, then spoken
  instructions (one both chosen and spoken runs once, where spoken). All
  `before` controls play in order, then text, then all `after` controls. For
  `insert`, `paste_shortcut`, `paste_settle_ms`, `down_ms`, and `pause_ms`, the
  last instruction wins. `clipboard` mode sends no keystrokes at all. No
  trailing space is added when controls are sent.
- **Fallback and prompt safety:** If correction fails, Voxmasq falls back to
  exact case- and punctuation-insensitive edge matching (`{slot}` matches one
  word). If a spoken or `--with` prompt fails, times out, or is rejected,
  Voxmasq copies the draft to the clipboard without sending any keys (`Copied
  uncorrected`). Rewrites must stay within 0.25x to 4x UTF-8 bytes and start
  with the trigger phrase (allowing up to two lead-in words such as `"okay"`).
  Failed `always = true` prompts paste corrected chunks plus uncorrected draft.
- **Caveats:** Spoken prompts only match at the start, text after a start
  phrase keeps the model's casing, and typed text ending in `\` escapes
  Keymasq's `<` in `after`. Every prompt is sent to your correction provider on
  each dictation.
