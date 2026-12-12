import json
import sys
import textwrap

import pytest

from voxmasq import cli, correction, engines
from voxmasq.backends import openai_codex
from voxmasq.config import Config

# Models as pi's `get_available_models` reported them, cut to the fields Voxmasq reads.
# tensorx's model has no type, as models from models.json have none.
PI_MODELS = [
    {"id": "claude-sonnet-5-5", "name": "Claude Sonnet 5.5", "provider": "anthropic"},
    {"id": "gpt-6.1-terra", "name": "GPT-6.1 Terra", "provider": "openai-codex"},
    {"id": "deepseek/deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash", "provider": "tensorx"},
    {"id": "gpt-6.2-sol", "name": "GPT-6.2 Sol", "provider": "openai-codex", "type": "chat"},
]
# `model/list` pages as Codex's app server sent them, cut to the fields Voxmasq reads,
# split in two so the cursor is followed.
CODEX_PAGES = [
    {
        "data": [
            {
                "id": "gpt-6.2-sol",
                "model": "gpt-6.2-sol",
                "displayName": "GPT-6.2-Sol",
                "description": "Fast, go-to model for coding and everyday work.",
                "hidden": False,
                "serviceTiers": [{"id": "priority", "name": "Fast"}],
            },
            {
                "id": "gpt-reserve",
                "model": "gpt-reserve",
                "displayName": "GPT-Reserve",
                "description": "Fast and affordable agentic coding model.",
                "hidden": True,
                "serviceTiers": [],
            },
        ],
        "nextCursor": "page-2",
    },
    {
        "data": [
            {
                "id": "gpt-6.1-sol",
                "model": "gpt-6.1-sol",
                "displayName": "GPT-6.1-Sol",
                "description": "Previous generation model for coding and everyday work.",
                "hidden": False,
                "serviceTiers": [
                    {"id": "priority", "name": "Fast"},
                    {"id": "ultrafast", "name": "Ultrafast"},
                ],
            }
        ],
        "nextCursor": None,
    },
]

# Models as Claude Code's `initialize` control response reported them, cut to the
# fields Voxmasq reads.
CLAUDE_MODELS = [
    {"value": "default", "resolvedModel": "claude-opus-5-5", "displayName": "Default"},
    {
        "value": "opus",
        "resolvedModel": "claude-opus-5-5",
        "displayName": "Opus 5.5",
        "description": "For complex work and everyday tasks",
    },
    {
        "value": "sonnet",
        "resolvedModel": "claude-sonnet-5-5",
        "displayName": "Sonnet 5.5",
        "description": "Most efficient for simpler tasks",
    },
    {
        "value": "claude-opus-4-8",
        "resolvedModel": "claude-opus-4-8",
        "displayName": "Opus 4.8",
        "description": "Best for everyday, complex tasks",
    },
]

# Stand-ins that speak pi's RPC mode, Claude Code's stream-JSON control requests, and
# Codex's app server.
FAKE_PI = """
    import json, os, sys
    request = json.loads(sys.stdin.readline())
    print("pi: some startup noise")
    models = json.loads(os.environ["PI_MODELS"])
    print(json.dumps({"id": request["id"], "type": "response", "success": True,
                      "data": {"models": models}}), flush=True)
"""
FAKE_CLAUDE = """
    import json, os, sys
    request = json.loads(sys.stdin.readline())
    print(json.dumps({"type": "system", "subtype": "hook_started"}))
    response = {"subtype": "success", "request_id": request["request_id"],
                "response": {"models": json.loads(os.environ["CLAUDE_MODELS"])}}
    print(json.dumps({"type": "control_response", "response": response}), flush=True)
"""
FAKE_CODEX = """
    import json, os, sys
    pages = json.loads(os.environ["CODEX_PAGES"])
    account = json.loads(os.environ.get("CODEX_ACCOUNT", '{"type": "chatgpt"}'))
    for line in sys.stdin:
        request = json.loads(line)
        method, params = request.get("method"), request.get("params") or {}
        if method == "model/list":
            result = pages[1] if params.get("cursor") == "page-2" else pages[0]
        elif method == "account/read":
            result = {"account": account, "requiresOpenaiAuth": True}
        else:
            result = {}
        if "id" in request:
            print(json.dumps({"id": request["id"], "result": result}), flush=True)
"""


@pytest.fixture(autouse=True)
def fresh():
    engines.forget()
    yield
    engines.forget()


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("PI_MODELS", json.dumps(PI_MODELS))
    monkeypatch.setenv("CODEX_PAGES", json.dumps(CODEX_PAGES))
    monkeypatch.setenv("CLAUDE_MODELS", json.dumps(CLAUDE_MODELS))

    def make(name, body):
        path = tmp_path / name
        path.write_text(f"#!{sys.executable}\n{textwrap.dedent(body)}")
        path.chmod(0o755)
        return str(path)

    return make


@pytest.mark.asyncio
async def test_pi_lists_its_usable_models_by_provider(fake):
    listing = await engines.offered("pi", fake("pi", FAKE_PI))
    assert listing["error"] is None
    assert [(m["provider"], m["id"], m["name"]) for m in listing["models"]] == [
        ("anthropic", "anthropic/claude-sonnet-5-5", "Claude Sonnet 5.5"),
        ("openai-codex", "openai-codex/gpt-6.1-terra", "GPT-6.1 Terra"),
        ("openai-codex", "openai-codex/gpt-6.2-sol", "GPT-6.2 Sol"),
        ("tensorx", "tensorx/deepseek/deepseek-v4.1-flash", "DeepSeek V4.1 Flash"),
    ]


@pytest.mark.asyncio
async def test_pi_without_a_provider_says_how_to_log_in(fake, monkeypatch):
    monkeypatch.setenv("PI_MODELS", "[]")
    listing = await engines.offered("pi", fake("pi", FAKE_PI))
    assert listing["models"] == []
    assert "no provider is logged in" in listing["error"]
    assert "/login" in listing["error"]


@pytest.mark.asyncio
async def test_codex_lists_every_page_without_hidden_models(fake):
    listing = await engines.offered("codex", fake("codex", FAKE_CODEX))
    assert listing["error"] is None and listing["note"] is None
    assert [(m["id"], m["name"], m["speeds"]) for m in listing["models"]] == [
        ("gpt-6.2-sol", "GPT-6.2-Sol", ["standard", "fast"]),
        ("gpt-6.1-sol", "GPT-6.1-Sol", ["standard", "fast", "ultrafast"]),
    ]
    assert listing["models"][0]["detail"] == "Fast, go-to model for coding and everyday work."


@pytest.mark.asyncio
async def test_audio_models_and_speeds_follow_the_dictation_command_and_account(
    fake, monkeypatch, capsys
):
    command = fake("audio-codex", FAKE_CODEX)
    config = Config(backends={"openai-codex": {"command": command}})
    assert await openai_codex.audio_models(command) == {}
    pages = json.loads(json.dumps(CODEX_PAGES))
    current = config.options("openai-codex")["model"]
    pages[0]["data"][0]["inputModalities"] = ["text", "image"]
    entry = {"model": current, "hidden": True, "inputModalities": ["audio"], "serviceTiers": []}
    pages[1]["data"].append(entry)
    monkeypatch.setenv("CODEX_PAGES", json.dumps(pages))
    assert await openai_codex.audio_models(command) == {}
    assert (await openai_codex.audio_models(command, current))[current]["speeds"] == ["standard"]
    pages[1]["data"].append(
        {
            "id": "future-model",
            "inputModalities": ["text", "audio"],
            "serviceTiers": [{"id": "priority"}, {"id": "ultrafast"}],
        }
    )
    monkeypatch.setenv("CODEX_PAGES", json.dumps(pages))
    await cli.list_backend_models(config, "openai-codex", as_json=True)
    [selected, model] = json.loads(capsys.readouterr().out)
    assert selected["in_use"] and selected["id"] == current and selected["speeds"] == ["standard"]
    assert model["id"] == "future-model" and not model["in_use"]
    assert model["speeds"] == ["standard", "fast", "ultrafast"]
    monkeypatch.setenv("CODEX_ACCOUNT", '{"type":"apiKey"}')
    with pytest.raises(RuntimeError, match="ChatGPT"):
        await openai_codex.audio_models(command)


def test_codex_legacy_speed_names():
    model = {"id": "test-audio", "additionalSpeedTiers": ["fast", "ultrafast", "unknown"]}
    assert engines.codex_entries([model])[0]["speeds"] == ["standard", "fast", "ultrafast"]
    server = correction.CodexServer("codex", model["id"])
    server.tiers = correction.codex_tiers(model)
    assert server.tier("fast") == "priority"
    assert server.tier("ultrafast") == "ultrafast"


@pytest.mark.asyncio
async def test_codex_keeps_a_hidden_model_that_is_configured(fake):
    listing = await engines.offered("codex", fake("codex", FAKE_CODEX), current="gpt-reserve")
    assert [m["id"] for m in listing["models"]] == ["gpt-6.2-sol", "gpt-reserve", "gpt-6.1-sol"]


@pytest.mark.asyncio
async def test_codex_logged_out_lists_with_a_note(fake, monkeypatch):
    monkeypatch.setenv("CODEX_ACCOUNT", "null")
    listing = await engines.offered("codex", fake("codex", FAKE_CODEX))
    assert len(listing["models"]) == 2
    assert "codex login" in listing["note"]


@pytest.mark.asyncio
async def test_claude_lists_aliases_then_the_models_they_mean(fake):
    listing = await engines.offered("claude", fake("claude", FAKE_CLAUDE))
    assert listing["error"] is None
    assert [(m["id"], m["name"]) for m in listing["models"]] == [
        ("opus", "Opus (latest)"),
        ("sonnet", "Sonnet (latest)"),
        ("claude-opus-5-5", "Opus 5.5"),
        ("claude-sonnet-5-5", "Sonnet 5.5"),
        ("claude-opus-4-8", "Opus 4.8"),
    ]
    assert listing["models"][0]["detail"] == "Now Opus 5.5 · For complex work and everyday tasks"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "engine, variable, value",
    [("pi", "PI_MODELS", "[null]"), ("claude", "CLAUDE_MODELS", "[null]")],
)
async def test_a_malformed_reply_is_a_listing_error(fake, monkeypatch, engine, variable, value):
    monkeypatch.setenv(variable, value)
    body = {"pi": FAKE_PI, "claude": FAKE_CLAUDE}[engine]
    listing = await engines.offered(engine, fake(engine, body), current="my-model")
    assert listing["error"].startswith(f"{engines.NAMES[engine]} could not list its models")
    assert [m["id"] for m in listing["models"]] == ["my-model"]


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ["pi", "codex", "claude"])
async def test_an_engine_that_cannot_list_keeps_the_configured_model(engine, tmp_path):
    listing = await engines.offered(engine, str(tmp_path / "missing"), current="my-model")
    assert listing["error"] == f"{engines.NAMES[engine]} is not installed"
    assert listing["models"] == [
        {
            "id": "my-model",
            "name": "my-model",
            "provider": "",
            "detail": f"Not in {engines.NAMES[engine]}’s list",
            "listed": False,
        }
    ]


@pytest.mark.asyncio
async def test_a_pinned_default_stays_when_the_engine_cannot_list(tmp_path):
    listing = await engines.offered("codex", str(tmp_path / "missing"), current="gpt-6.1-sol")
    assert [m["id"] for m in listing["models"]] == ["gpt-6.1-sol"]


@pytest.mark.asyncio
async def test_a_configured_model_no_list_has_comes_first(fake):
    listing = await engines.offered("pi", fake("pi", FAKE_PI), current="local/my-model")
    assert listing["models"][0]["id"] == "local/my-model"
    assert listing["models"][0]["listed"] is False
    assert len(listing["models"]) == len(PI_MODELS) + 1


@pytest.mark.asyncio
async def test_a_list_is_kept_until_refreshed(fake, monkeypatch):
    command = fake("pi", FAKE_PI)
    first = await engines.offered("pi", command)
    monkeypatch.setenv("PI_MODELS", "[]")
    assert (await engines.offered("pi", command))["models"] == first["models"]
    assert (await engines.offered("pi", command, refresh=True))["error"] is not None


@pytest.mark.parametrize(
    "model, name",
    [
        ("claude-sonnet-5-5", "Sonnet 5.5"),
        ("claude-opus-5", "Opus 5"),
        ("claude-x-1", "claude-x-1"),
    ],
)
def test_claude_ids_read_as_names(model, name):
    assert engines.own_name("claude", model) == name


@pytest.mark.parametrize(
    "engine, error, hint",
    [
        ("pi", "Correction engine 'pi' is not on PATH", "Install pi"),
        ("claude", "Not logged in · Please run /login", "Log in to Claude Code"),
        ("codex", "401 Unauthorized", "codex login"),
        (
            "claude",
            "There's an issue with the selected model (claude-x-9). It may not exist",
            "Choose another model",
        ),
        ("pi", "Correction timed out", "faster model"),
        ("pi", "pi exited", None),
    ],
)
def test_advice_for_failed_checks(engine, error, hint):
    advice = engines.advice(engine, error)
    assert advice is None if hint is None else hint in advice


@pytest.mark.asyncio
async def test_cli_search_keeps_the_configured_model(tmp_path, capsys):
    from voxmasq.cli import list_models
    from voxmasq.config import Config

    config = Config(
        correction={"engine": "pi", "model": "local/my-model", "command": str(tmp_path / "pi")}
    )
    assert await list_models(config, search="terra", as_json=True) == 1
    listing = json.loads(capsys.readouterr().out)
    assert [m["id"] for m in listing["models"]] == ["local/my-model"]
    assert listing["error"] == "pi is not installed"


@pytest.mark.asyncio
async def test_cli_microphone_list_keeps_the_configured_one(monkeypatch, capsys):
    from voxmasq import cli

    async def microphones():
        return [{"name": "mic.one", "description": "Mic One", "detail": "USB", "default": True}]

    monkeypatch.setattr(cli, "microphones", microphones)
    await cli.choose_microphone(True, "mic.gone")
    shown = json.loads(capsys.readouterr().out)
    assert [(s["name"], s["listed"], s["in_use"]) for s in shown] == [
        ("auto", True, False),
        ("mic.one", True, False),
        ("mic.gone", False, True),
    ]
    assert shown[0]["detail"] == "Now Mic One"


@pytest.mark.asyncio
async def test_fields_of_another_type_become_empty_text(fake, monkeypatch):
    odd = {"value": "claude-x-1", "displayName": {"text": "X"}, "description": ["odd"]}
    monkeypatch.setenv("CLAUDE_MODELS", json.dumps([odd]))
    listing = await engines.offered("claude", fake("claude", FAKE_CLAUDE))
    assert listing["models"] == [
        {"id": "claude-x-1", "name": "claude-x-1", "provider": "Anthropic", "detail": ""}
    ]


@pytest.mark.asyncio
async def test_cli_search_keeps_a_listed_configured_model(fake, capsys):
    from voxmasq.cli import list_models
    from voxmasq.config import Config

    command = fake("pi", FAKE_PI)
    config = Config(
        correction={"engine": "pi", "model": "openai-codex/gpt-6.1-terra", "command": command}
    )
    assert await list_models(config, search="sonnet", as_json=True) == 0
    listing = json.loads(capsys.readouterr().out)
    assert [m["id"] for m in listing["models"]] == [
        "anthropic/claude-sonnet-5-5",
        "openai-codex/gpt-6.1-terra",
    ]
