# Vocabulary

Vocabulary rules correct recognized text before the correction pass, or before
Voxmasq types it when correction is off. They work with every backend and the terminal demo. They do not
retrain the speech model. Replacement targets are also given to the
[correction pass](../README.md#correct-the-transcript) as known terms.

Mappings live in `~/.config/voxmasq/vocabulary.toml`, respecting `XDG_CONFIG_HOME`.
With `--config PATH`, the vocabulary file lives beside that configuration file.
A missing vocabulary file means no replacements.

```toml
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

`add` refuses to change an existing mapping to a different target unless you pass
`--force`. These commands work without the daemon. Writes are atomic and preserve
other rules. Files created by the CLI have mode 600.

Hand-editing TOML is supported. Changes apply to the next recording without a
service restart. Each recording uses a fixed snapshot of its rules. Invalid
vocabulary prevents normal dictation until corrected; it is not silently ignored.

## Guided training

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
discards it. For Muse and Inworld, rules are recomputed on each revised
snapshot. With live typing of append-only backends, already typed text is never
edited. Broad or long rules can therefore add visible latency or replace words
you intended literally.

Vocabulary supports up to 512 rules. Sources and targets must be nonempty strings
of at most 200 characters without control characters. Equivalent sources that
differ only in capitalization or whitespace cannot appear twice. A pending match
is bounded to 4096 characters.
