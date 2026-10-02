import os
import tomllib

import pytest

from voxmasq.config import Config, api_key, atomic_write, load, save


def test_generic_backend_config_roundtrip(tmp_path):
    config = Config(
        backend="voxtral-api",
        backends={
            "voxtral-local": {
                "chunk_ms": 320,
                "idle_timeout_seconds": 0,
                "transcription_delay_ms": 240,
            },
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
    path = tmp_path / "config.toml"
    save(config, path)
    assert load(path) == config
    assert path.stat().st_mode & 0o777 == 0o600
    # Instructions live only in their own files.
    assert "instructions" not in tomllib.loads(path.read_text())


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
        Config(backends={"voxtral-local": {"idle_timeout_seconds": -1}}),
        Config(backends={"voxtral-local": {"threads": 0}}),
        Config(notifications={"enabled": "yes"}),
        Config(notifications={"unknown": True}),
        Config(notifications=False),
        Config(backends={"voxtral-api": {"api_key": "never-store-inline"}}),
        Config(backends={"voxtral-local": {"threads": True}}),
        Config(keymasq={"ordered": "yes"}),
        Config(backends={"voxtral-local": {"chunk_ms": 17}}),
        Config(keymasq={"insert": "stream"}),
        Config(keymasq={"paste_shortcut": "<shortcut:ctrl+v>"}),
        Config(correction={"engine": "openai"}),
        Config(correction={"reasoning": "max"}),
        Config(correction={"engine": "claude", "reasoning": "off"}),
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
        # Custom instructions need phrases; built-ins keep theirs.
        Config(instructions={"guild": {"at": "start", "before": "<macro:G>"}}),
        # Phrases must identify one instruction at their edge.
        Config(instructions={"over": {"say": ["Send"], "at": "end", "after": "<enter>"}}),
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


@pytest.mark.parametrize("delay", [80, 160, 240, 320, 480, 1200, 2400])
def test_local_transcription_delay(delay):
    config = Config(backends={"voxtral-local": {"transcription_delay_ms": delay}})
    assert config.validate().options()["transcription_delay_ms"] == delay
    assert Config().options()["transcription_delay_ms"] == 480


@pytest.mark.parametrize("delay", [0, -80, 81, 1280, 2320, 2480, True, "240"])
def test_invalid_transcription_delay(delay):
    with pytest.raises(ValueError):
        Config(backends={"voxtral-local": {"transcription_delay_ms": delay}}).validate()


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
@pytest.mark.parametrize("code", [0, 1])
@pytest.mark.parametrize(
    "backend,model,worker,flag,check",
    [
        ("voxtral-local", "VOXMASQ_MODEL", "voxtral-live-worker", "--check-vulkan", "vulkan"),
        ("qwen-local", "VOXMASQ_QWEN_MODEL", "qwen-live-worker", "--check-rocm", "rocm"),
    ],
)
async def test_doctor_checks_gpu_for_local_backends(
    code, backend, model, worker, flag, check, monkeypatch, tmp_path, capsys
):
    import asyncio
    import json
    from argparse import Namespace

    from voxmasq.cli import dispatch

    monkeypatch.setenv(model, "/model")
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    calls = []

    class Process:
        returncode = None

        async def communicate(self):
            self.returncode = code
            return b"", b"no gpu" if code else b""

    async def spawn(*args, **kwargs):
        calls.append(args)
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    path = tmp_path / "config.toml"
    save(Config(backend=backend, output="stdout"), path)
    assert await dispatch(Namespace(command="doctor", config=path)) == (0 if code == 0 else 1)
    assert calls[0][:2] == (worker, flag)
    checks = json.loads(capsys.readouterr().out)["checks"]
    assert checks[check] == (code == 0)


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
