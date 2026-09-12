import os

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
        keymasq={"ordered": False},
        notifications={"enabled": False},
    )
    path = tmp_path / "config.toml"
    save(config, path)
    assert load(path) == config
    assert path.stat().st_mode & 0o777 == 0o600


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
    ],
)
def test_invalid_settings_are_rejected(config):
    with pytest.raises(ValueError):
        config.validate()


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
async def test_doctor_checks_vulkan_for_local_backend(code, monkeypatch, tmp_path, capsys):
    import asyncio
    import json
    from argparse import Namespace

    from voxmasq.cli import dispatch

    monkeypatch.setenv("VOXMASQ_MODEL", "/model.gguf")
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    calls = []

    class Process:
        returncode = None

        async def communicate(self):
            self.returncode = code
            return b"", b"no vulkan" if code else b""

    async def spawn(*args, **kwargs):
        calls.append(args)
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    path = tmp_path / "config.toml"
    save(Config(backend="voxtral-local", output="stdout"), path)
    assert await dispatch(Namespace(command="doctor", config=path)) == (0 if code == 0 else 1)
    assert calls[0][:2] == ("voxtral-live-worker", "--check-vulkan")
    checks = json.loads(capsys.readouterr().out)["checks"]
    assert checks["vulkan"] == (code == 0)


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
@pytest.mark.parametrize(
    "name, valid", [("mic.one", True), ("auto", True), ("missing", False)]
)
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
