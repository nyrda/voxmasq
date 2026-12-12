# Vocabulary

Teach Voxmasq project names, technical terms, and stubborn mishearings without
retraining any speech model. Everything works across every backend and
`voxmasq demo` using two entry types:

- **Term lists:** Named plain-text lists of spelling hints stored in
  `~/.config/voxmasq/terms/<name>.txt` and passed to backends that support them
  and to the [correction pass](correction.md). Nothing is rewritten unless a
  model chooses it.
- **Replacements:** Exact phrase rewrites in `vocabulary.toml` applied
  deterministically before correction (or before live typing). Replacement
  targets also act as terms.

Start with term lists, and add replacements for phrases the recognizer
consistently gets wrong or when correction is off.

Open the **Vocabulary** page in `voxmasq gui` to switch or create term lists,
ask your correction engine to **Suggest…** terms for a domain, edit term chips,
manage replacements, test rewrites live, or run **Teach a word**:

![Voxmasq settings app Vocabulary page showing named term lists, Suggest, term chips, and replacements](images/settings-vocabulary.png)

## Named term lists

Term lists live as plain UTF-8 files under `~/.config/voxmasq/terms/` (beside
`vocabulary.toml`), one term per line. Blank lines and `#` comments are ignored
and preserved on edits:

```text
# ~/.config/voxmasq/terms/wow.txt
WeakAuras
Mythic+
Raider.IO
Orgrimmar
```

The default list is included in every dictation. Set `default = "NAME"` in
`vocabulary.toml` (or run `voxmasq vocabulary terms default NAME`) to pick it.
Without an explicit setting, `default.txt` is used when present, otherwise the
first list alphabetically.

Add extra lists on demand per recording or per application with repeatable
`--terms NAME` on `voxmasq start`, `toggle`, `correct`, or `demo`, or attach
them to an instruction with `terms = ["wow"]` in
[`instructions.toml`](instructions.md):

```sh
voxmasq start --terms wow
voxmasq start --terms dev --terms nix
```

Requested lists merge on top of the default list and deduplicate
case-insensitively. Explicitly requested lists come first, followed by
instruction-attached lists, then the default list, and finally replacement
targets, so capped backends such as `inworld-api` prioritize domain terms.

## Suggesting terms with the correction engine

Instead of typing a domain list by hand, ask the configured
[correction engine](correction.md) (`pi`, `claude`, or `codex`) to populate a
list for a game, codebase, or workflow:

```sh
voxmasq vocabulary suggest --list wow "World of Warcraft Mythic+, raids, and addons"
voxmasq vocabulary suggest --list dev --yes "NixOS, Hyprland, Rust, and T3 Code"
```

The model is prompted for proper nouns, jargon, abbreviations, and spellings
speech recognizers commonly mishear, skipping terms already in the target list.
Without `--yes`, the CLI lets you pick which suggested terms to keep (and in
`voxmasq gui`, **Suggest…** lets you remove unwanted chips before adding them).
The request runs in a separate session so it never disturbs dictation prompt
caching.

## Teach a word

Click **Teach…** on the **Vocabulary** page (or run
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

## CLI and files

Every vocabulary action also has a CLI command (atomic mode `0600` writes that
preserve comments and work without the daemon):

```sh
voxmasq vocabulary list
voxmasq vocabulary list --list wow
voxmasq vocabulary terms create wow
voxmasq vocabulary terms rename wow warcraft
voxmasq vocabulary terms default dev
voxmasq vocabulary terms delete warcraft
voxmasq vocabulary term add --list dev PipeWire Hyprland
voxmasq vocabulary term remove --list dev PipeWire
voxmasq vocabulary suggest --list wow "World of Warcraft Mythic+ and addons"
voxmasq vocabulary add "key mask" "Keymasq"    # pass --force to overwrite an existing target
voxmasq vocabulary test "I configured key mask yesterday."
voxmasq vocabulary remove "key mask"
voxmasq vocabulary teach "Keymasq"
```

Replacements and the optional `default` list name live in
`~/.config/voxmasq/vocabulary.toml` (respecting `XDG_CONFIG_HOME`, or beside
`--config PATH`), and term lists live in `terms/<name>.txt` beside it. Both
hot-reload on the next dictation without a restart:

```toml
default = "dev"

[replacements]
"key mask" = "Keymasq"
"vox mask" = "Voxmasq"
```

Duplicate terms are ignored case-insensitively, missing files mean no entries,
and invalid files block dictation until fixed rather than failing silently.

## Matching and limits

- **Rules:** Case- and whitespace-insensitive matching, exact target spelling,
  word-boundary aware, longest match wins, non-cascading, no fuzzy matching.
- **Streaming:** Potential prefixes buffer until they match or diverge (flushed
  at stop, discarded on cancel). Revisable backends (`qwen-local`, Muse,
  Inworld, Vercel, OpenAI, Gemini) recompute rules on each snapshot, while append-only
  live typing never edits already-typed text.
- **Limits:** Up to **512 replacements** (sources and targets 1–200 chars,
  sources unique ignoring case and whitespace), up to **64 term lists** (names
  1–32 chars of letters, digits, `-`, and `_`), and up to **256 terms per list**
  (1–100 chars, no control characters or leading `#`), with a 4096-character
  pending match buffer.

## Recognition hints

Every resolved term and replacement target is passed as a hint on backends that
support them (`muse-api` takes no hints, and `vercel-api` only with Google's models):

| Backend | Mechanism | Limits and filtering |
| --- | --- | --- |
| `qwen-local` | Local spelling hints | All entries, kept entirely on your machine |
| `voxtral-api` | `context_bias` | Any characters, no hard count limit (long lists dilute bias, keep focused) |
| `inworld-api` | Key terms (`prompts`) | Max **100** hints (requested lists, then default list, then replacement targets). Only letters, digits, spaces, and `. , ' ( ) : ! ? -` plus semicolons. Unsupported chars (like `&`, `_`) and overflow past 100 are skipped and logged once |
| `openai-api` | Keywords | No documented count limit. Hints containing `<` or `>` are skipped and logged once because OpenAI rejects the session for them |
| `gemini-api` | Custom vocabulary (`customVocabulary`) | Max **1000** hints. Overflow past 1000 is skipped and logged once because Google rejects the session for more |
| `vercel-api` | Custom vocabulary (`providerOptions.google.customVocabulary`), Google's models only | Same as `gemini-api`. Other models get no hints |
| [`openai-responses`](backends.md#openai-responses) and [`openai-codex`](backends.md#openai-codex) | Spelling hints in the dictation prompt | Duplicate hints are removed. Hints count toward usage even with correction off. |
