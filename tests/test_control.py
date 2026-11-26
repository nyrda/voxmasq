"""The control socket as the CLI and the settings app use it, through voxmasq.client."""

import asyncio
import contextlib
import json
import time

import pytest

from voxmasq import client, daemon, models, recording
from voxmasq.backends import BackendSpec, Transcript
from voxmasq.config import Config, save


class Backend:
    """A recognizer that revises its draft with every audio chunk, then finishes."""

    ready = True

    def __init__(self):
        self.drafts = ["Hello there."]
        self.final = "Hello there. Send."

    def validate(self):
        pass

    async def prepare(self):
        pass

    async def begin(self, emit, terms=()):
        self.emit = emit
        self.sent = 0

    async def send(self, pcm):
        self.emit(Transcript(self.drafts[min(self.sent, len(self.drafts) - 1)], False))
        self.sent += 1

    async def finish(self):
        self.emit(Transcript(self.final, True))
        return {}

    async def cancel(self):
        pass

    async def close(self):
        pass


def microphone(chunks=1):
    async def frames(microphone, stop, chunk_ms, seconds, ready, **kwargs):
        ready()
        for _ in range(chunks):
            yield bytes(2560)
            await asyncio.sleep(0)
        await stop.wait()

    return frames


async def until(condition):
    async with asyncio.timeout(2):
        while not condition():
            await asyncio.sleep(0.005)


@contextlib.asynccontextmanager
async def serving(tmp_path, monkeypatch, backend=None, chunks=1, **settings):
    """A daemon on its real socket, recognizing with `backend`."""
    backend = backend or Backend()
    monkeypatch.setattr(BackendSpec, "create", lambda spec, config: backend)
    monkeypatch.setattr(recording, "frames", microphone(chunks))
    config = {
        "backend": "qwen-local",
        "notifications": {"enabled": False},
        "overlay": {"enabled": False},
        "keymasq": {"session_socket": str(tmp_path / "keymasq.sock")},
        **settings,
    }
    app = daemon.Daemon(Config(**config), tmp_path / "config.toml")
    save(app.config, app.path)
    task = asyncio.create_task(app.run())
    try:
        await until(lambda: app.state == "idle" and client.socket_path().exists())
        yield app
    finally:
        app.shutdown.set()
        await asyncio.wait_for(task, 5)


async def dictate():
    await client.request("start", wait=True, timeout=2)
    return await client.request("stop", wait=True, timeout=2)


class Events:
    """Collects a subscription's events in the background."""

    def __init__(self, subscription):
        self.subscription = subscription
        self.seen = []
        self.task = asyncio.create_task(self._collect())

    async def _collect(self):
        async for event in self.subscription:
            self.seen.append(event)

    async def next(self, kind, **fields):
        def found():
            return [
                e
                for e in self.seen
                if e["event"] == kind and all(e.get(k) == v for k, v in fields.items())
            ]

        await until(found)
        return found()[0]

    async def close(self):
        await self.subscription.close()
        await asyncio.gather(self.task, return_exceptions=True)


@pytest.mark.asyncio
async def test_health_reports_what_the_settings_app_shows(tmp_path, monkeypatch):
    async def keymasq(reader, writer):
        assert json.loads(await reader.readline())["command"] == "get_status"
        status = {"status": "ok", "keymasqd_connected": True, "version": "0.21.0"}
        # Keymasq's status also names windows; health passes none of it on.
        status["window"] = {"title": "private window title"}
        writer.write((json.dumps(status) + "\n").encode())
        await writer.drain()

    correction = {"command": "no-such-engine"}
    async with serving(tmp_path, monkeypatch, correction=correction) as app:
        report = await client.request("health")
        assert report["protocol"] == client.PROTOCOL and report["state"] == "idle"
        assert report["backend"]["name"] == "qwen-local"
        assert report["backend"]["status"] == "ready"
        assert report["correction"]["enabled"] and not report["correction"]["found"]
        assert "no-such-engine" in report["correction"]["error"]
        assert not report["keymasq"]["reachable"] and report["keymasq"]["error"]
        assert report["reload"]["ok"] and not report["capture"]
        assert report["config_path"] == str(app.path)
        # qwen-local has no model to load until one is downloaded.
        assert report["backend"]["model_installed"] is False
        assert not any(model["installed"] for model in report["backend"]["models"])
        models.path("0.6b").mkdir(parents=True)
        report = await client.request("health")
        assert report["backend"]["model_installed"] is True
        [small] = [model for model in report["backend"]["models"] if model["name"] == "0.6b"]
        assert small["installed"] and small["in_use"]
        server = await asyncio.start_unix_server(keymasq, path=str(tmp_path / "keymasq.sock"))
        async with server:
            report = await client.request("health")
        assert report["keymasq"]["connected"] and report["keymasq"]["version"] == "0.21.0"
        assert "private window title" not in json.dumps(report)


@pytest.mark.asyncio
async def test_clients_tell_a_missing_daemon_from_a_mismatch_and_a_refusal(tmp_path, monkeypatch):
    with pytest.raises(client.NotRunning):
        await client.request("status")
    assert await client.control({"command": "status"}, optional=True) is None
    async with serving(tmp_path, monkeypatch):
        reader, writer = await asyncio.open_unix_connection(str(client.socket_path()))
        writer.write(b'{"command": "status", "protocol": 999}\n')
        response = json.loads(await reader.readline())
        writer.close()
        assert response["code"] == "protocol" and response["protocol"] == client.PROTOCOL
        # A daemon of another protocol, or one from before protocols, is detected too.
        with pytest.raises(client.ProtocolMismatch):
            client.check({"status": "ok", "state": "idle"})
        with pytest.raises(client.Error) as refused:
            await client.request("start", **{"with": ["no-such-instruction"]})
        assert refused.value.code == "invalid" and "no-such-instruction" in str(refused.value)


@pytest.mark.asyncio
async def test_a_stalled_subscriber_is_dropped_without_delaying_dictation(tmp_path, monkeypatch):
    monkeypatch.setattr(daemon.Subscriber, "LIMIT", 4)
    backend = Backend()
    # Large drafts fill the stalled subscriber's socket, so its writes block.
    backend.drafts = [f"{n} " + "word " * 3000 for n in range(80)]
    backend.final = "done"
    settings = {"output": "stdout", "correction": {"enabled": False}}
    async with serving(tmp_path, monkeypatch, backend, chunks=80, **settings) as app:
        reader, writer = await asyncio.open_unix_connection(str(client.socket_path()))
        writer.write(b'{"command": "subscribe"}\n')
        await until(lambda: len(app.subscribers) == 1)
        events = Events(await client.subscribe())
        try:
            started = time.monotonic()
            await dictate()
            assert time.monotonic() - started < 1.5
            result = await events.next("result")
            assert result["status"] == "completed" and result["text"] == "done"
            # The stalled one was dropped and its connection closed; the reader stays.
            await until(lambda: len(app.subscribers) == 1)
            async with asyncio.timeout(2):
                while await reader.read(1 << 20):
                    pass
        finally:
            writer.close()
            await events.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ["keymasq", "stdout"])
async def test_captured_dictations_reach_only_the_capturing_client(
    tmp_path, monkeypatch, capsys, delivered, output
):
    async with serving(tmp_path, monkeypatch, output=output) as app:
        capturing = Events(await client.subscribe(capture=True))
        other = Events(await client.subscribe())
        try:
            with pytest.raises(client.Error) as taken:
                await client.subscribe(capture=True)
            assert taken.value.code == "capture_taken"
            await other.subscription.capture()
            assert (await other.next("error"))["code"] == "capture_taken"
            await dictate()
            result = await capturing.next("result")
            assert result["captured"] and result["text"] == "Hello there."
            assert result["instructions"] == [
                {"name": "send", "source": "spoken", "phrase": "Send", "slots": {}}
            ]
            # What would have happened, without doing it.
            delivery = result["delivery"]
            assert delivery["captured"] and not delivery["delivered"]
            if output == "keymasq":
                assert delivery["mode"] == "paste" and delivery["after"] == "<enter>"
            assert (await capturing.next("draft"))["captured"]
            seen = await other.next("result")
            assert seen["captured"] and "text" not in seen
            assert not [e for e in other.seen if e["event"] == "draft"]
            assert delivered == [] and capsys.readouterr().out == ""
            # Capture ends with its client, and the next dictation is delivered.
            await capturing.close()
            await until(lambda: app.capture is None)
            await dictate()
            result = await other.next("result", captured=False)
            assert result["delivery"]["delivered"] and result["text"] == "Hello there."
            if output == "keymasq":
                assert delivered == [
                    ("clipboard", "Hello there."),
                    ("keymasq", "<shortcut:shift+insert><wait:150><enter>"),
                ]
            else:
                assert capsys.readouterr().out == "Hello there.\n"
        finally:
            await capturing.close()
            await other.close()


@pytest.mark.asyncio
async def test_text_correction_waits_for_dictation_and_training(tmp_path, monkeypatch):
    async with serving(tmp_path, monkeypatch) as app:
        await client.request("start", wait=True, timeout=2)
        with pytest.raises(client.Error) as busy:
            await client.request("correct", text="hello")
        assert busy.value.code == "busy"
        await client.request("cancel", wait=True, timeout=2)
        reader, writer = await client.open_connection(
            {"command": "training", "config_path": str(app.path.resolve())}
        )
        assert (await client.read(reader, 2))["event"] == "session"
        with pytest.raises(client.Error) as busy:
            await client.request("correct", text="hello")
        assert busy.value.code == "busy" and "training" in str(busy.value)
        await client.close(writer)


@pytest.mark.asyncio
async def test_a_dictation_released_from_capture_is_still_never_delivered(
    tmp_path, monkeypatch, delivered
):
    async with serving(tmp_path, monkeypatch) as app:
        events = Events(await client.subscribe(capture=True))
        try:
            await client.request("start", wait=True, timeout=2)
            await events.subscription.release()
            await until(lambda: app.capture is None)
            await client.request("stop", wait=True, timeout=2)
            result = await events.next("result")
            # Released, the client gets the summary only, and nothing went out.
            assert result["captured"] and "text" not in result
            assert delivered == []
        finally:
            await events.close()


@pytest.mark.asyncio
async def test_settings_wait_for_a_running_text_correction(tmp_path, monkeypatch):
    """A changed correction engine must not retire the one a text correction uses."""
    release = asyncio.Event()

    async def slow(config, text, **kwargs):
        await release.wait()
        return {"text": text}

    monkeypatch.setattr(daemon, "correct_text", slow)
    async with serving(tmp_path, monkeypatch) as app:
        prepared = []

        async def prepare(previous=None):
            prepared.append(app.config.value("correction", "engine"))

        monkeypatch.setattr(app, "prepare_correction", prepare)
        correcting = asyncio.create_task(client.request("correct", text="hello"))
        await until(lambda: app.correcting)
        with pytest.raises(client.Error) as busy:
            await client.request("backend", backend="qwen-local")
        assert busy.value.code == "busy"
        changed = Config(**{**app.config.as_dict(), "correction": {"engine": "claude"}})
        save(changed, app.path)
        reloading = asyncio.create_task(app.reload())
        await asyncio.sleep(0.5)
        assert prepared == [] and not reloading.done()
        release.set()
        assert (await correcting)["text"] == "hello"
        await asyncio.wait_for(reloading, 2)
        assert prepared and prepared[-1] == "claude"
