"""What the settings app changes and decides: keys, selections, the
service, and whether recognition can run."""

import json
import os
import stat
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

from voxmasq import cli, client, configure, firstrun, models
from voxmasq.backends import api
from voxmasq.config import ENGINES, Config, credential_path, load


@pytest.fixture
def config_path(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    path = tmp_path / "config/voxmasq/config.toml"
    path.parent.mkdir(parents=True)
    return path


@asynccontextmanager
async def mistral(monkeypatch, accept):
    """A Mistral realtime endpoint that accepts or refuses the key at the upgrade."""
    seen = {"audio": 0, "keys": []}

    def authorize(connection, request):
        seen["keys"].append(request.headers["Authorization"])
        if not accept:
            return Response(401, "Unauthorized", Headers(), b'{"message": "bad key sk-test"}')
        return None

    async def handler(ws):
        await ws.send(json.dumps({"type": "session.created"}))
        await ws.recv()
        await ws.send(json.dumps({"type": "session.updated"}))
        async for message in ws:
            if "input_audio" in message:
                seen["audio"] += 1

    async with serve(handler, "127.0.0.1", 0, process_request=authorize) as server:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(
            api, "connect", lambda url, **kw: connect(f"ws://127.0.0.1:{port}", **kw)
        )
        yield seen


@pytest.mark.asyncio
async def test_a_checked_key_is_saved_privately_and_selected(config_path, monkeypatch):
    staged = credential_path("voxtral-api").with_name("voxtral-api-" + "0" * 32)
    config_path.write_text(
        '# My settings\nbackend = "qwen-local"\n\n[backends.voxtral-api]\n'
        f'api_key_file = "{staged}"  # from the CLI\n'
    )
    staged.parent.mkdir(parents=True)
    staged.write_text("old\n")
    async with mistral(monkeypatch, accept=True) as seen:
        key = await configure.check_key(load(config_path), "voxtral-api", "  sk-new \n")
    assert seen["keys"] == ["Bearer sk-new"] and seen["audio"] == 0
    configure.save_key(config_path, "voxtral-api", key, {"region": "eu"})
    saved = credential_path("voxtral-api")
    assert saved.read_text() == "sk-new\n"
    assert stat.S_IMODE(os.stat(saved).st_mode) == 0o600
    # The key the CLI staged under its own name is gone, and the file keeps its comment.
    assert not staged.exists()
    assert config_path.read_text().startswith("# My settings\n")
    config = load(config_path)
    assert config.backend == "voxtral-api"
    assert config.options("voxtral-api")["region"] == "eu"
    assert config.options("voxtral-api")["api_key_file"] == str(saved)
    assert configure.has_key(config, "voxtral-api")
    # No hidden staging file is left behind.
    assert sorted(p.name for p in saved.parent.iterdir()) == ["voxtral-api"]


def test_a_key_is_only_replaced_with_its_configuration(config_path, tmp_path):
    folder = credential_path("openai-api").parent
    folder.mkdir(parents=True)
    # A key file of the user's own, with the backend's name in front.
    own = folder / "openai-api-work"
    own.write_text("sk-work\n")
    own.chmod(0o600)
    config_path.write_text(f'[backends.openai-api]\napi_key_file = "{own}"\n')
    configure.save_key(config_path, "openai-api", "sk-new", select=False)
    assert own.read_text() == "sk-work\n"
    # A configuration that cannot be saved keeps the key in use.
    config_path.parent.chmod(0o500)
    try:
        with pytest.raises(OSError):
            configure.save_key(config_path, "openai-api", "sk-newer")
    finally:
        config_path.parent.chmod(0o700)
    assert credential_path("openai-api").read_text() == "sk-new\n"
    assert sorted(p.name for p in folder.iterdir()) == ["openai-api", "openai-api-work"]


@pytest.mark.asyncio
async def test_a_refused_key_saves_nothing_and_hides_the_response(config_path, monkeypatch):
    async with mistral(monkeypatch, accept=False):
        with pytest.raises(RuntimeError) as error:
            await configure.check_key(load(config_path), "voxtral-api", "sk-test")
    assert "sk-test" not in str(error.value)
    assert not credential_path("voxtral-api").exists()
    assert not config_path.exists()
    with pytest.raises(ValueError):
        await configure.check_key(load(config_path), "voxtral-api", "two words")


def test_selections_write_the_settings_the_cli_writes(config_path):
    choice = configure.choice_by_id("small-cpu")
    configure.select_choice(config_path, choice)
    config = load(config_path)
    assert config.backend == "qwen-local"
    assert models.choice_for(config.options("qwen-local")) == choice
    configure.select_backend(config_path, "openai-api")
    configure.set_microphone(config_path, "alsa_input.usb-mic")
    config = load(config_path)
    assert (config.backend, config.microphone) == ("openai-api", "alsa_input.usb-mic")
    # The local setup stays for when the user switches back.
    assert models.choice_for(config.options("qwen-local")) == choice


def test_recognition_needs_a_model_or_a_key(config_path, tmp_path, monkeypatch):
    worker = tmp_path / "qwen-live-worker"
    worker.write_text("")
    monkeypatch.setenv("VOXMASQ_QWEN_WORKER", str(worker))
    configure.select_choice(config_path, configure.choice_by_id("small-gpu"))
    state = firstrun.recognition(load(config_path))
    assert (state.ready, state.problem) == (False, "model")
    models.path("0.6b").mkdir(parents=True)
    assert firstrun.recognition(load(config_path)).ready
    configure.select_backend(config_path, "openai-api")
    assert firstrun.recognition(load(config_path)).problem == "key"
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    assert firstrun.recognition(load(config_path)).ready
    monkeypatch.delenv("VOXMASQ_QWEN_WORKER")
    configure.select_backend(config_path, "qwen-local")
    assert firstrun.recognition(load(config_path)).problem == "worker"


def test_correction_checks_only_apply_to_the_tested_config_engine_and_model(
    config_path, monkeypatch
):
    monkeypatch.setenv("XDG_STATE_HOME", str(config_path.parent / "state"))
    firstrun.remember_check(config_path, "pi", "provider/example", False)
    unknown = firstrun.CorrectionCheck()
    assert firstrun.last_check(config_path, "pi", "provider/example").failed
    assert firstrun.last_check(config_path, "pi", "provider/other") == unknown
    assert firstrun.last_check(config_path, "codex", "provider/example") == unknown
    assert (
        firstrun.last_check(config_path.with_name("other.toml"), "pi", "provider/example")
        == unknown
    )
    (firstrun.state_dir() / "correction-check.json").write_text("broken")
    assert firstrun.last_check(config_path, "pi", "provider/example") == unknown


def test_upgrade_recognizes_relative_and_symlinked_config_paths(config_path, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    firstrun.state_dir().mkdir(parents=True)
    (firstrun.state_dir() / "first-run-done").touch()
    config_path.touch()
    monkeypatch.chdir(tmp_path)
    link = Path("alias.toml")
    link.symlink_to(config_path)
    default = ("pi", ENGINES["pi"][0])
    assert firstrun.last_check(link, *default).established
    assert firstrun.last_check(config_path.relative_to(tmp_path), *default).established
    assert not firstrun.last_check(Path("other.toml"), *default).established


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [RuntimeError, ValueError, OSError, client.Error])
async def test_cli_check_records_a_refusal_and_preserves_the_error(config_path, monkeypatch, error):
    monkeypatch.setenv("XDG_STATE_HOME", str(config_path.parent / "state"))
    config = Config(correction={"engine": "claude", "model": "sonnet", "enabled": False})
    checked = (config_path, "claude", "sonnet")
    firstrun.remember_check(*checked, True)
    monkeypatch.setattr(cli, "run_correction", AsyncMock(side_effect=error("refused")))
    with pytest.raises(error, match="refused"):
        await cli.check_correction(config, config_path)
    assert firstrun.last_check(*checked).failed
    assert not config.corrector()
    assert not config_path.exists()


@pytest.mark.parametrize("verified", [True, False])
def test_failure_warning_expires_without_changing_setup(config_path, monkeypatch, verified):
    monkeypatch.setenv("XDG_STATE_HOME", str(config_path.parent / "state"))
    now = 10000
    monkeypatch.setattr(firstrun.time, "time", lambda: now)
    checked = (config_path, "pi", ENGINES["pi"][0])
    if verified:
        firstrun.remember_check(*checked, True)
    firstrun.remember_check(*checked, False)
    assert firstrun.last_check(*checked) == firstrun.CorrectionCheck(verified, failed=True)
    now += firstrun.CHECK_WARNING_SECONDS
    assert firstrun.last_check(*checked) == firstrun.CorrectionCheck(verified, failed=False)


def test_keymasq_needs_a_holdable_input_even_without_a_profile_file(config_path):
    root = config_path.parents[1] / "keymasq"
    (root / "hardware").mkdir(parents=True)
    hardware = root / "hardware/mouse.toml"
    hardware.write_text('[[hardware.layout.buttons]]\nid = "up"\ntype = "wheel"\n')
    assert not firstrun.keymasq_setup().device
    hardware.write_text('[[hardware.layout.buttons]]\nid = "btn_side"\n')
    assert firstrun.keymasq_setup().device


def test_model_recommendations_follow_the_catalog():
    listing = {
        "models": [
            {"id": name} for name in ("sonnet", "gpt-6.2-terra", "gpt-6.10-terra", "gpt-7.1-sol")
        ]
    }
    assert firstrun.suggested_model("codex", listing) == "gpt-6.10-terra"
    assert firstrun.suggested_model("claude", listing) == "sonnet"
    options = [
        {"id": "custom/alias", "name": "DeepSeek V4.1 Flash"},
        {"id": "other/deepseek-v4-1-flash-1017", "name": "Custom"},
        {"id": "a/routers/deepseek-v4p1-flash-1017-ultrafast", "name": "Fast"},
    ]
    other = [
        {"id": "b/deepseek-v4.1-flash:batch", "name": "DeepSeek V4.1 Flash"},
        {"id": "b/deepseek-v4.1-flash", "name": "Saved", "listed": False},
        {"id": "c/deepseek-v4-flash", "name": "DeepSeek V4 Flash"},
        {"id": "d/deepseek-v4.1-pro", "name": "DeepSeek V4.1 Pro"},
    ]
    assert firstrun.deepseek_models({"models": options + other}) == options


OURS = {"loaded_from": "/u/voxmasq.service", "managed": True, "current": True}
PACKAGE = {"loaded_from": "/usr/lib/systemd/user/voxmasq.service", "managed": False}


@pytest.mark.parametrize(
    ("daemon", "report", "reached", "expected"),
    [
        ("running", {**OURS, "active": "active"}, True, ("running", None)),
        ("running", {**OURS, "active": "inactive"}, True, ("outside", None)),
        ("running", {**OURS, "current": False, "active": "active"}, True, ("outdated", "install")),
        ("running", {}, False, ("running", None)),
        ("not_running", {}, False, ("no_systemd", None)),
        ("not_running", {"loaded_from": None, "active": "inactive"}, True, ("missing", "install")),
        ("not_running", {**PACKAGE, "active": "inactive"}, True, ("stopped", "start")),
        ("not_running", {**PACKAGE, "active": "failed"}, True, ("failed", "start")),
        ("not_running", {**PACKAGE, "active": "activating"}, True, ("starting", None)),
        ("not_running", {**PACKAGE, "active": "active"}, True, ("starting", "restart")),
        # Our unit runs a voxmasq that moved or was replaced: written again.
        (
            "not_running",
            {**OURS, "current": False, "active": "failed"},
            True,
            ("stopped", "install"),
        ),
        ("mismatch", {**OURS, "current": False, "active": "active"}, True, ("mismatch", "install")),
        ("mismatch", {**PACKAGE, "active": "active"}, True, ("mismatch", "restart")),
        ("mismatch", {**PACKAGE, "active": "inactive"}, True, ("foreign", None)),
    ],
)
def test_what_the_service_needs(daemon, report, reached, expected):
    decision = firstrun.service(daemon, report, reached)
    assert (decision.state, decision.action) == expected


def test_correction_reports_which_engines_are_installed(tmp_path, monkeypatch):
    from voxmasq import health
    from voxmasq.config import Config

    folder = tmp_path / "bin"
    folder.mkdir()
    for program in (folder / "claude", tmp_path / "my-pi"):
        program.write_text("#!/bin/sh\n")
        program.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    # The engine in use is looked up by its configured command, the others by name.
    report = health.correction(
        Config(correction={"engine": "pi", "command": str(tmp_path / "my-pi")})
    )
    assert {name: engine["found"] for name, engine in report["engines"].items()} == {
        "pi": True,
        "claude": True,
        "codex": False,
    }
    assert report["found"] and report["engines"]["pi"]["path"] == str(tmp_path / "my-pi")


@pytest.mark.parametrize(
    ("engine", "model", "applies"),
    [
        ("codex", "gpt-6.1-sol", True),
        ("pi", "openai-codex/gpt-6.1-sol", True),
        ("pi", "openai/gpt-6.1-sol", True),
        ("pi", "anthropic/claude-sonnet-5-5", False),
        ("claude", "claude-sonnet-5-5", False),
    ],
)
def test_speed_is_offered_where_it_reaches_openai(engine, model, applies):
    assert configure.speed_applies(engine, model) is applies


@pytest.mark.parametrize(
    ("modifiers", "key", "text"),
    [
        (["shift"], "Insert", "shift+insert"),
        (["shift", "ctrl"], "V", "ctrl+shift+v"),
        (["ctrl"], "Return", "ctrl+enter"),
        (["ctrl"], "Control_L", None),
        ([], "v", None),
    ],
)
def test_a_pressed_paste_shortcut_reads_as_keymasq_writes_it(modifiers, key, text):
    assert configure.shortcut_text(modifiers, key) == text


def private(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o600)
    return path


def test_removing_a_key_deletes_what_voxmasq_saved(config_path):
    staged = private(credential_path("voxtral-api").with_name("voxtral-api-" + "1" * 32), "sk-a")
    default = private(credential_path("voxtral-api"), "sk-b")
    config_path.write_text(
        f'backend = "qwen-local"\n\n[backends.voxtral-api]\n# Mine\nregion = "eu"\n'
        f'api_key_file = "{staged}"\n'
    )
    configure.remove_key(config_path, "voxtral-api")
    assert not staged.exists() and not default.exists()
    config = load(config_path)
    assert not configure.has_key(config, "voxtral-api")
    assert config.options("voxtral-api")["region"] == "eu"
    assert "# Mine" in config_path.read_text()
    with pytest.raises(ValueError, match="No key is saved"):
        configure.remove_key(config_path, "voxtral-api")


def test_the_key_in_use_is_removed_only_on_purpose(config_path, monkeypatch):
    key = private(credential_path("voxtral-api"), "sk-a")
    configure.select_backend(config_path, "voxtral-api")
    # A key in this environment may not reach the daemon, so it changes nothing.
    monkeypatch.setenv("MISTRAL_API_KEY", "sk-env")
    with pytest.raises(ValueError, match="transcribes with Mistral now"):
        configure.remove_key(config_path, "voxtral-api")
    assert key.exists()
    monkeypatch.delenv("MISTRAL_API_KEY")
    configure.remove_key(config_path, "voxtral-api", force=True)
    assert not key.exists()
    # The selection stays, and the status says what is missing.
    assert firstrun.recognition(load(config_path)).problem == "key"


def test_a_key_voxmasq_did_not_write_stays(config_path, tmp_path, monkeypatch):
    own = private(tmp_path / "my-key", "sk-mine")
    config_path.write_text(f'[backends.voxtral-api]\napi_key_file = "{own}"\n')
    with pytest.raises(ValueError, match="Voxmasq did not write"):
        configure.remove_key(config_path, "voxtral-api")
    assert own.exists()
    config_path.write_text("")
    monkeypatch.setenv("MISTRAL_API_KEY", "sk-env")
    with pytest.raises(ValueError, match="MISTRAL_API_KEY in the environment"):
        configure.remove_key(config_path, "voxtral-api")


def test_changing_a_backend_setting_keeps_the_others_as_written(config_path):
    config_path.write_text(
        '[backends.vercel-api]\nchunk_ms = 80 # mine\nmodel = "spacexai/grok-stt"\n'
    )
    configure.change_backend(
        config_path, "vercel-api", model="microsoft/mai-transcribe-2-streaming"
    )
    text = config_path.read_text()
    # A changed setting at its default is left out, an unchanged one stays.
    assert "model" not in text
    assert "chunk_ms = 80 # mine" in text


@pytest.mark.asyncio
async def test_backend_list_names_each_model_and_key(config_path, monkeypatch, capsys):
    from voxmasq import cli
    from voxmasq.backends import BACKENDS

    for spec in BACKENDS.values():
        if spec.api_key_env:
            monkeypatch.delenv(spec.api_key_env, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    config_path.write_text(
        'backend = "openai-api"\n\n[backends.vercel-api]\nmodel = "spacexai/grok-stt"\n'
    )
    args = cli.parser().parse_args(["--config", str(config_path), "backend", "list", "--json"])
    assert await cli.dispatch(args) == 0
    rows = {row["name"]: row for row in json.loads(capsys.readouterr().out)}
    for name, spec in BACKENDS.items():
        assert rows[name]["model"], f"{name} names no model"
        assert rows[name]["provider"] == (spec.provider or None)
    assert (rows["openai-api"]["key"], rows["openai-api"]["in_use"]) == (True, True)
    assert (rows["voxtral-api"]["key"], rows["voxtral-api"]["in_use"]) == (False, False)
    # A model other than the default is shown by its ID, which the catalog names.
    assert rows["vercel-api"]["model"] == rows["vercel-api"]["model_id"] == "spacexai/grok-stt"
    args = cli.parser().parse_args(["--config", str(config_path), "backend", "list"])
    assert await cli.dispatch(args) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "openai-api: GPT Live Transcribe, hosted by OpenAI, key saved (in use)" in lines
