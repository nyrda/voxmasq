"""One audio turn with a fake Codex login, server and encoder."""

import asyncio
import base64
import io
import json
import wave
from dataclasses import replace

import pytest

from voxmasq import cli, configure, correction, recording
from voxmasq.backends import BACKENDS, openai_codex
from voxmasq.config import Config


class Server(correction.CodexServer):
    login = "chatgpt"
    offered = ("priority",)
    modalities = ("text", "audio")

    async def start(self):
        self.tiers = [{"id": tier} for tier in self.offered]
        self.models = [{"model": self.key[1], "inputModalities": self.modalities}]
        self.reader = asyncio.get_running_loop().create_future()
        self.requests = []

    async def close(self):
        self.reader.cancel()

    async def request(self, method, params):
        self.requests.append((method, params))
        if method == "account/read":
            return {"account": {"type": self.login}}
        if method == "thread/start":
            return {"thread": {"id": str(self.served)}, "serviceTier": params["serviceTier"]}
        if method == "turn/start":
            events = self.threads[params["threadId"]]
            message = {
                "type": "agentMessage",
                "text": json.dumps({"text": "Good morning, send.", "instructions": ["send"]}),
            }
            events.put_nowait(
                {"method": "item/completed", "params": {"turnId": "t", "item": message}}
            )
            events.put_nowait(
                {"method": "turn/completed", "params": {"turn": {"id": "t", "status": "completed"}}}
            )
            return {"turn": {"id": "t"}}
        assert method == "thread/unsubscribe"


@pytest.fixture
def config(monkeypatch, tmp_path):
    async def no_encoder():
        return None

    monkeypatch.setattr(openai_codex, "encoder", no_encoder)
    monkeypatch.setattr(correction, "CodexServer", Server)
    monkeypatch.setenv("OPENAI_API_KEY", "unused")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "auth.json").write_text("{}")
    config = Config(backend="openai-codex", backends={"openai-codex": {"command": "true"}})
    assert config.backend not in configure.hosted()
    return config


@pytest.fixture
def backend(config):
    return BACKENDS[config.backend].create(config)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "speed,available,expected",
    [
        ("fast", ["priority", "ultrafast"], "priority"),
        ("fast", [], "default"),
        ("ultrafast", ["ultrafast", "priority"], "ultrafast"),
        ("ultrafast", ["priority"], "priority"),
        ("ultrafast", [], "default"),
    ],
)
async def test_speed_and_fallback(config, monkeypatch, speed, available, expected):
    cli.configure_fields(config, "openai-codex", [("speed", speed)])
    assert config.options("openai-responses")["speed"] == "standard"
    backend = BACKENDS[config.backend].create(config)
    monkeypatch.setattr(Server, "offered", available)
    await backend.begin(lambda _: None, catalog=config.corrector()["instructions"])
    assert backend.server.requests[1][1]["serviceTier"] == expected
    await backend.send(bytes(6400))
    assert (await backend.finish())["openai_tier"] == expected
    assert config.options("openai-codex")["speed"] == speed
    await backend.close()


def test_ultrafast_is_codex_only(config):
    with pytest.raises(ValueError, match="speed"):
        cli.configure_fields(config, "openai-responses", [("speed", "ultrafast")])


@pytest.mark.asyncio
async def test_selected_model_reaches_server_and_thread(config):
    cli.configure_fields(config, "openai-codex", [("model", "test-audio")])
    backend = BACKENDS[config.backend].create(config)
    await backend.begin(lambda _: None)
    assert backend.server.key == ("true", "test-audio")
    assert backend.server.requests[1][1]["model"] == "test-audio"
    await backend.close()


@pytest.mark.asyncio
async def test_non_audio_model_stops_before_a_turn(backend, monkeypatch):
    monkeypatch.setattr(Server, "modalities", ("text", "image"))
    with pytest.raises(RuntimeError, match="audio input"):
        await backend.begin(lambda _: None)
    assert backend.server is backend.session is None


@pytest.mark.asyncio
async def test_started_early_one_audio_turn_and_reuse(backend):
    await backend.prepare()
    heard = []
    catalog = Config().corrector()["instructions"]
    await backend.begin(heard.append, ["Voxmasq"], catalog=catalog)
    server = backend.server
    await backend.send(bytes(16000))
    assert [r[0] for r in server.requests] == ["account/read", "thread/start"]
    thread = server.requests[1][1]
    assert thread["ephemeral"] and thread["sandbox"] == "read-only"
    assert thread["model"] == "gpt-6.3-astra" and thread["serviceTier"] == "default"
    assert "Voxmasq" in thread["baseInstructions"]
    assert (await backend.finish())["audio_format"] == "wav"
    assert backend.spoken == ["send"] and heard[0].final
    (turn,) = [p for m, p in server.requests if m == "turn/start"]
    (item,) = turn["input"]
    assert item["type"] == "audio" and item["url"].startswith("data:audio/wav;base64,")
    with wave.open(io.BytesIO(base64.b64decode(item["url"].split(",")[1]))) as wav:
        assert wav.getframerate() == 16000 and wav.getnframes() == 4000
    assert not server.threads and backend.pcm is None
    await backend.begin(heard.append)
    assert backend.server is server and server.served == 2 and not backend.spoken
    await backend.cancel()
    assert not server.threads and server.active == 0
    await backend.close()
    assert server.reader.done()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["account/read", "thread/start"])
async def test_start_timeout_replaces_stalled_server(backend, monkeypatch, method):
    await backend.prepare()
    await backend.begin(lambda _: None)
    await backend.cancel()
    server = backend.server

    async def stalled(name, params):
        if name == method:
            await asyncio.Future()
        return await Server.request(server, name, params)

    monkeypatch.setattr(server, "request", stalled)
    with monkeypatch.context() as patch:
        patch.setattr(openai_codex, "START_TIMEOUT", 0)
        with pytest.raises(RuntimeError, match="Codex did not start dictation in time"):
            await backend.begin(lambda _: None)
    assert server.reader.done() and server.active == 0
    assert backend.ready and backend.session is backend.server is None
    await backend.begin(lambda _: None)
    assert backend.server is not server
    await backend.close()


@pytest.mark.asyncio
async def test_recording_timeout_retires_server_and_next_dictation_works(
    backend, config, monkeypatch, tmp_path
):
    path = tmp_path / "test.wav"
    path.write_bytes(openai_codex.wav(bytes(16000)))
    await backend.begin(lambda _: None)
    await backend.cancel()
    server = backend.server

    async def stalled(method, params):
        if method == "turn/start":
            await asyncio.Future()
        return await Server.request(server, method, params)

    monkeypatch.setattr(server, "request", stalled)
    spec = BACKENDS[config.backend]
    monkeypatch.setitem(BACKENDS, config.backend, replace(spec, flush_timeout=0.05))

    async def capture():
        return await recording.record(
            config, backend, asyncio.Event(), lambda _: None, sample=path, fast=True, captured=True
        )

    with pytest.raises(RuntimeError, match="openai-codex did not finish dictation in time"):
        await capture()
    assert server.reader.done() and not server.threads and server.active == 0
    assert backend.ready and backend.server is None
    assert (await capture())["instructions"] == ["send"]
    assert backend.server is not server
    await backend.close()


@pytest.mark.asyncio
async def test_unsubscribe_timeout_keeps_result_but_retires_server(backend, monkeypatch):
    heard = []
    await backend.begin(heard.append, catalog=Config().catalog())
    server = backend.server

    async def timeout(method, params):
        if method == "thread/unsubscribe":
            raise TimeoutError
        return await Server.request(server, method, params)

    monkeypatch.setattr(server, "request", timeout)
    await backend.send(bytes(6400))
    await backend.finish()
    assert heard[0].text == "Good morning, send."
    assert server.reader.done() and not server.threads and server.active == 0
    assert backend.server is None


@pytest.mark.asyncio
@pytest.mark.parametrize("at_start", [True, False])
async def test_no_turn_on_api_key_login(backend, monkeypatch, at_start):
    if at_start:
        monkeypatch.setattr(Server, "login", "apiKey")
    with pytest.raises(RuntimeError, match="ChatGPT"):
        await backend.begin(lambda _: pytest.fail("unexpected text"))
        backend.server.login = "apiKey"
        await backend.send(bytes(6400))
        await backend.finish()
    assert all(m != "turn/start" for m, _ in backend.server.requests)
    await backend.close()


@pytest.mark.asyncio
async def test_opus_pipe(backend, monkeypatch):
    class Encoder:
        def __init__(self):
            self.stdin = self.stdout = self
            self.audio = bytearray()
            self.closed = False
            self.returncode = None

        def write(self, data):
            self.audio.extend(data)

        async def drain(self):
            pass

        def close(self):
            self.closed = True

        async def read(self):
            assert self.closed
            return b"OggS123"

        async def wait(self):
            self.returncode = 0
            return 0

    pipe = Encoder()

    async def encoder():
        return pipe

    monkeypatch.setattr(openai_codex, "encoder", encoder)
    await backend.begin(lambda _: None, catalog=Config().corrector()["instructions"])
    await backend.send(bytes(6400))
    assert len(pipe.audio) == 3200 and not pipe.closed
    assert (await backend.finish())["audio_format"] == "ogg"
    (turn,) = [p for m, p in backend.server.requests if m == "turn/start"]
    assert turn["input"][0]["url"] == "data:audio/ogg;base64,T2dnUzEyMw=="
    await backend.close()
