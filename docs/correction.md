# The correction pass

Speech recognizers get the sound right and the words wrong. They write "pie
test" for `pytest`, "Nixx OS" for NixOS, and "agents MD" for `AGENTS.md`. Any
dictation full of names, commands, or technical terms has a few of these, and
fixing them by hand takes longer than typing would have.

While you speak and after you stop, Voxmasq sends the draft to a language
model that fixes exactly those mistakes and nothing else. In the [benchmark](benchmarks.md), it
cut the word error rate of every active backend to 1.5 to 3.0%, raised the share of
dictations that came out fully right from 62% to 84 to 89% on the five-backend
comparison set (and from 67% to 88 to 89% across all six active backends), and
with the S-tier models acted on 98 to 100% of spoken instructions correctly. It
takes a median 0.8 to 1.2 seconds after you stop with the recommended models.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/correction-backends-dark.svg">
  <img alt="Word error rate by backend with GPT-6.1 Terra correction. Uncorrected drafts: qwen-local 6.1%, vercel-api with MAI-Transcribe-2 5.5%, openai-api with GPT Live Transcribe 5.6%, inworld-api with hints 6.2%, voxtral-api with Realtime 3 6.4%, muse-api 10.1%. After correction: 2.0%, 2.0%, 2.6%, 1.5%, 2.8%, and 3.0%." src="images/correction-backends-light.svg">
</picture>

## What it fixes

Real drafts from the benchmark and what Voxmasq pasted:

| Draft | Pasted |
| --- | --- |
| Bump the version to zero dot two dot zero in PipeProject dot toml and add a changelog entry. | Bump the version to 0.2.0 in pyproject.toml and add a changelog entry. |
| Rhetapite is the Stubs WL copy and checks the clipboard gets the same text as the paste. | Write a pytest that stubs wl-copy and checks the clipboard gets the same text as the paste. |
| Can you make open code use the same agents MD as codex? | Can you make OpenCode use the same AGENTS.md as Codex? |
| The RX7900 XT uses RAD-V, so check that the Vulcan loader finds the right ICD. | The RX 7900 XT uses RADV, so check that the Vulkan loader finds the right ICD. |
| Stell die Korrektur in Vox Mask auf Cloud Code um und teste es mit dem Mikrofon. | Stell die Korrektur in Voxmasq auf Claude Code um und teste es mit dem Mikrofon. |
| I en guildchat guildchat, anyone up for a raid tonight? Send. | Runs the Guild chat macro, pastes "anyone up for a raid tonight?", and presses Enter |

It corrects:

- Misheard words, names, and technical terms, guided by your
  [vocabulary](vocabulary.md) and a built-in list of common developer terms.
- Spoken paths and commands, so "docs slash architecture dot md" becomes
  `docs/architecture.md`.
- Wrong word boundaries, and punctuation or capitalization that is clearly
  wrong.
- [Instructions](instructions.md) such as "send" at the end. The model
  decides whether "send" was meant for Voxmasq or is part of the text, so
  "Send it to Anna." stays text.

It leaves alone what the draft got right. It does not rephrase, polish
grammar, summarize, translate, or answer the dictation, unless an
[instruction with a prompt](instructions.md#change-the-text) applies, such as
"translate to English" or "clean up" said at the start.

## Choose a model

The pass runs through a command-line agent you install and log into yourself:
[pi](https://github.com/badlogic/pi-mono),
[Claude Code](https://docs.anthropic.com/en/docs/claude-code), or
[Codex](https://developers.openai.com/codex/cli). Use the access you
already have. For dictation, reliability alone is not enough because the
correction pass runs right after you stop speaking. The S-tier models are both
fast and reliable, within noise of each other on accuracy, so access, speed,
and price decide.

The default is **GPT-6.1 Terra** (`openai-codex/gpt-6.1-terra` through pi or
`gpt-6.1-terra` through Codex) on OpenAI's Fast tier. On the 455-draft
benchmark it scored 88% fully right (2.4% WER) with a 1.0-second median wait.
**GPT-6.2 Sol** scored slightly higher (89%, 2.2% WER) at 1.2 seconds.
**Sonnet 5.5** through Claude Code is just as accurate (87%) and ran in 0.8
seconds side by side. For API users without a subscription, the open-weight
**DeepSeek V4.1 Flash** reaches 84 to 86% in 0.8 to 0.9 seconds for $0.15 to
$0.26 per 1,000 dictations on OpenRouter, and also has EU-only hosting on
TensorX.

| You have | Engine | Model | Fully right | Median wait | Per 1,000 dictations |
| --- | --- | --- | --- | --- | --- |
| A ChatGPT subscription | `pi` (default) or `codex` | `openai-codex/gpt-6.1-terra` | 88% | 1.0 s | In your plan |
| A ChatGPT subscription | `pi` or `codex` | `openai-codex/gpt-6.2-sol` | 89% | 1.2 s | In your plan |
| A Claude subscription | `claude` | `claude-sonnet-5-5` | 87% | 0.8 s | In your plan |
| An OpenRouter API key | `pi` | `openrouter/deepseek/deepseek-v4.1-flash` | 84 to 86% | 0.8 to 0.9 s | $0.15 to $0.26 |
| A TensorX API key (EU) | `pi` | `tensorx/deepseek/deepseek-v4.1-flash-1017` | 84% † | 0.9 s | $0.82 |
| An Anthropic API key | `pi` | `anthropic/claude-sonnet-5-5` | 85% | 1.0 to 1.6 s | $1.24 |

Subscriptions bill no tokens, and corrections count toward your plan's usage
limits. Median waits for the top five rows come from one synchronized
side-by-side cohort on November 29 (30 drafts each, zero errors). API prices
are what the provider reported with a warm prompt cache. See
[benchmarks](benchmarks.md#speed-and-price) for the full latency percentiles
and historical October runs.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/correction-models-dark.svg">
  <img alt="Recommended correction models compared. Share of dictations fully right on 455 drafts, then median seconds after stop on November 29: GPT-6.2 Sol through ChatGPT subscription 89%, 1.2 s; GPT-6.1 Terra through ChatGPT subscription 88%, 1.0 s; Sonnet 5.5 through Claude subscription 87%, 0.8 s; DeepSeek V4.1 Flash through OpenRouter CoreWeave 86%, 0.9 s; DeepSeek V4.1 Flash through OpenRouter Together 84%, 0.8 s; no correction 62%." src="images/correction-models-light.svg">
</picture>

### Tiers

Every model that was benchmarked, ranked by accuracy, spoken instructions,
reliability, and speed. Models marked † were measured on October 5 to 8, or
on October 18 to 20, with the previous prompt, on six backends' drafts. The
current prompt scored up to 3 points lower on the models tested with both,
within noise.

| Tier | Model | Fully right | Why |
| --- | --- | --- | --- |
| **S** | GPT-6.1 Terra | 88% | Default. Fast (1.0 s median on Fast tier), 88% on the 455-draft set (2.4% WER) and 88% across all six active backends, zero errors |
| **S** | GPT-6.2 Sol | 89% | Highest accuracy measured (89% fully right, 2.2% WER), 1.2 s median on Fast tier, tighter tail than GPT-6.1 Sol |
| **S** | Sonnet 5.5 | 85 to 87% | As accurate as Opus and much faster (0.8 s median through Claude Code on November 29, 1.0 s through the Anthropic API in October) |
| **S** | DeepSeek V4.1 Flash | 84 to 86% | Open-weight surprise: fastest and cheapest API option ($0.15 to $0.26 per 1,000 dictations on CoreWeave or Together), and available on EU-only TensorX ($0.82 per 1,000, higher 90th-percentile tail because TensorX runs `high` reasoning only) |
| **A** | Opus 5.5 | 86 to 87% | Very reliable and accurate, slower and pricier than Sonnet 5.5 |
| **A** | Grok 4.5 | 85% | Accurate, at 2.1 s median, for xAI subscribers |
| **A** | Gemini 3.8 Flash | 87% | Tested on `qwen-local` drafts only (1.7 s median). Through Vercel nothing was cached, which made it $2.64 per 1,000 dictations |
| **A** | Gemini 4 Neon | 90% (on `qwen-local`) | S-tier accuracy (1.8% WER, 100% instructions on `qwen-local`), too slow and expensive for dictation (3.1 s median, 5.0 s p90, $12.60 to $13.00 per 1,000 because it always reasons and misses Gemini's 2,048-token cache minimum) |
| **B** | GPT-6 Luna, medium | 82% | Clearly behind. The slowest through pi at 3.6 s, and through Codex 4 of 274 corrections timed out. At low reasoning, 77% † |
| **B** | Grok 4.7 | 85% | Accurate, with 27 timeouts when corrections ran at once and a slow tail |
| **B** | Muse Spark 1.3 † | 84% | Accurate enough, with a slow tail where a tenth of corrections took over 7 s |
| **B** | Beam † | 81% | Free on OpenCode Go for now and fast, 1.0 s, and never acted on an unsaid instruction or broke a right draft, though it leaves more mistakes in and the free tier rate-limits |
| **C** | DeepSeek V4 Pro † | 84% | 27 errors and timeouts, with a tenth taking over 14 s |
| **C** | MiMo V2.6 Pro † | 82% | 20 errors and timeouts, 5 s median |
| **C** | GLM 5.3 † | 81% | Broke 8 drafts that were right, and acted on 6 instructions nobody said |
| **C** | GLM 5.3 Flash † | 81% | Broke 5 drafts that were right, 10 errors |
| **D** | Haiku 5.5 | 77% | Acted on 10 instructions nobody said, and more reasoning did not help |
| **D** | Mistral Large 4 † | 77% | Acted on 12 instructions nobody said |
| **D** | MiniMax M3.1 Flash † | 74 to 77% | Broke 12 to 13 drafts that were right and missed a quarter of the instructions |
| **D** | Step 5 Preview † | 77% | 95 errors and timeouts |

An instruction acted on but never said runs its action anyway: a false "send"
presses Enter. That is why Haiku 5.5 and Mistral Large 4 rank D despite their
speed. More reasoning than `low` did not help any model except GPT-6 Luna.

See [benchmarks](benchmarks.md) for every number and how they were measured.

## Set it up

Install the engine, log in, and check it with `voxmasq correct`, which runs
one correction outside a recording:

```sh
voxmasq correct "open the read me and run pie test on the pipe wire module"
```

It prints the corrected text, and a JSON report with timings on stderr.
`voxmasq correction set` selects an engine and model and applies them to the
running service, and `voxmasq correction show` prints what is in use. The
service must find the engine on its `PATH`. If it does not, give it the path
with `voxmasq correction set --command /absolute/path/to/pi`.

`voxmasq correction models` lists the models the engine offers, and the
settings app's model picker shows the same list with search. Each list comes
from the engine itself, so it follows its updates and your login:

- Codex reports the models your plan offers, with their names and service
  tiers. The Speed setting offers only the tiers the model has.
- pi lists the models of every provider it can use: one you logged into or
  saved a key for in pi, one whose API key is in the environment, or one in
  `~/.pi/agent/models.json`. The picker groups them by provider.
- Claude Code reports the models your account may use when it starts, without
  asking a model. Its aliases, such as `sonnet`, always mean the newest model of
  a family. The model each one means now, such as `claude-sonnet-5-5`, keeps
  that version.

A model ID typed by hand works with every engine, also one that no list has,
and a configured model stays selected when its engine cannot list. Add a
search term to narrow the list, and `--engine` for another engine than the
configured one:

```sh
voxmasq correction models terra
voxmasq correction models --engine claude
```

In the settings app, **Check Correction** corrects a short sentence with the
chosen engine and model, as `voxmasq correction check` does, and says how long
it took. When it fails, it shows the engine's error and what to do, such as
logging in to the engine.

### ChatGPT subscription, the default

Install pi, run `pi`, and log in with the `openai-codex` provider. Nothing
else is needed. The default configuration is:

```toml
[correction]
engine = "pi"
model = "openai-codex/gpt-6.1-terra"
reasoning = "low"
speed = "fast" # the priority service tier, for OpenAI models only
```

### ChatGPT subscription through Codex

Install the Codex CLI, run `codex login`, and select it:

```sh
voxmasq correction set --engine codex
# Ultrafast on plans that offer it, with a model that has it, or standard
voxmasq correction set --model gpt-6.1-sol --speed ultrafast
```

The service runs `codex app-server` itself and keeps it running between
recordings, so a recording only opens a thread on it. It runs with its own
Codex home in Voxmasq's runtime directory that links only your login, so your
Codex configuration, hooks, MCP servers, plugins, skills, and `AGENTS.md`
files are not used, and agent tools are turned off. If your login is not in
`~/.codex/auth.json`, for example in the system keyring, it uses your own
Codex home with those features turned off instead, but Codex still applies
your global `AGENTS.md` there. Correction threads are ephemeral, so they do
not appear in your Codex history.

`speed` picks the service tier. Fast, the default, generates up to twice as fast and
counts 2.5 times the standard rate against your plan's included usage.
Ultrafast is faster still and counts 8 times; OpenAI offers it on ChatGPT Pro
$500 and eligible Enterprise and Edu plans, for GPT-6.1 Sol and GPT-6 Astra.
For GPT-6.1 Terra, the default, Codex lists only Fast, at 1.5 times the
speed. Codex silently runs a tier your plan lacks at standard speed, so
Voxmasq asks it which tiers the model offers and falls back from Ultrafast to
Fast. The
service log notes the fallback, and `voxmasq correct` reports the tier used as
`correction_tier`. Ultrafast was not measured through a subscription; see the
OpenAI API below for its speed.

### OpenAI API, Ultrafast

Ultrafast is open to every OpenAI API account for GPT-6.1 Sol and GPT-6 Astra.
Log into pi with your OpenAI API key, then:

```sh
voxmasq correction set --engine pi --model openai/gpt-6.1-sol --speed ultrafast
```

On ten drafts it took a median 0.92 seconds after stop, against 1.21 on Fast;
see [validation](validation.md#pi-ultrafast-on-the-openai-api-october-21-2026).
API requests are billed per token, and Ultrafast costs more than Fast. pi
requests Ultrafast only from GPT-6.1 Sol and GPT-6 Astra, since the API rejects
it for other models, and Fast from other OpenAI models. The same setting works
with pi's `openai-codex` provider on plans that offer Ultrafast.

### Claude subscription

Install Claude Code, run `claude`, and log in. Then select it. Its default
model, Sonnet 5.5, is as accurate as Opus and faster:

```sh
voxmasq correction set --engine claude
```

### OpenRouter, DeepSeek V4.1 Flash

The fastest and cheapest choice. DeepSeek is an open-weight model that many
providers serve, at different speeds and with different data policies. Pin it
to fast providers with zero data retention (ZDR) in `~/.pi/agent/models.json`:

```json
{
  "providers": {
    "openrouter": {
      "modelOverrides": {
        "deepseek/deepseek-v4.1-flash": {
          "compat": {
            "openRouterRouting": {
              "order": ["together", "coreweave", "parasail", "digitalocean"],
              "only": ["together", "coreweave", "parasail", "digitalocean"],
              "allow_fallbacks": true,
              "zdr": true,
              "data_collection": "deny"
            }
          }
        }
      }
    }
  }
}
```

OpenRouter tries Together first and falls back only within that list. Also turn
on **ZDR endpoints only** in your OpenRouter privacy settings: if pi ever stops
applying the routing, OpenRouter would route freely. Log into pi with your
OpenRouter key, or set `OPENROUTER_API_KEY` in the service's environment, then:

```sh
voxmasq correction set --engine pi --model openrouter/deepseek/deepseek-v4.1-flash
```

### Anthropic API

Log into pi with your Anthropic API key, then run
`voxmasq correction set --engine pi --model anthropic/claude-sonnet-5-5`.
`speed` only affects OpenAI models, so it can stay.

## Speed

Recognition adds little: the speech backends
[transcribe while you speak](benchmarks.md#transcribing-while-you-speak), so
the draft is done a fraction of a second after stop with `qwen-local`,
Muse, and Vercel; `voxtral-api` and `inworld-api` took a median 1.8 to 2.1
and 2.3 seconds to finalize theirs. The engine starts with the recording,
together with a short warm-up request.
Process startup, login, and the connection happen while you speak, so they
only add to the wait for dictations shorter than that startup, about 1 to 3
seconds. Codex's app server starts with the service instead, which saves
about a second of that startup.

Correction also runs while you speak, with every backend. Once the draft up
to a sentence end has stood unchanged for 2.5 seconds of audio, the finished
sentences are sent whenever no correction is running, and at stop only the
rest follows, so long dictations wait about as long as short ones. If the
recognizer later changes text that was already sent, that part is corrected
again. The median times above were measured with one correction of the whole
draft; see [validation](validation.md#correction-while-speaking-october-13-2026)
for how chunks compare.

If the model fails, or takes longer than `timeout_seconds` (20 by default),
Voxmasq keeps the chunks already corrected, pastes the rest as drafted, and
the overlay says Pasted uncorrected.

## Cost and caching

Each dictation makes a warm-up request and one correction request per chunk
of finished sentences.
Most of each request is a fixed prompt of about 1,100 tokens, with rules, common
developer terms, and examples, that providers cache for a few minutes. Your
vocabulary and instructions come after it, so editing them keeps the cache.
Dictations a few minutes apart therefore cost much less than the first one
after a pause: with GPT-6.1 Sol at API prices, about $0.0015 against $0.0042.

## Safety rails

The model does not send back a new text. It replies with a patch, a list of
`old -> new` edits, and Voxmasq applies an edit only when its old text occurs
exactly once in the chunk. Other edits are skipped. A reply that would shrink
the chunk below half its length or grow it past 1.6 times is rejected, and
that chunk is pasted as drafted. These rails stop a model that answers or
summarizes your dictation; they cannot stop an edit that replaces a sentence
with different text of similar length. In the benchmark, GPT-6.1 Sol, Sonnet 5.5, and Opus 5.5
never broke a dictation that the recognizer already had right; DeepSeek broke
one of 455.

While an [instruction's prompt](instructions.md#safety-rails) applies, the
model sends the whole changed text instead of a patch. Voxmasq accepts that
only then, and only between a quarter and four times the length of the draft
in UTF-8 bytes. If a prompt you said did not reach all of the text, the text
is only copied to the clipboard.

The model only chooses among the instructions you configured. Their
keystrokes come from your configuration, and the dictated text is pasted or
typed as literal text, so dictated words cannot inject other keystrokes or
macros. A misheard instruction still runs, though: if the model wrongly finds
"send", Enter is pressed. The benchmark counts these as invented instructions.

## Privacy

The pass sends the draft text, your vocabulary terms and replacement targets,
and the phrases and prompts of your instructions
to the engine's provider, through your own login. It
sends no audio. This happens with every backend, including the local ones; to
keep transcripts on your machine, turn correction off. The provider's terms
and data retention apply; with OpenRouter, the ZDR routing above keeps
providers from retaining or training on your text.

## Configuration

Change these with [`voxmasq correction set`](cli.md#configuration-commands),
or edit `[correction]` in `config.toml`, which applies when you save it:

```toml
[correction]
enabled = true # false types text live while you speak instead
engine = "pi" # or "claude" or "codex"
# command = "/absolute/path/to/pi"
# model = "openai-codex/gpt-6.1-terra"
# reasoning = "low"
speed = "fast" # OpenAI's service tier: "standard", "fast", or "ultrafast"
timeout_seconds = 20
```

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | Correct the draft while you speak and after stop; `false` types text live through Keymasq instead |
| `engine` | `"pi"` | `pi`, `claude`, or `codex`. None is packaged; install and log in yourself |
| `command` | engine name | Executable to run; set an absolute path if the service cannot find it |
| `model` | `openai-codex/gpt-6.1-terra` for pi, `claude-sonnet-5-5` for Claude, `gpt-6.1-terra` for Codex | Any model the engine accepts |
| `reasoning` | `low` | pi: `off`, `minimal`, `low`, `medium`, `high`. Claude: `low`, `medium`, `high`, `max`. Codex: `low`, `medium`, `high`, `xhigh`, `max` |
| `speed` | `"fast"` | OpenAI's service tier: `standard`, `fast`, or `ultrafast`. pi uses it with OpenAI models only, and requests `ultrafast` only from GPT-6.1 Sol and GPT-6 Astra, `fast` from others, GPT-6.1 Terra included. Codex falls back to `fast` when your plan lacks Ultrafast. Claude ignores it |
| `timeout_seconds` | `20` | 1 to 300. On timeout, chunks not yet corrected are delivered as drafted |

Turning correction off switches to live typing: text is typed while you speak,
without corrections or spoken instructions. `voxmasq correction off` does
the same. See
[live typing](keymasq.md#live-typing).

When the overlay shows Pasted uncorrected, see
[troubleshooting](troubleshooting.md#correction-skipped-or-uncorrected). For
the protocol, see [architecture](architecture.md#correction-pass).
