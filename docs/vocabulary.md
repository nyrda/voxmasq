# Vocabulary

`~/.config/voxmasq/vocabulary.toml` (respecting `XDG_CONFIG_HOME`, or placed
beside `--config PATH`) holds two entry types that work with every backend and
`voxmasq demo` without retraining the speech model:

- **Terms (`terms`):** Spelling hints passed to backends that support them and
  to the [correction pass](correction.md). Nothing is rewritten unless a model
  chooses it.
- **Replacements (`[replacements]`):** Exact phrase rewrites applied
  deterministically before correction (or before live typing). Replacement
  targets also act as terms.

Start with `terms`, and add `[replacements]` for stubborn mishearings or when
correction is off.

```toml
terms = ["Hyprland", "PipeWire", "Keymasq"]

[replacements]
"key mask" = "Keymasq"
"vox mask" = "Voxmasq"
```

## Managing entries

Manage entries from the CLI (atomic mode `0600` writes that preserve comments
and layout, works without the daemon) or the settings app's **Vocabulary** page
(term chips, replacement editor, live preview, and **Teach a word**):

```sh
voxmasq vocabulary term add PipeWire
voxmasq vocabulary term remove PipeWire
voxmasq vocabulary add "key mask" "Keymasq"    # pass --force to overwrite an existing target
voxmasq vocabulary list
voxmasq vocabulary test "I configured key mask yesterday."
voxmasq vocabulary remove "key mask"
voxmasq vocabulary teach "Keymasq"             # guided microphone training (requires daemon)
```

Hand-edits apply on the next recording without a restart, and a missing file
means no terms or replacements. Duplicate terms are ignored case-insensitively,
and invalid TOML blocks normal dictation until fixed rather than failing
silently.

## Guided training

`voxmasq vocabulary teach "Keymasq"` (or **Teach a word** in the settings app)
reserves the running daemon (normal recording and config report busy, while
status and shutdown stay available) and records three repetitions plus one
natural sentence using your active backend and mic:

1. Mark misheard word spans (word numbers, ranges like `3-4`, or `a` in the
   CLI, or tap words in the GUI). Surrounding punctuation stays outside the
   mapping while internal apostrophes and hyphens stay in.
2. Review deduplicated variants (short or common matches are flagged) and test
   them on a fresh sentence before saving.

`Ctrl+C` or closing the dialog exits without saving and releases the daemon.
Training bypasses existing mappings during capture, skips variants already
mapped to another target, never sends text to Keymasq, and never saves audio or
transcripts (hosted backends still receive audio).

## Matching and limits

- **Rules:** Case- and whitespace-insensitive matching, exact target spelling,
  word-boundary aware, longest match wins, non-cascading, no fuzzy matching.
- **Streaming:** Potential prefixes buffer until they match or diverge (flushed
  at stop, discarded on cancel). Revisable backends (`qwen-local`, Muse,
  Inworld, Vercel, OpenAI) recompute rules on each snapshot, while append-only
  live typing never edits already-typed text.
- **Limits:** Up to **512 replacements** (sources and targets 1–200 chars,
  sources unique ignoring case and whitespace) and **256 terms** (1–100 chars),
  no control characters, 4096-character pending match buffer.

## Recognition hints

Every term and replacement target is passed as a hint on backends that support
them (`muse-api` and `vercel-api` take no hints):

| Backend | Mechanism | Limits and filtering |
| --- | --- | --- |
| `qwen-local` | Local spelling hints | All entries, kept entirely on your machine |
| `voxtral-api` | `context_bias` | Any characters, no hard count limit (long lists dilute bias, keep focused) |
| `inworld-api` | Key terms (`prompts`) | Max **100** hints (terms sent before replacement targets). Only letters, digits, spaces, and `. , ' ( ) : ! ? -` plus semicolons. Unsupported chars (like `&`, `_`) and overflow past 100 are skipped and logged once |
| `openai-api` | Keywords | No documented count limit. Hints containing `<` or `>` are skipped and logged once because OpenAI rejects the session for them |
