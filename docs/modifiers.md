# Modifiers

Modifiers change the text itself. Say "translate to English" at the start of a
German dictation and the correction model pastes it in English. Where
[spoken instructions](instructions.md) decide what happens around the text,
modifiers decide what the text becomes. Both need the
[correction pass](correction.md), which is on by default.

| Name | Say | Dictated | Pasted |
| --- | --- | --- | --- |
| `translate` | "translate to {language}", "translate into {language}" | translate to English, guten Morgen zusammen, wie geht es euch heute | good morning everyone, how are you today? |
| `clean-up` | "clean up", "fix the grammar" | clean up, so I was, um, thinking that we we could maybe fix the the bug tomorrow, if that's, like, okay | I was thinking that we could maybe fix the bug tomorrow, if that's okay. |
| `path` | "path" | path home daniel dev hyprmasq | /home/daniel/dev/hyprmasq |
| `address` | "address", "web address" | address httpx.com home | https://x.com/home |

These are real results through Codex with GPT-6.1 Sol. Modifiers combine with
instructions, as in "translate to English, guild chat, guten Morgen, send".

## The modifiers folder

Each modifier is a file in the `modifiers` folder next to `config.toml`, by
default `~/.config/voxmasq/modifiers/`. When the folder does not exist,
Voxmasq creates it with the four modifiers above, so you can read how they
work and adapt them. It leaves out any whose name or phrase one of your
instructions already uses, so a working configuration stays valid.

- Edit a file to change its phrases or its rule.
- Delete a file to remove that modifier; it stays deleted.
- Add a file for a modifier of your own.
- Delete the whole folder to get the defaults back.

Saved changes apply to the next dictation without a restart, and a
notification says whether they loaded. An invalid file keeps the previous
modifiers in use. Defaults added in later Voxmasq versions only appear in a
newly created folder.

## Your own modifiers

The file name is the modifier's name. Create
`~/.config/voxmasq/modifiers/formal.toml`:

```toml
say = ["formal", "make it formal"]
prompt = "Rewrite the text in a formal, polite register. Keep the meaning and the language."
```

| Field | Meaning |
| --- | --- |
| `say` | Up to 16 phrases said at the start. Matching ignores case and punctuation. |
| `prompt` | The rule the correction model follows, in plain words, up to 2000 characters. |
| `always` | `true` applies the modifier to every dictation without saying it. Default `false`. |
| `stream` | `false` corrects the whole dictation in one turn after you stop, instead of sentence by sentence while you speak. Default `true`. |

A modifier needs `prompt`. Without phrases or `always = true` it is only
applied when chosen with
[`voxmasq start --with NAME`](cli.md#choices-at-start). A word in braces in a
phrase, such as `{language}`, stands for whatever you say in its place, and
the same word in `prompt` refers to it. Modifiers are said at the start like
instructions, so a modifier cannot share a name or a phrase with one; phrases
that can match the same words, such as "translate to {language}" and
"translate to English", count as shared.

To clean up every dictation, add `always = true` to `clean-up.toml`. Saying
"clean up" then changes nothing, but it is still removed from the text. To
clean up only in some applications, bind `voxmasq start --with clean-up` in
their Keymasq profiles, see
[per-application choices](keymasq.md#per-application-choices). A chosen
modifier applies to that dictation like a spoken one, so the model must
rewrite the text by its rule. Fill a
modifier's slots on the command line, as in
`voxmasq start --with translate:language=English`.

## How modifiers work

- The model recognizes a modifier like a spoken instruction, only where it is
  addressed to Voxmasq, so "Path handling is broken" and "Address the review
  comments first" stay text. It applies the rule, and Voxmasq removes the
  phrase from the text.
- A modifier covers the whole dictation. Finished sentences are still
  corrected while you speak: once the first sentence's reply names a
  modifier, every later sentence is sent with that name, so the model keeps
  applying it.
- With `stream = false`, nothing is corrected while you speak. If the
  modifier was heard in a sentence that was already sent, the whole
  dictation is sent again after you stop. `path` and `address` use this
  because a pause can make the recognizer end a sentence in the middle of a
  path. The wait after stop then grows with the dictation's length.
- While a modifier applies, the model sends back the whole changed text
  instead of a list of small edits. See [safety rails](#safety-rails).

## When a modifier fails

If correction fails, times out, or a reply is rejected, a modifier you said
may have changed only part of the text, or none of it. The same holds when
the model's reply named no modifier but the phrase is found exactly as
configured. Voxmasq then only copies the text to the clipboard and sends
nothing to the application, not even the keys of instructions such as
"send". The overlay says Copied
uncorrected. An `always` modifier that fails is handled like a failed
correction: what was corrected is kept, and the rest is pasted as drafted.

## Safety rails

Without a modifier, the model can only make small exact-match edits, and a
reply that rewrites the text is rejected. While a modifier applies, it may
rewrite the text, so Voxmasq checks less:

- A rewritten text is accepted only while a modifier applies: one that is
  always on, or one the model reported at the start. While a modifier you
  said applies, a reply with only small edits counts as failed, since the
  rule needs the whole text.
- A reported modifier counts only if the rewritten text starts with its
  phrase, after at most two words that lead into it, such as "okay" in
  "Okay, translate to English, …". Those words are removed with the phrase.
  Further into the text, the phrase is text, so a reply that applied it
  anyway is rejected and the dictation is pasted as you said it. A rewrite
  that drops a phrase you said at the start counts as failed.
- It must stay between a quarter and four times the length of what was
  dictated, counted in UTF-8 bytes, so a translation into Chinese passes but
  an emptied text or a long answer does not. An answer of similar length
  gets through.
- The rule only changes text. Keystrokes still come only from instructions,
  and the text is pasted or typed as literal text.

## Limits

- As with instructions, a wrongly recognized modifier is acted on: a
  dictation that starts with "translate to English" as part of the text gets
  translated.
- Text after a start phrase keeps the case the model gave it, so "translate
  to English, guten Morgen" pastes "good morning" with a lowercase g.
- When correction fails and phrases are matched exactly, a word in braces
  matches one word. The model also hears longer values, such as "Brazilian
  Portuguese".
- Modifiers are only recognized at the start, where the model may count a
  word or two such as "okay" as leading into them. At the end, they are text.
- Each modifier's rule goes to the correction engine's provider with every
  dictation.
- The [benchmark](benchmarks.md) does not cover modifiers yet; see
  [validation](validation.md#modifiers-october-21-2026) for the checks so far.
- Modifiers need correction on; with live typing they are typed as text.
