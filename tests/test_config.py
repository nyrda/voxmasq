import os
import shutil
import tomllib

import pytest

from voxmasq import config as settings
from voxmasq.config import Config, api_key, atomic_write, load, save


def test_generic_backend_config_roundtrip(tmp_path):
    config = Config(
        backend="voxtral-api",
        backends={
            "qwen-local": {"chunk_ms": 320, "idle_timeout_seconds": 0},
            "voxtral-api": {"api_key_file": "/private/key"},
            "muse-api": {"api_key_file": "/private/meta-key", "sample_rate": 24000},
        },
        keymasq={"ordered": False, "insert": "clipboard", "paste_shortcut": "ctrl+shift+v"},
        notifications={"enabled": False},
        correction={"engine": "claude", "reasoning": "medium"},
        overlay={"style": "wave", "position": "top", "margin": 24},
        instructions={
            "guild": {"say": ["guild chat"], "at": "start", "before": "<macro:G>", "insert": "type"}
        },
    )
    folder = tmp_path / "instructions"
    folder.mkdir()
    (folder / "guild.toml").write_text(
        'say = ["guild chat"]\nat = "start"\nbefore = "<macro:G>"\ninsert = "type"\n'
    )
    # An existing modifiers folder is used as it is, even when empty.
    (tmp_path / "modifiers").mkdir()
    path = tmp_path / "config.toml"
    save(config, path)
    assert load(path) == config
    assert path.stat().st_mode & 0o777 == 0o600
    # Instructions live only in their own files.
    assert "instructions" not in tomllib.loads(path.read_text())


def test_absent_modifiers_folder_starts_with_editable_defaults(tmp_path, monkeypatch):
    # Packaged files are read-only, as in the Nix store.
    packaged = tmp_path / "packaged"
    shutil.copytree(settings.DEFAULT_MODIFIERS, packaged)
    for file in packaged.iterdir():
        file.chmod(0o444)
    monkeypatch.setattr(settings, "DEFAULT_MODIFIERS", packaged)
    path = tmp_path / "home" / "config.toml"
    folder = path.parent / "modifiers"
    defaults = {"translate", "clean-up", "path", "address"}
    assert set(load(path).modifiers) == defaults
    # The copies belong to the user: deleted ones stay deleted, until the folder goes.
    assert all(file.stat().st_mode & 0o200 for file in folder.iterdir())
    (folder / "path.toml").unlink()
    assert set(load(path).modifiers) == defaults - {"path"}
    for file in folder.iterdir():
        file.unlink()
    assert load(path).modifiers == {}
    shutil.rmtree(folder)
    assert set(load(path).modifiers) == defaults
    # A configuration folder that cannot be written still gets the defaults.
    shutil.rmtree(folder)
    path.parent.chmod(0o500)
    try:
        assert set(load(path).modifiers) == defaults
    finally:
        path.parent.chmod(0o700)
    assert not folder.exists()


def test_default_modifiers_leave_out_what_instructions_already_use(tmp_path):
    folder = tmp_path / "instructions"
    folder.mkdir()
    (folder / "path.toml").write_text('say = ["go to"]\nat = "start"\nbefore = "x"\n')
    (folder / "web.toml").write_text('say = ["address"]\nat = "start"\nbefore = "x"\n')
    # A configuration that worked before modifiers still loads.
    assert set(load(tmp_path / "config.toml").modifiers) == {"translate", "clean-up"}
    assert {file.stem for file in (tmp_path / "modifiers").iterdir()} == {"translate", "clean-up"}


@pytest.mark.parametrize(
    ("name", "text", "error"),
    [
        ("config.toml", '[instructions.send]\nsay = ["over"]\n', "Unknown top-level"),
        ("instructions/guild.toml", "say = [", "guild.toml"),
    ],
)
def test_misplaced_or_invalid_instructions_are_rejected(tmp_path, name, text, error):
    path = tmp_path / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    with pytest.raises(ValueError, match=error):
        load(tmp_path / "config.toml")


@pytest.mark.parametrize(
    "config",
    [
        Config(backend="unknown"),
        Config(backends={"qwen-local": {"idle_timeout_seconds": -1}}),
        Config(notifications={"enabled": "yes"}),
        Config(notifications={"unknown": True}),
        Config(notifications=False),
        Config(backends={"voxtral-api": {"api_key": "never-store-inline"}}),
        Config(keymasq={"ordered": "yes"}),
        Config(backends={"qwen-local": {"chunk_ms": 17}}),
        Config(keymasq={"insert": "stream"}),
        Config(keymasq={"paste_shortcut": "<shortcut:ctrl+v>"}),
        Config(correction={"engine": "openai"}),
        Config(correction={"reasoning": "max"}),
        Config(correction={"engine": "claude", "reasoning": "off"}),
        Config(correction={"engine": "codex", "reasoning": "minimal"}),
        Config(correction={"speed": "ludicrous"}),
        Config(correction={"timeout_seconds": 0}),
        Config(correction={"batch_seconds": -1}),
        Config(overlay={"style": "banner"}),
        Config(overlay={"position": "left"}),
        Config(instructions={"guild": {"say": ["guild chat"], "before": "<macro:G>"}}),
        Config(instructions={"guild": {"say": ["guild chat"], "at": "start"}}),
        Config(instructions={"guild": {"say": ["guild chat"], "at": "start", "after": "a\nb"}}),
        Config(instructions={"guild chat": {"say": ["guild"], "at": "start", "before": "x"}}),
        Config(instructions={"send": {"keys": "<enter>"}}),
        Config(instructions={"send": {"insert": "print"}}),
        Config(instructions={"send": {"say": ["!"]}}),
        # Controls must not combine with the dictated text or the next control.
        Config(instructions={"guild": {"say": ["guild chat"], "at": "start", "before": "<"}}),
        Config(instructions={"send": {"after": "x\\"}}),
        Config(instructions={"send": {"paste_shortcut": "<ctrl+v>"}}),
        Config(instructions={"send": {"paste_shortcut": "ctrl+"}}),
        Config(keymasq={"paste_shortcut": "v"}),
        Config(instructions={"send": {"paste_settle_ms": -1}}),
        # Instructions without phrases can still be chosen at start, so they are checked.
        Config(instructions={"guild": {"say": [], "at": "start", "before": "<"}}),
        # Custom instructions need phrases; built-ins keep theirs.
        Config(instructions={"guild": {"at": "start", "before": "<macro:G>"}}),
        # Phrases must identify one instruction at their edge.
        Config(instructions={"over": {"say": ["Send"], "at": "end", "after": "<enter>"}}),
        # Modifiers need a rule, and a name and start phrases of their own.
        Config(modifiers={"polish": {"say": ["polish"]}}),
        Config(modifiers={"polish": {"say": ["polish"], "prompt": "Polish it.", "at": "end"}}),
        Config(modifiers={"send": {"say": ["polish"], "prompt": "Polish it."}}),
        Config(modifiers={"polish": {"say": ["copy"], "prompt": "Polish it."}}),
        # A slot matches any word, so these two phrases match the same words.
        Config(
            instructions={"en": {"say": ["translate to English"], "at": "start", "before": "x"}},
            modifiers={"translate": {"say": ["translate to {language}"], "prompt": "Translate."}},
        ),
    ],
)
def test_invalid_settings_are_rejected(config):
    with pytest.raises(ValueError):
        config.validate()


def test_instruction_overrides_keep_builtin_effects():
    config = Config(
        instructions={"send": {"say": ["over"]}, "copy": {"say": []}, "type": {"insert": "paste"}}
    ).validate()
    catalog = config.corrector()["instructions"]
    assert catalog["send"] == {"say": ["over"], "at": "end", "after": "<enter>"}
    assert catalog["type"]["say"] == ["type", "type out"]
    assert "copy" not in catalog


def test_private_credentials_and_environment_override(tmp_path, monkeypatch):
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    path = tmp_path / "key"
    atomic_write(path, "test-file-value\n")
    opts = {"api_key_file": str(path)}
    assert api_key(opts) == "test-file-value"
    os.chmod(path, 0o644)
    with pytest.raises(ValueError, match="chmod 600"):
        api_key(opts)
    monkeypatch.setenv("MISTRAL_API_KEY", "test-env-value")
    assert api_key(opts) == "test-env-value"


def test_muse_credentials_are_separate_from_mistral(tmp_path, monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "mistral-only")
    monkeypatch.delenv("META_API_KEY", raising=False)
    options = {"api_key_file": str(tmp_path / "meta-key")}
    with pytest.raises(ValueError, match="configure muse-api"):
        api_key(options, "muse-api")
    atomic_write(options["api_key_file"], "meta-file-key\n")
    assert api_key(options, "muse-api") == "meta-file-key"
    monkeypatch.setenv("META_API_KEY", "meta-env-key")
    assert api_key(options, "muse-api") == "meta-env-key"
    assert api_key(options) == "mistral-only"


def test_muse_configuration_fields():
    from voxmasq.cli import configure_fields

    config = Config(backend="muse-api")
    assert config.options()["sample_rate"] == 24000
    assert config.options()["chunk_ms"] == 80
    assert config.options()["api_key_file"].endswith("/credentials/muse-api")
    configure_fields(config, "muse-api", [("sample_rate", "16000"), ("chunk_ms", "160")])
    assert config.options()["sample_rate"] == 16000
    assert config.options()["chunk_ms"] == 160


@pytest.mark.parametrize("field, value", [("sample_rate", 44100), ("chunk_ms", 40)])
def test_invalid_muse_audio_settings(field, value):
    with pytest.raises(ValueError):
        Config(backends={"muse-api": {field: value}}).validate()


@pytest.mark.asyncio
async def test_doctor_reads_actual_keymasq_connection_field(tmp_path, monkeypatch, capsys):
    import asyncio
    import json
    from argparse import Namespace

    from voxmasq.cli import dispatch

    monkeypatch.setenv("MISTRAL_API_KEY", "test-only")
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    socket = tmp_path / "session.sock"
    requests = []

    async def session(reader, writer):
        requests.append(json.loads(await reader.readline()))
        writer.write(b'{"status":"ok","keymasqd_connected":true}\n')
        await writer.drain()
        await reader.read()
        writer.close()

    config = Config(backend="voxtral-api", keymasq={"session_socket": str(socket)})
    path = tmp_path / "config.toml"
    save(config, path)
    server = await asyncio.start_unix_server(session, path=socket)
    async with server:
        assert await dispatch(Namespace(command="doctor", config=path)) == 0
    assert requests == [{"command": "get_status"}]
    assert json.loads(capsys.readouterr().out)["checks"]["keymasq"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "gpu, installed, options, code, report",
    [
        # auto: 1.7B on a GPU, 0.6B on the CPU.
        (True, ["1.7b"], {}, 0, {"device": "gpu", "model": "1.7b"}),
        (False, ["1.7b", "0.6b"], {}, 0, {"device": "cpu", "model": "0.6b"}),
        # Only 1.7B and no GPU: 1.7B lags on the CPU, so auto does not pick it.
        (False, ["1.7b"], {}, 1, {"error": "the CPU needs Qwen3-ASR 0.6B"}),
        (False, ["1.7b"], {"device": "gpu"}, 1, {"error": "No supported GPU available"}),
        # Explicit settings win over what the GPU check finds.
        (True, ["1.7b"], {"device": "cpu", "model": "1.7b"}, 0, {"device": "cpu"}),
        (True, ["1.7b"], {"model": "0.6b"}, 1, {"error": "Qwen3-ASR 0.6B is not installed"}),
    ],
)
async def test_doctor_reports_the_local_device_and_model(
    gpu, installed, options, code, report, monkeypatch, tmp_path, capsys
):
    import json
    import sys
    from argparse import Namespace

    from voxmasq.cli import dispatch

    worker = tmp_path / "bin" / "qwen-live-worker"
    worker.parent.mkdir()
    worker.write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"assert sys.argv[1:] == ['--check-gpu']\n"
        f"sys.stderr.write('No supported GPU available\\n')\nsys.exit({0 if gpu else 1})\n"
    )
    worker.chmod(0o755)
    for model in installed:
        (tmp_path / "models" / model).mkdir(parents=True)
    monkeypatch.setenv("PATH", f"{worker.parent}:{os.environ['PATH']}")
    monkeypatch.setenv("VOXMASQ_QWEN_MODELS", str(tmp_path / "models"))
    which = shutil.which
    monkeypatch.setattr(
        "shutil.which", lambda name: which(name) if name == worker.name else "/tool/" + name
    )
    path = tmp_path / "config.toml"
    save(Config(backend="qwen-local", output="stdout", backends={"qwen-local": options}), path)
    assert await dispatch(Namespace(command="doctor", config=path)) == code
    printed = json.loads(capsys.readouterr().out)
    for key, value in report.items():
        assert value in printed[key]


@pytest.mark.asyncio
async def test_doctor_reports_configuration_failure(monkeypatch, tmp_path, capsys):
    import json
    from argparse import Namespace

    from voxmasq.cli import dispatch

    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    path = tmp_path / "config.toml"
    save(Config(backend="voxtral-api", output="stdout"), path)
    assert await dispatch(Namespace(command="doctor", config=path)) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["backend"] == "voxtral-api"
    assert report["checks"]["configuration"] is False
    assert report["error"]


@pytest.mark.asyncio
async def test_doctor_reports_keymasq_unavailable(monkeypatch, tmp_path, capsys):
    import json
    from argparse import Namespace

    from voxmasq.cli import dispatch

    monkeypatch.setenv("MISTRAL_API_KEY", "test-only")
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    path = tmp_path / "config.toml"
    save(
        Config(
            backend="voxtral-api",
            keymasq={"session_socket": str(tmp_path / "missing.sock")},
        ),
        path,
    )
    assert await dispatch(Namespace(command="doctor", config=path)) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["checks"]["keymasq"] is False
    assert report["checks"]["configuration"] is True
    assert report["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name, valid", [("mic.one", True), ("auto", True), ("missing", False)])
async def test_microphone_set_validates_against_pw_dump(name, valid, monkeypatch, tmp_path):
    from argparse import Namespace
    from unittest.mock import AsyncMock

    from voxmasq.cli import dispatch

    async def sources():
        return [{"name": "mic.one", "description": "Mic One"}]

    monkeypatch.setattr("voxmasq.cli.microphones", sources)
    applied = AsyncMock(return_value=0)
    monkeypatch.setattr("voxmasq.cli.apply_config", applied)
    args = Namespace(command="microphone", action="set", name=name, config=tmp_path / "c.toml")
    if valid:
        assert await dispatch(args) == 0
        applied.assert_awaited_once()
    else:
        with pytest.raises(ValueError, match="Unknown PipeWire source"):
            await dispatch(args)


@pytest.mark.asyncio
async def test_microphone_prompt_is_also_validated(monkeypatch, tmp_path):
    from argparse import Namespace
    from unittest.mock import AsyncMock

    from voxmasq.cli import dispatch

    monkeypatch.setattr(
        "voxmasq.cli.choose_microphone",
        AsyncMock(return_value=[{"name": "mic.two", "description": "Mic Two"}]),
    )
    monkeypatch.setattr("voxmasq.cli.prompt", lambda label, default: "mic.two")
    monkeypatch.setattr("voxmasq.cli.apply_config", AsyncMock(return_value=0))
    args = Namespace(command="microphone", action="set", name=None, config=tmp_path / "c.toml")
    assert await dispatch(args) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("running", [False, True])
async def test_configure_inactive_backend_without_selected_credentials(
    tmp_path, monkeypatch, running
):
    from voxmasq import cli
    from voxmasq.daemon import Daemon

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("VOXMASQ_DEFAULT_BACKEND", "voxtral-api")
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    monkeypatch.delenv("META_API_KEY", raising=False)
    path = tmp_path / "config.toml"
    key = tmp_path / "meta-key"
    atomic_write(key, "test-meta-key\n")
    app = Daemon(Config(backend="voxtral-api"), path)
    app.state = "error"
    app.error = "Missing Mistral credentials"
    original = app.backend

    async def control(request, **kwargs):
        return await app.command(request) if running else None

    monkeypatch.setattr(cli, "control", control)
    args = cli.parser().parse_args(
        [
            "--config",
            str(path),
            "backend",
            "configure",
            "muse-api",
            "--set",
            "api_key_file",
            str(key),
            "--set",
            "sample_rate",
            "16000",
        ]
    )
    assert await cli.dispatch(args) == 0
    saved = load(path)
    assert saved.backend == "voxtral-api"
    assert saved.options("muse-api")["sample_rate"] == 16000
    assert api_key(saved.options("muse-api"), "muse-api") == "test-meta-key"
    assert app.backend is original
    assert app.state == "error"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["busy", "saved", "lost_reply", "invalid", "save_failed"])
async def test_credentials_change_only_with_saved_configuration(tmp_path, monkeypatch, outcome):
    from voxmasq import cli
    from voxmasq.config import credential_path
    from voxmasq.daemon import Daemon

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("META_API_KEY", raising=False)
    path = tmp_path / "config.toml"
    old_key = credential_path("muse-api")
    atomic_write(old_key, "old-test-key\n")
    config = Config(backend="muse-api", notifications={"enabled": False})
    save(config, path)
    app = Daemon(config, path)
    app.state = "idle"
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("getpass.getpass", lambda label: "new-test-key")
    monkeypatch.setattr(
        cli, "prompt", lambda label, default: "999" if outcome == "invalid" else str(default)
    )

    async def control(request, **kwargs):
        assert old_key.read_text() == "old-test-key\n"
        if outcome == "busy":
            return {
                "status": "error",
                "message": "Stop the recording before changing configuration",
            }
        try:
            response = await app.command(request)
        except OSError as error:
            return {"status": "error", "message": str(error)}
        if outcome == "lost_reply":
            raise ConnectionError("Reply lost")
        return response

    monkeypatch.setattr(cli, "control", control)
    if outcome == "save_failed":

        def fail_save(*args):
            raise OSError("Cannot save configuration")

        monkeypatch.setattr("voxmasq.daemon.save", fail_save)
    args = cli.parser().parse_args(["--config", str(path), "backend", "configure", "muse-api"])
    if outcome in {"invalid", "lost_reply"}:
        with pytest.raises((ValueError, ConnectionError, OSError)):
            await cli.dispatch(args)
    else:
        assert await cli.dispatch(args) == (1 if outcome in {"busy", "save_failed"} else 0)
    saved = load(path)
    assert old_key.read_text() == "old-test-key\n"
    committed = outcome in {"saved", "lost_reply"}
    assert api_key(saved.options(), "muse-api") == ("new-test-key" if committed else "old-test-key")
    files = list(old_key.parent.iterdir())
    assert len(files) == (2 if committed else 1)
    assert all(file.stat().st_mode & 0o777 == 0o600 for file in files)


@pytest.mark.asyncio
@pytest.mark.parametrize("contents", ['backend = "typo"\n', "backend = [", "unknown = true\n"])
async def test_doctor_reports_invalid_config_as_json(tmp_path, capsys, contents):
    import json

    from voxmasq.cli import dispatch, parser

    path = tmp_path / "config.toml"
    path.write_text(contents)
    assert await dispatch(parser().parse_args(["--config", str(path), "doctor"])) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["backend"] is None
    assert report["checks"]["configuration"] is False
    assert report["error"]


TRANSLATE = {"say": ["translate to {language}"], "prompt": "Translate into {language}."}


def test_chosen_modifier_slots_are_filled_from_the_command_line():
    config, _ = Config(modifiers={"translate": TRANSLATE}).choose(
        ["translate:language=Brazilian Portuguese"]
    )
    entry = config.corrector()["modifiers"]["translate"]
    assert entry["prompt"] == "Translate into Brazilian Portuguese."
    assert entry["always"] is True


@pytest.mark.parametrize(
    "choice, error",
    [
        ("translate", "needs a value for each slot: --with translate:language=VALUE"),
        ("translate:tone=formal", "has no slot tone"),
        ("translate:language", "NAME:SLOT=VALUE"),
        ("translate:language=a\nb", "one short line"),
        ("send:language=English", "takes no values"),
    ],
)
def test_chosen_modifier_slots_are_checked(choice, error):
    with pytest.raises(ValueError, match=error):
        Config(modifiers={"translate": TRANSLATE}).choose([choice])
