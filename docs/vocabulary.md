# Vocabulary

The vocabulary holds two kinds of entries. Both work with every backend and the
terminal demo, and neither retrains the speech model.

- **Terms** are names and words you often say, spelled the way you want them.
  They are hints: `qwen-local`, `voxtral-api`, `inworld-api`, and
  `openai-api` bias recognition toward them,
  and the [correction pass](correction.md) uses them to
  fix mangled names. Nothing is rewritten unless the model decides so.
- **Replacements** always rewrite a recognized phrase to its target, before
  the correction pass, or before Voxmasq types it when correction is off.
  Their targets count as terms too.

Start with terms. Add a replacement for a mishearing that still slips through,
or when correction is off.

The vocabulary lives in `~/.config/voxmasq/vocabulary.toml`, respecting
`XDG_CONFIG_HOME`. With `--config PATH`, the vocabulary file lives beside that
configuration file. A missing vocabulary file means no terms and no
replacements.

```toml
terms = ["Hyprland", "PipeWire", "Keymasq"]

[replacements]
"key mask" = "Keymasq"
"vox mask" = "Voxmasq"
```

## Direct mappings

```sh
voxmasq vocabulary add "key mask" "Keymasq"
voxmasq vocabulary list
voxmasq vocabulary test "I configured key mask yesterday."
voxmasq vocabulary remove "key mask"
```

```sh
voxmasq vocabulary term add PipeWire
voxmasq vocabulary term remove PipeWire
```

`add` refuses to change an existing mapping to a different target unless you pass
`--force`. A term already in the list, in any case, is not added twice. These
commands work without the daemon. Writes are atomic and preserve other rules,
the terms, and your comments and layout. Files created by the CLI have mode
600. `list` shows the terms too.

The settings app's Vocabulary page shows the terms as chips you remove with
their ✕, the replacements as heard → written, a field that previews the
replacements on a sentence, as `test` does, and **Teach a word**, the guided
training below in a dialog. It writes the file as the commands do.

Hand-editing TOML is supported. Changes apply to the next recording without a
service restart. Each recording uses a fixed snapshot of its rules. Invalid
vocabulary prevents normal dictation until corrected; it is not silently ignored.

## Guided training

In the settings app, **Teach a word** records each take with a Record and Stop
button, and you tap the misheard words instead of typing their numbers. A
repetition starts with all its words marked, a sentence with none. The dialog
then lists the replacements found, to keep or leave out, and saves the ones
kept. Closing it ends the training session.

Start the daemon, then run:

```sh
voxmasq vocabulary teach "Keymasq"
```

The trainer uses the daemon's selected backend and microphone. It reserves the
daemon until you finish or exit. Ordinary recording and configuration commands
report busy during training; status and service shutdown remain available.

1. Say the phrase three times. Enter starts each take; once Listening appears,
   Enter stops it. Each take can be skipped or recorded again.
2. Review the raw recognition and numbered words. Mark the incorrect span with
   a word number, a range such as `3-4`, or `a` for the whole phrase.
3. Use the phrase in a natural sentence and mark its incorrect words. Preview
   the exact source/target mapping and corrected sentence before accepting the
   selection. Surrounding Unicode punctuation and whitespace stay outside the
   mapping and remain in the sentence. For example, `Key Musk.` teaches
   `"Key Musk" = "Keymasq"` and previews `Keymasq.`. Internal apostrophes and
   hyphens remain part of the phrase. Use `vocabulary add` when punctuation at
   the edge belongs to the name itself.
4. Review the deduplicated variants and their example sentences. Keep all rules,
   choose specific rule numbers, or discard them. Short/common matches are flagged
   because they may also occur in unrelated speech.
5. Try a fresh sentence and compare raw and corrected text. Repeat the trial if
   desired, then save at the final `[Y/n]` prompt. Enter saves the selected rules;
   `n` discards them. Unrecognized answers repeat the prompt.

Ctrl+C or end-of-input exits without saving new rules. Closing the terminal
cancels an active training recording and releases the reservation. Training never
sends text to Keymasq or stores audio or example transcripts. Only confirmed
source/target mappings are saved. Training on a hosted backend sends audio to
the configured provider and uses that account just like dictation.

Existing mappings are bypassed during training capture. A variant already mapped
to a different target is excluded; change it explicitly with `add --force`.

## Matching and streaming

Matching ignores capitalization and repeated whitespace; output uses the target's
exact spelling. Matches respect word boundaries, prefer the longest matching
phrase, and do not cascade into other rules. There is no fuzzy matching.

Potential phrase prefixes are held until they match or diverge. A complete word
may wait for the next character to establish its boundary, so the overlay and
live typing can show it slightly later. Stop flushes pending text; cancel
discards it. For `qwen-local`, Muse, Inworld, Vercel, and OpenAI, rules are recomputed on each revised
snapshot. With live typing of append-only backends, already typed text is never
edited. Broad or long rules can therefore add visible latency or replace words
you intended literally.

Vocabulary supports up to 512 rules and 256 terms. Sources and targets must be
nonempty strings of at most 200 characters, and terms of at most 100, without
control characters. Equivalent sources that
differ only in capitalization or whitespace cannot appear twice. A pending match
is bounded to 4096 characters.

## Recognition hints

`qwen-local` receives every term and replacement target as a spelling hint,
entirely on your machine. `voxtral-api` sends every one to Mistral as context
bias, `inworld-api` sends them to Inworld, and `openai-api` sends them to
OpenAI as keywords, with each recording.

Mistral accepts any characters and sets no count limit, but a long list
biases each term less.

Inworld accepts at most 100 hints, made of letters, digits, spaces, and
`. , ' ( ) : ! ? ; -`. Voxmasq sends terms before replacement targets, skips
hints with other characters, such as `&` or `_`, and drops hints beyond the
first 100. The daemon log notes each skipped list or dropped count once.
Inworld notes that a short list biases each term more strongly.

OpenAI sets no documented count limit, but rejects the whole session for a
keyword containing `<` or `>`. Voxmasq skips those hints and notes them once
in the daemon log.
