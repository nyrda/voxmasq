import os

import pytest

from voxmasq.config import Config, api_key, atomic_write, load, save


def test_generic_backend_config_roundtrip(tmp_path):
    config = Config(
        backend="voxtral-api",
        backends={
            "voxtral-local": {"chunk_ms": 320, "idle_timeout_seconds": 0},
            "voxtral-api": {"api_key_file": "/private/key"},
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
