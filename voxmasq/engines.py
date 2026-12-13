"""The models each correction engine offers, as `voxmasq correction models` and the
settings app's model picker show them.

The lists come from the engines, so they follow their updates and the user's login:

- Codex: its app server's `model/list`, the models the user's plan offers with their
  display names and service tiers. Hidden models are left out.
- pi: `get_available_models` in its RPC mode, the same models as `pi --list-models`:
  those of providers pi can use, through a login or API key in its `auth.json`, a
  provider's API key in the environment, or a provider in its `models.json`. RPC mode
  adds each model's display name.
- Claude Code: the models its `initialize` control request reports in stream-JSON
  mode, which asks no model: aliases that always mean the newest model of a family,
  each with the model it means now, and older models by full ID.

A list is kept for a few minutes per engine and command. A configured model that no
list contains is always offered, so a choice is never lost.
"""

import asyncio
import contextlib
import json
import re
import time

from .config import ENGINES, SPEEDS

NAMES = {"pi": "pi", "claude": "Claude Code", "codex": "Codex"}
# Claude Code's aliases for the newest model of each family, as `claude --help` names them.
CLAUDE_ALIASES = {"fable": "Fable", "opus": "Opus", "sonnet": "Sonnet", "haiku": "Haiku"}
# How to log in to each engine.
LOGIN = {
    "claude": "run `claude` in a terminal and type /login",
    "codex": "run `codex login` in a terminal",
    "pi": "run `pi` in a terminal and type /login, or set a provider's API key",
}
# Seconds a list is kept, and an engine has to list its models.
CACHE_SECONDS = 300
TIMEOUT_SECONDS = 20
# A full Claude model ID, such as claude-sonnet-5-5, without a date.
CLAUDE_ID = re.compile(r"claude-([a-z]+)-(\d+(?:-\d+)?)")

_cache = {}
# Fetches running now, per event loop; a task belongs to the loop that started it.
_pending = {}
# Engine processes being stopped after their listing ended.
_stopping = set()


async def offered(engine, command=None, current=None, refresh=False):
    """The models `engine` offers, as a dict:

    - `models`: each a dict with `id`, the value for `correction.model`, `name`,
      `provider`, `detail`, a line about it, and for Codex `speeds`, the speeds it
      offers. A `current` model no list contains comes first, with `listed` false.
    - `default`: the engine's default model in Voxmasq.
    - `error`: why the engine could not list, in plain words, else None.
    - `note`: something worth knowing about a list that came, else None.
    """
    command = command or engine
    key = (engine, command)
    cached = _cache.get(key)
    if not refresh and cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        models, note, error = cached[1], cached[2], None
    else:
        # The settings app's page and its dialog may ask at once; one process answers.
        running = (asyncio.get_running_loop(), *key)
        task = _pending.get(running)
        if task is None:
            task = _pending[running] = asyncio.ensure_future(fetch(engine, command))
            task.add_done_callback(
                lambda done: _pending.get(running) is done and _pending.pop(running)
            )
        models, note, error = await asyncio.shield(task)
    return {
        "engine": engine,
        "default": ENGINES[engine][0],
        "models": with_current(models, current, engine),
        "error": error,
        "note": note,
    }


async def fetch(engine, command):
    """Ask the engine for its models: (models, note, error), kept when it answers."""
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            models, note = await LISTERS[engine](command)
    except FileNotFoundError:
        return [], None, f"{NAMES[engine]} is not installed"
    except TimeoutError:
        return [], None, f"{NAMES[engine]} did not list its models in time"
    except (OSError, RuntimeError, ValueError, AttributeError, KeyError, TypeError) as failure:
        # Replies of an unexpected shape fail here too, as one line.
        return [], None, f"{NAMES[engine]} could not list its models: {first_line(failure)}"
    models = [entry for entry in map(checked, models) if entry]
    _cache[(engine, command)] = (time.monotonic(), models, note)
    return models, note, None


def checked(entry):
    """An entry with text where text belongs, or None for one without an ID; an engine
    may send a field of another type."""
    if not isinstance(entry.get("id"), str) or not entry["id"]:
        return None
    text = {key: entry.get(key) for key in ("name", "provider", "detail")}
    text = {key: value if isinstance(value, str) else "" for key, value in text.items()}
    return {**entry, **text, "name": text["name"] or entry["id"]}


def with_current(models, current, engine):
    """`models` without hidden ones, but with `current` always among them."""
    shown = [m for m in models if not m.get("hidden") or m["id"] == current]
    shown = [{k: v for k, v in m.items() if k != "hidden"} for m in shown]
    if current and all(m["id"] != current for m in shown):
        shown.insert(
            0,
            {
                "id": current,
                "name": own_name(engine, current),
                "provider": "",
                "detail": f"Not in {NAMES[engine]}’s list",
                "listed": False,
            },
        )
    return shown


def own_name(engine, model):
    """A model's name where no list has it: full IDs of Claude's families, such as
    claude-sonnet-5-5, read "Sonnet 5.5"; other IDs stay as they are."""
    found = CLAUDE_ID.fullmatch(model) if engine == "claude" else None
    if found and found.group(1) in CLAUDE_ALIASES:
        return f"{CLAUDE_ALIASES[found.group(1)]} {found.group(2).replace('-', '.')}"
    return model


def matches(query, *texts):
    """Whether every word of `query` is in one of `texts`, ignoring case."""
    text = " ".join(texts).lower()
    return all(word in text for word in query.lower().split())


def first_line(error):
    text = str(error).strip() or type(error).__name__
    return text.splitlines()[0]


async def stop(process):
    """Stop an engine process. A deadline or cancellation that ends the listing does
    not cut this short, so a process that ignores SIGTERM is still killed."""
    from .process import terminate

    if process.stdin and not process.stdin.is_closing():
        process.stdin.close()
    await finish(terminate(process))


async def finish(cleanup):
    task = asyncio.ensure_future(cleanup)
    _stopping.add(task)
    task.add_done_callback(_stopping.discard)
    await asyncio.shield(task)


async def ask_once(argv, request, answers):
    """Send one JSON line to a new engine process and return the first JSON reply
    that `answers` accepts, then stop the process."""
    from .correction import spawn

    process = await spawn(argv)
    try:
        process.stdin.write(json.dumps(request).encode() + b"\n")
        await process.stdin.drain()
        while line := await process.stdout.readline():
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if isinstance(reply, dict) and answers(reply):
                return reply
        raise RuntimeError("it exited without an answer")
    finally:
        await stop(process)


def forget():
    """Drop the kept lists, so the next `offered` asks the engines again."""
    _cache.clear()


# Codex


async def read_codex(command):
    """Ask the configured executable for its own model list and login, without a turn."""
    from .correction import CodexServer

    server = CodexServer(command, None)
    try:
        await server.start()
        account = None
        with contextlib.suppress(RuntimeError):
            account = await server.request("account/read", {"refreshToken": False})
    finally:
        await finish(server.close())
    return server.models, account


async def codex_models(command):
    models, account = await read_codex(command)
    note = None
    if account is not None and account.get("account") is None:
        note = f"Codex is not logged in, so these may not work: {LOGIN['codex']}"
    return codex_entries(models), note


def codex_entries(models):
    from .correction import codex_tiers

    entries = []
    for model in models:
        slug = model.get("model") or model.get("id")
        if not slug:
            continue
        entries.append(
            {
                "id": slug,
                "name": model.get("displayName") or slug,
                "provider": "OpenAI",
                "detail": model.get("description") or "",
                "speeds": codex_speeds(codex_tiers(model)),
                "hidden": bool(model.get("hidden")),
            }
        )
    return entries


def codex_speeds(tiers):
    """The speeds a model's service tiers offer, as Codex sessions choose tiers."""
    from .correction import CODEX_TIERS

    offered = ["standard"]
    for speed in SPEEDS[1:]:
        first = CODEX_TIERS[speed][0]
        if any(
            tier.get("id") == first[0] or str(tier.get("name")).lower() == first[1]
            for tier in tiers
        ):
            offered.append(speed)
    return offered


# pi

# The options of a correction's pi session that keep it from loading the user's tools.
PI_QUIET = (
    "--mode",
    "rpc",
    "--no-session",
    "--no-tools",
    "--no-context-files",
    "--no-skills",
    "--no-extensions",
    "--no-prompt-templates",
    "--offline",
)


async def pi_models(command):
    request = {"id": "voxmasq-models", "type": "get_available_models"}
    reply = await ask_once(
        [command, *PI_QUIET], request, lambda reply: reply.get("id") == request["id"]
    )
    if reply.get("success") is False:
        raise RuntimeError(reply.get("error") or "pi refused the request")
    models = pi_entries((reply.get("data") or {}).get("models") or [])
    if not models:
        raise RuntimeError(f"no provider is logged in; {LOGIN['pi']}")
    return models, None


def pi_entries(models):
    entries = []
    for model in models:
        provider, slug = model.get("provider"), model.get("id")
        if not provider or not slug:
            continue
        entries.append(
            {
                "id": f"{provider}/{slug}",
                "name": model.get("name") or slug,
                "provider": provider,
                "detail": f"{provider}/{slug}",
            }
        )
    # pi lists by model ID; grouped by provider, each keeps that order.
    return sorted(entries, key=lambda entry: entry["provider"])


# Claude Code


# The options of a correction's Claude Code session, without its model and prompt.
CLAUDE_QUIET = (
    "-p",
    "--tools",
    "",
    "--strict-mcp-config",
    "--no-session-persistence",
    "--disable-slash-commands",
    "--input-format",
    "stream-json",
    "--output-format",
    "stream-json",
    "--verbose",
)


async def claude_models(command):
    request = {
        "type": "control_request",
        "request_id": "voxmasq-models",
        "request": {"subtype": "initialize"},
    }

    def answers(reply):
        response = reply.get("response") or {}
        return (
            reply.get("type") == "control_response"
            and response.get("request_id") == request["request_id"]
        )

    reply = (await ask_once([command, *CLAUDE_QUIET], request, answers))["response"]
    if reply.get("subtype") == "error":
        raise RuntimeError(reply.get("error") or "Claude Code refused the request")
    models = claude_entries((reply.get("response") or {}).get("models") or [])
    if not models:
        raise RuntimeError("Claude Code reported no models")
    return models, None


def claude_entries(models):
    """Aliases first, each with the model it means now, then models by full ID.
    Claude Code's own default, `default`, is left out: Voxmasq has its own."""
    aliases, pinned, others = [], [], []
    for model in models:
        value, name = model.get("value"), model.get("displayName") or model.get("value")
        resolved = model.get("resolvedModel")
        if not value or value == "default":
            continue
        detail = model.get("description") or ""
        if value in CLAUDE_ALIASES:
            aliases.append(
                {
                    "id": value,
                    "name": f"{CLAUDE_ALIASES[value]} (latest)",
                    "provider": "Anthropic",
                    "detail": f"Now {name}" + (f" · {detail}" if detail else ""),
                }
            )
            if resolved and resolved != value:
                aliases[-1]["resolved"] = resolved
                pinned.append(
                    {"id": resolved, "name": name, "provider": "Anthropic", "detail": detail}
                )
        else:
            others.append({"id": value, "name": name, "provider": "Anthropic", "detail": detail})
    entries, seen = [], set()
    for entry in aliases + pinned + others:
        if entry["id"] not in seen:
            seen.add(entry["id"])
            entries.append(entry)
    return entries


LISTERS = {"codex": codex_models, "pi": pi_models, "claude": claude_models}


# Checking correction

LOGIN_ERROR = re.compile(
    r"log ?in|logged|auth|401|403|unauthori[sz]ed|credential|api key|expired|token",
    re.IGNORECASE,
)
MISSING_ERROR = re.compile(r"not on PATH|No such file|not installed", re.IGNORECASE)
MODEL_ERROR = re.compile(
    r"model.*(not found|not exist|unknown|not supported|not available|invalid)"
    r"|(unknown|invalid|unsupported) model|no model",
    re.IGNORECASE,
)


def advice(engine, error):
    """What to do about a failed correction, in plain words, or None."""
    name = NAMES.get(engine, engine)
    if MISSING_ERROR.search(error):
        return f"Install {name} and log in to it."
    if MODEL_ERROR.search(error):
        return f"Choose another model, one that {name} offers."
    if LOGIN_ERROR.search(error):
        return f"Log in to {name}: {LOGIN.get(engine, 'see its documentation')}."
    if "timed out" in error.lower():
        return "Check your connection, or choose a faster model or a higher timeout."
    return None
