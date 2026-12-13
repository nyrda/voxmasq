# The correction pass

The audio model selected for [Codex](backends.md#openai-codex) or the
[Responses API](backends.md#openai-responses) handles dictation and correction together at
stop. The separate pass below applies to backends with live drafts.

Speech recognizers get the sound right and the spelling wrong ("pie test" for
`pytest`, "Nixx OS" for NixOS, "agents MD" for `AGENTS.md`). With correction on
(default), Voxmasq warms up a `pi`, Claude Code, or Codex session when recording
starts, patches finished sentences while you speak (once a sentence end stays
unchanged for 2.5 s), and fixes the tail right after stop in **0.3 to 1.2 s**
with S-tier models. Across seven [live-draft backends](benchmarks.md#speech-backends),
Sonnet 5.5 cut WER from **6.2% to 2.4%** and raised fully right dictations
from **69% to 88%**.

## How it works

- **Exact-match `<patch>` edits, not rewrites.** The model returns short
  `old -> new` edits (guided by your [vocabulary](vocabulary.md) and built-in
  developer terms) and identifies spoken [instructions](instructions.md) such
  as `"send"`, keeping plain sentences like *"Send it to Anna."* untouched.
- **Guardrails.** An edit applies only if `old` occurs once verbatim in the
  chunk. Replies that shrink a chunk below 0.5x or grow it past 1.6x are
  rejected. Only when an [instruction prompt](instructions.md#wrap-and-change-at-once)
  applies may the model return full rewritten text (accepted within 0.25x to 4x
  UTF-8 bytes, otherwise copied uncorrected without firing keys).
- **Safe fallback.** If the engine errors or exceeds `timeout_seconds` (20 by
  default), Voxmasq keeps chunks already corrected, delivers the rest as
  drafted, and shows `Pasted uncorrected` in the overlay.
- **Prompt caching and privacy.** A fixed ~1,100-token system prefix is cached
  by providers for a few minutes (your vocabulary and instructions come after
  it so editing them preserves cache hits). Draft text, vocabulary terms, and
  instruction prompts go to your chosen provider through your own login (no
  audio is sent). Run `voxmasq correction off` (`enabled = false`) to keep
  local transcripts on your machine and switch to [live typing](keymasq.md#live-typing).

## Choose a model

Dictation needs speed, accuracy, and **instruction safety** (a false `"send"`
presses Enter, ruling out models like Haiku 5.5 and Mistral Large 4). These
S-tier models clear that bar at `low` reasoning:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/correction-models-dark.svg">
  <img alt="Correction models: tier, fully right rate, WER, spoken instruction safety, median and p90 wait after stop, and API cost per 1,000 dictations." src="images/correction-models-light.svg">
</picture>

| Access | Engine | Model | Fully right (WER) | Wait (med / p90) | API / 1,000 |
| --- | --- | --- | --- | --- | --- |
| ChatGPT plan or OpenAI API (default) | `pi` or `codex` | `openai-codex/gpt-6.1-terra` (or `openai/gpt-6.1-terra`) | 88% (2.4%) | 1.0 / 1.3 s | $1.95 Fast / $0.77 std (or plan) |
| ChatGPT plan or OpenAI API | `pi` or `codex` | `openai-codex/gpt-6.2-sol` (or `openai/gpt-6.2-sol`) | 89% (2.2%) | 1.2 / 1.6 s | $7.37 Fast / $3.34 std (or plan) |
| Claude plan or Anthropic API | `claude` or `pi` | `claude-sonnet-5-5` (or `anthropic/claude-sonnet-5-5`) | 87% (2.7%) | 0.8 / 1.0 s | $1.24 (or plan) |
| OpenRouter (ZDR) | `pi` | `openrouter/deepseek/deepseek-v4.1-flash` | 84–86% (2.9–3.3%) | 0.8–0.9 / 1.3–1.4 s | $0.15–$0.26 |
| TensorX (EU) | `pi` | `tensorx/deepseek/deepseek-v4.1-flash-1017` | 84% | 0.9 / 3.4 s | $0.82 |
| Fireworks API | `pi` | `fireworks/accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast` | 85% (3.1%) | 0.3 / 0.5 s | $1.05–$1.21 |

Subscriptions count corrections toward plan usage limits with no token billing,
and reasoning above `low` does not help S-tier models. Two more options fit
narrower needs: **Muse Ember 1.1** on Meta's API keeps a `muse-api` dictation
with one provider (85% right, 1.4 s, $0.18), and **Qwen4 35B-A3B** on TensorX
is a fast, cheap EU option (82% right, 0.5 s, $0.26). See
[benchmarks](benchmarks.md#correction-models) for all other tested models.

## Set it up

Configure correction on the **Correction** page in `voxmasq gui`, or from the
CLI. Install [pi](https://github.com/badlogic/pi-mono),
[Claude Code](https://docs.anthropic.com/en/docs/claude-code), or
[Codex](https://developers.openai.com/codex/cli), log in, and verify with
**Check** (or `voxmasq correction check`).

When you select an installed engine, the settings app prefers the latest
Terra listed by Codex or Claude Code’s `sonnet` alias. With **pi**, the
app recommends DeepSeek V4.1 Flash when available. Choose among your own
providers and variants, or open **Model** to search the full list. Existing
model choices are kept when you open the app. **Check** sends a sample
sentence with your vocabulary hints, trigger phrases and prompts. Home
recognizes checks from the app and the CLI. Voxmasq saves the check status
with the config path, engine, model and time in its local state directory.
Checking a model leaves your settings unchanged.

If a check fails, Home shows a warning for five minutes. A successful check
clears it immediately. **Try it** still uses a model you configured or
previously verified. On a fresh install, you can preview speech without
correction until you choose a model or verify the default.

![Voxmasq settings app Correction page showing engine selection, model picker, speed tier, and Check Correction](images/settings-correction.png)

```sh
voxmasq correct "open the read me and run pie test on the pipe wire module"
voxmasq correction check                     # quick check (same as Check Correction in GUI)
voxmasq correction models [SEARCH]           # list live models from the active engine (--engine NAME)
voxmasq correction show                      # print current engine, model, and settings
```

If the service cannot find the binary on `PATH`, set it explicitly with
`voxmasq correction set --command /absolute/path/to/pi`. Manual model IDs also
work even if not listed by `correction models`.

### pi (ChatGPT subscription, default)

Install `pi`, run `pi`, and log in with `openai-codex`. Default `[correction]`
settings:

```toml
[correction]
engine = "pi"
model = "openai-codex/gpt-6.1-terra"
reasoning = "low"
speed = "fast" # OpenAI priority tier: "standard", "fast", or "ultrafast"
```

### Codex (ChatGPT subscription)

Install Codex CLI, run `codex login`, and switch engines:

```sh
voxmasq correction set --engine codex
voxmasq correction set --model gpt-6.2-sol --speed fast
```

The daemon keeps a shared `codex app-server` running between recordings (saving
~1 s of startup) in an isolated runtime Codex home that links only
`~/.codex/auth.json`, so your hooks, MCP servers, plugins, skills, and
`AGENTS.md` are skipped and threads stay ephemeral (if your login lives in the
system keyring instead, Voxmasq falls back to your own Codex home with features
disabled, though Codex still reads your global `AGENTS.md`).

**Speed tiers:** `fast` (default) counts 2.5x standard usage (1.5x faster on
Terra, up to 2x on Sol). `ultrafast` counts 8x usage on OpenAI models that offer
it (ChatGPT Pro $500, eligible Enterprise/Edu plans, or the OpenAI API).
Voxmasq checks supported tiers and falls back from `ultrafast` to `fast` if
unavailable, reporting the actual tier as `correction_tier`.

### Claude Code (Claude subscription)

Install Claude Code, run `claude` to log in, and select it (defaults to
`claude-sonnet-5-5`, aliases like `sonnet` track the newest version):

```sh
voxmasq correction set --engine claude
```

### OpenRouter, DeepSeek V4.1 Flash

The cheapest API option. Pin DeepSeek to fast zero-data-retention
(ZDR) providers in `~/.pi/agent/models.json`:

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

Also enable **ZDR endpoints only** in your OpenRouter privacy settings as a
backstop. Log into `pi` with your OpenRouter key (or set `OPENROUTER_API_KEY`
in the service environment), then select it:

```sh
voxmasq correction set --engine pi --model openrouter/deepseek/deepseek-v4.1-flash
```

For EU-only hosting, use **TensorX** (`tensorx/deepseek/deepseek-v4.1-flash-1017`
via `pi`). Note that TensorX forces `high` reasoning, which raises its 90th
percentile wait to 3.4 s. On the same provider, `tensorx/qwen/qwen4-35b-a3b`
waits 0.5 s (1.1 s p90) for $0.26 per 1,000 at 82% fully right.

### Fireworks, DeepSeek V4.1 Flash Ultra Fast

The fastest correction measured, at 0.3 s median and 0.5 s p90 after stop.
Fireworks serves DeepSeek V4.1 Flash on its Ultra-fast endpoint with no time
limit, and prompt caching keeps it at $1.05 to $1.21 per 1,000 dictations.
pi already lists the model. Create a Fireworks API key, ideally for a service
account with Inference user access, log into `pi` with it (or set
`FIREWORKS_API_KEY` in the service environment), then select it:

```sh
voxmasq correction set --engine pi --model fireworks/accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast
```

Vercel AI Gateway and OpenCode Zen forward to the same endpoint at the same
token price, about 0.08 s slower at the median:

- **Vercel AI Gateway**, with zero data retention and no time limit, using the
  same kind of AI Gateway key `vercel-api` uses:
  `vercel-ai-gateway/deepseek/deepseek-v4.1-flash-1017-ultrafast`. pi asks
  this route for a 2,048-token thinking budget rather than `low` reasoning,
  which costs a few cents more per 1,000 dictations.
- **OpenCode Zen**, for a limited time, with your OpenCode API key:
  `opencode/deepseek-v4.1-flash-ultra-fast`.

### Meta API, Muse Ember 1.1

With `muse-api` transcribing, Ember keeps the whole dictation with Meta, and the
same Meta API key works for both. pi does not list `muse-ember-1.1` yet, so add
it to `~/.pi/agent/models.json`:

```json
{
  "providers": {
    "meta": {
      "models": [
        {
          "id": "muse-ember-1.1",
          "name": "Muse Ember 1.1",
          "api": "openai-responses",
          "baseUrl": "https://api.meta.ai/v1",
          "reasoning": true,
          "input": ["text", "image"],
          "cost": { "input": 0.07, "output": 0.35, "cacheRead": 0.002, "cacheWrite": 0 },
          "contextWindow": 1048576,
          "maxTokens": 524288
        }
      ]
    }
  }
}
```

Add the key to `~/.pi/agent/auth.json` as
`"meta": { "type": "api_key", "key": "..." }`, then select it:

```sh
voxmasq correction set --engine pi --model meta/muse-ember-1.1
```

Keep `reasoning = "low"`. Meta's API reasons at `max` unless told otherwise,
and `minimal` scored lower and invented an instruction.

### Anthropic API

Log into `pi` with your Anthropic API key and run
`voxmasq correction set --engine pi --model anthropic/claude-sonnet-5-5`
(`speed` is ignored for non-OpenAI models).

## Configuration

Edit `[correction]` in `config.toml` (hot-reloads on save) or use
[`voxmasq correction set`](cli.md#configuration-commands):

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | `false` disables correction and types live through Keymasq |
| `engine` | `"pi"` | `pi`, `claude`, or `codex` (installed and logged in by you) |
| `command` | engine name | Executable path when not on the service `PATH` |
| `model` | `openai-codex/gpt-6.1-terra` (`pi`), `claude-sonnet-5-5` (`claude`), `gpt-6.1-terra` (`codex`) | Any model ID accepted by the engine |
| `reasoning` | `"low"` | `pi`: `off`/`minimal`/`low`/`medium`/`high`. `claude`: `low`/`medium`/`high`/`max`. `codex`: `low`/`medium`/`high`/`xhigh`/`max` |
| `speed` | `"fast"` | OpenAI service tier (`standard`, `fast`, `ultrafast`), ignored elsewhere |
| `timeout_seconds` | `20` | 1 to 300. Uncorrected chunks paste as drafted on timeout |

See [troubleshooting](troubleshooting.md#correction-skipped-or-uncorrected) for
`Pasted uncorrected`, and [architecture](architecture.md#correction-pass) for
protocol details.
