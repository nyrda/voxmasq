import asyncio

import pytest

from voxmasq import daemon
from voxmasq.backends import BackendSpec
from voxmasq.config import Config, load


class FakeBackend:
    def __init__(self):
        self.ready = True
        self.closed = False

    def validate(self):
        pass

    async def prepare(self):
        self.ready = True

    async def close(self):
        self.ready = False
        self.closed = True


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(BackendSpec, "create", lambda spec, config: FakeBackend())
    d = daemon.Daemon(Config(output="stdout"), tmp_path / "config.toml")
    d.state = "idle"
    return d


@pytest.mark.asyncio
async def test_repeated_start_and_stop_no_surprise_recording(app, monkeypatch):
    flushing = asyncio.Event()
    release = asyncio.Event()

    async def recording(config, backend, stop, state):
        state("recording")
        await stop.wait()
        state("flushing")
        flushing.set()
        await release.wait()
        return {}

    monkeypatch.setattr(daemon, "record", recording)
    first = await app.command({"command": "start"})
    await asyncio.sleep(0)
    second = await app.command({"command": "start"})
    assert first["recording_id"] == second["recording_id"]
    await app.command({"command": "stop"})
    await flushing.wait()
    await app.command({"command": "toggle"})
    with pytest.raises(RuntimeError, match="finishing"):
        await app.command({"command": "start"})
    with pytest.raises(RuntimeError, match="Stop"):
        await app.command({"command": "backend", "backend": "voxtral-api"})
    release.set()
    await app.active
    assert app.state == "idle"


@pytest.mark.asyncio
async def test_stop_before_start_task_runs_is_safe(app):
    await app.command({"command": "start"})
    response = await app.command({"command": "stop"})
    assert response["state"] == "idle"
    assert app.active.done()


@pytest.mark.asyncio
async def test_switch_releases_old_backend_and_persists(app):
    old = app.backend
    await app.command({"command": "backend", "backend": "voxtral-api"})
    assert old.closed
    assert app.backend is not old
    assert app.state == "idle"
    assert load(app.path).backend == "voxtral-api"


@pytest.mark.asyncio
async def test_wait_does_not_block_cancellation(app, monkeypatch):
    async def recording(config, backend, stop, state):
        state("recording")
        await asyncio.Event().wait()

    monkeypatch.setattr(daemon, "record", recording)
    response = await app.command({"command": "start"})
    await asyncio.sleep(0)
    waiter = asyncio.create_task(app.wait_for_command({"command": "stop", "timeout": 2}, response))
    await app.command({"command": "cancel"})
    assert (await asyncio.wait_for(waiter, 1))["last_result"]["status"] == "cancelled"
