# Keymasq connection

Voxmasq uses [Keymasq](https://github.com/nyrda/keymasq) to paste or type into
applications, connecting to an existing Keymasq session for tracked playback,
completion events, ordering, cancellation, saved macros (`<macro:NAME>`), and
Unicode typing.

Default session socket: `$XDG_RUNTIME_DIR/keymasq/session.sock`.

```toml
[keymasq]
session_socket = "/path/to/session.sock"
insert = "paste" # "paste", "type", or "clipboard" (with correction on)
paste_shortcut = "shift+insert" # with correction on
paste_settle_ms = 150 # wait after pasting before instruction controls
ordered = true # live typing for append-only backends
down_ms = 2 # key hold duration
pause_ms = 2 # wait after each key
trailing_space = true # append a space after nonempty dictation
```

- **Correction on (default):** nothing is sent while speaking. After stop,
  Voxmasq sends one tracked, ordered request with the final text and any
  [instruction](instructions.md) controls. You can switch windows mid-speech,
  and text lands wherever focus is after stop.
- **Correction off (`[correction] enabled = false`):** text types live while you
  speak.

Ordered requests join Keymasq's shared FIFO, so other work can delay output.
Line breaks and tabs normalize to spaces. Completion confirms Keymasq emitted
events, not that the app consumed them. On disconnect or cancellation, Voxmasq
drops pending output, cancels owned requests, and never retries.

## Push-to-talk

Hold a key, mouse button, or controller button while speaking. Voxmasq manages
two files under `~/.config/keymasq` (or `$XDG_CONFIG_HOME/keymasq`):

- `superkeys/voxmasq.toml`: an `overload` superkey (**Voxmasq**) running
  `voxmasq start` on press (no hold threshold) and `voxmasq stop --wait` on
  release, using the installed `voxmasq` path (or `PATH` under `nix run`).
- `profiles/Voxmasq.toml`: a permanent profile (**Voxmasq**, `priority = -1` so
  your own profiles at `0` win) binding your chosen input across all apps.

The settings app, `voxmasq setup`, and `voxmasq push-to-talk set` capture one
pressed input and write both files:

- **Capture caveat:** combo capture leaves your profiles running, so a mouse
  click may reach the window under the pointer. Combos and scroll wheels are
  rejected.
- **Registered devices only:** add missing devices or inputs in Keymasq first
  (**Add New Device** / **Add Inputs**).
- **User edits preserved:** Voxmasq never overwrites an edited `voxmasq.toml`
  and only replaces `profiles/Voxmasq.toml` while it holds strictly Voxmasq's
  own superkey mappings (including Keymasq UI re-saves).

Run `voxmasq push-to-talk show` to list all bindings. You can also bind
`voxmasq start`, `stop`, `toggle`, or `cancel` directly using the installed
binary path (avoid `nix run` in bindings).

### Per-application choices

Keymasq switches profiles per focused window, so a per-app profile can pass
[start choices](cli.md#choices-at-start). For a game that ignores paste, add
`~/.config/keymasq/superkeys/voxmasq-type.toml`:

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

Bind it in the game's profile and keep **Voxmasq** elsewhere (the same works
for `--terms wow`, `--with clean-up`, or `--with send` in chat apps). Choices lock in at start.

### Own keys for instructions

In the settings app (**Own key**) or via `voxmasq instructions key`, an
instruction gets its own hold-to-dictate superkey `superkeys/voxmasq_NAME.toml`
(**Voxmasq NAME**):

```toml
name = "Voxmasq translate"
mode = "overload"

[[actions.overload_down]]
action = "exec"
cmd = "/home/you/.nix-profile/bin/voxmasq start --with translate:language=German"

[[actions.overload_up]]
action = "exec"
cmd = "/home/you/.nix-profile/bin/voxmasq stop --wait"
```

Prompt slots like `{language}` pass as `NAME:SLOT=VALUE`. Instructions with a
prompt, paste mode, or clipboard mode add `--correction` automatically so the
key works even when correction is globally off. One input maps to one superkey
(reusing push-to-talk moves it). Voxmasq only modifies or deletes superkeys
matching its generated output. Renames update `Voxmasq.toml`, external profile
bindings keep their superkey name on rename and block instruction deletion until
removed, and `--config` elsewhere leaves own keys alone.

## Paste and typing

Applies when correction is on. After stop, Voxmasq copies the final text to both
Wayland clipboard and primary selection via `wl-copy`, then delivers it:

| `insert` mode | Behavior |
| --- | --- |
| `"paste"` (default) | Sends `<shortcut:shift+insert>` (`paste_shortcut`). Fast and preserves all Unicode. |
| `"type"` | Types escaped literal text (no inline macro parsing). Use when apps ignore paste. |
| `"clipboard"` | Copies only, sends nothing to Keymasq (works without Keymasq), overlay shows `Copied`. |

`shift+insert` pastes in most GUI apps and terminals (setting both selections
handles terminals that paste primary on Shift+Insert). Change `paste_shortcut`
to `"ctrl+v"` or `"ctrl+shift+v"` if needed (Keymasq syntax, no angle brackets
or spaces). Your clipboard keeps the text afterward. If Keymasq fails, the
overlay shows `Copied to clipboard` and nothing is retried. Use
`output = "stdout"` or `voxmasq demo` without Keymasq.

[Instructions](instructions.md) wrap text with `before`/`after` controls in the
same request and can override `insert`, `paste_shortcut`, `paste_settle_ms`
(150 ms default wait after paste before `after` controls), `down_ms`, and
`pause_ms`. Clipboard mode sends no controls. Nonempty Keymasq dictation appends
a trailing space unless it ends in whitespace, uses clipboard mode, or includes
instruction controls (`trailing_space = false` disables this).

## Live typing

Applies when correction is off (`[correction] enabled = false` or
`voxmasq demo --no-correction`). Text types as escaped literal keystrokes while
you speak. Clipboard, `insert`, and `paste_shortcut` are unused.

`voxtral-api` follows `ordered`, while revisable backends always use ordered
requests. Voxmasq keeps at most one tracked request in flight and coalesces
incoming text up to 16,384 pending characters. With `output = "stdout"`,
`voxtral-api` streams live while revisable backends print the final transcript
once. Nonempty completed recordings append a trailing space unless disabled.

### Chosen instructions while typing live

`voxmasq start --no-correction --with NAME` applies control-only instructions
while typing live: `before` plays with the first words and `after` once the
final words finish (nothing plays if empty, no trailing space, cancel skips
`after`). Backspace revisions only erase dictated text, assuming the cursor
stayed put. Instructions with a `prompt`, paste mode, or clipboard mode are
rejected.

### Revisable dictation

`qwen-local`, Muse, Inworld, Vercel, and OpenAI revise earlier words mid-speech.
Voxmasq compares each update against the last completed playback, keeps the
common prefix, and sends `<backspace:N>` (split into chunks of at most 100
presses) plus the escaped replacement suffix.

Keep the target input focused with the cursor at the end until playback finishes
(Voxmasq cannot detect cursor movement, focus changes, independent typing, or
autocorrect). Backspace counts Unicode code points, so editors that delete whole
grapheme clusters (combined accents or emoji) may erase a different amount. Both
GUI textboxes and terminal prompts are supported.
