# Vocabulary

Teach Voxmasq project names, technical terms, and stubborn mishearings without
retraining any speech model. Everything works across every backend and
`voxmasq demo` using two entry types:

- **Terms:** Spelling hints passed to backends that support them and to the
  [correction pass](correction.md). Nothing is rewritten unless a model chooses
  it.
- **Replacements:** Exact phrase rewrites applied deterministically before
  correction (or before live typing). Replacement targets also act as terms.

Start with terms, and add replacements for phrases the recognizer consistently
gets wrong or when correction is off.

Open the **Vocabulary** page in `voxmasq gui` to add term chips, manage
replacements, test rewrites live, or run **Teach a word**:

![Voxmasq settings app Vocabulary page showing term chips, replacements, and Teach a word](images/settings-vocabulary.png)

## Teach a word

Click **Teach...** on the **Vocabulary** page (or run
`voxmasq vocabulary teach "Keymasq"`) to discover how your active backend and
microphone mishear a word. Guided training reserves the running daemon and
records three repetitions plus one natural sentence:

1. Tap the misheard words (or enter word numbers, ranges like `3-4`, or `a` in
   the CLI). Surrounding punctuation stays outside the mapping while internal
   apostrophes and hyphens stay in.
2. Review the suggested replacements (short or common matches are flagged) and
   test them on a fresh sentence before saving.

Closing the dialog or pressing `Ctrl+C` exits without saving and releases the
daemon. Training bypasses existing mappings during capture, skips variants
already mapped to another target, never sends text to Keymasq, and never saves
audio or transcripts (hosted backends still receive audio).

## CLI and `vocabulary.toml`

Every vocabulary action also has a CLI command (atomic mode `0600` writes that
preserve comments and work without the daemon):

```sh
voxmasq vocabulary term add PipeWire
voxmasq vocabulary term remove PipeWire
voxmasq vocabulary add "key mask" "Keymasq"    # pass --force to overwrite an existing target
voxmasq vocabulary list
voxmasq vocabulary test "I configured key mask yesterday."
voxmasq vocabulary remove "key mask"
voxmasq vocabulary teach "Keymasq"
```

Entries live in `~/.config/voxmasq/vocabulary.toml` (respecting
`XDG_CONFIG_HOME`, or beside `--config PATH`) and hot-reload on the next
dictation without a restart:

```toml
terms = ["Hyprland", "PipeWire", "Keymasq"]

[replacements]
"key mask" = "Keymasq"
"vox mask" = "Voxmasq"
```

Duplicate terms are ignored case-insensitively, a missing file means no entries,
and invalid TOML blocks dictation until fixed rather than failing silently.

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
