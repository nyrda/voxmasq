import asyncio
import base64
import json

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from voxmasq import recording
from voxmasq.backends import api
from voxmasq.config import Config


@pytest.mark.asyncio
async def test_streaming_and_flush_without_duplicate_final(monkeypatch, capsys):
    monkeypatch.setenv("MISTRAL_API_KEY", "test-only")
    first_text = asyncio.Event()

    async def source(microphone, stop, chunk_ms, seconds, ready, **kwargs):
        ready()
        yield bytes(2560)
        await first_text.wait()
        assert capsys.readouterr().out == "Hello world"

    async def server(ws):
        assert ws.request.headers["Authorization"] == "Bearer test-only"
        await ws.send(json.dumps({"type": "session.created"}))
        options = json.loads(await ws.recv())
        assert options["session"]["audio_format"]["encoding"] == "pcm_s16le"
        # Vocabulary terms, then replacement targets, bias spelling once each.
        assert options["session"]["context_bias"] == ["Hyprland", "Keymasq"]
        await ws.send(json.dumps({"type": "session.updated"}))
        packet = json.loads(await ws.recv())
        assert base64.b64decode(packet["audio"]) == bytes(1280)
        await ws.send(json.dumps({"type": "transcription.text.delta", "text": "Hello world"}))
        await asyncio.sleep(0.02)
        first_text.set()
        assert json.loads(await ws.recv())["type"] == "input_audio.flush"
        assert json.loads(await ws.recv())["type"] == "input_audio.end"
        await ws.send(json.dumps({"type": "transcription.text.delta", "text": "."}))
        await ws.send(json.dumps({"type": "transcription.done", "text": "Hello world."}))

    monkeypatch.setattr(recording, "frames", source)
    async with serve(server, "127.0.0.1", 0) as service:
        port = service.sockets[0].getsockname()[1]
        urls = []

        def regional(url, **kwargs):
            urls.append(url)
            return connect(f"ws://127.0.0.1:{port}", **kwargs)

        monkeypatch.setattr(api, "connect", regional)
        config = Config(
            backend="voxtral-api",
            output="stdout",
            correction={"enabled": False},
            backends={"voxtral-api": {"region": "eu"}},
        )
        backend = api.Backend(config.options())
        result = await asyncio.wait_for(
            recording.record(
                config,
                backend,
                asyncio.Event(),
                lambda state: None,
                mappings={"key mask": "Keymasq"},
                terms=["Hyprland", " Keymasq "],
            ),
            3,
        )
        assert result["characters"] == 12
        assert capsys.readouterr().out == ".\n"
        eu = "wss://api.eu.mistral.ai/v1/audio/transcriptions/realtime"
        assert urls == [f"{eu}?model=voxtral-mini-transcribe-realtime-3"]
        assert backend.ws is None


@pytest.mark.asyncio
async def test_cancel_closes_capture_and_api_without_flush(monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "test-only")
    streaming = asyncio.Event()
    captured_closed = asyncio.Event()
    disconnected = asyncio.Event()

    async def source(*args, **kwargs):
        try:
            yield bytes(2560)
            await asyncio.Event().wait()
        finally:
            captured_closed.set()

    async def server(ws):
        await ws.send(json.dumps({"type": "session.created"}))
        await ws.recv()
        await ws.send(json.dumps({"type": "session.updated"}))
        await ws.recv()
        streaming.set()
        assert [message async for message in ws] == []
        disconnected.set()

    monkeypatch.setattr(recording, "frames", source)
    async with serve(server, "127.0.0.1", 0) as service:
        port = service.sockets[0].getsockname()[1]
        monkeypatch.setattr(
            api, "connect", lambda url, **kwargs: connect(f"ws://127.0.0.1:{port}", **kwargs)
        )
        config = Config(backend="voxtral-api", output="stdout", correction={"enabled": False})
        task = asyncio.create_task(
            recording.record(
                config, api.Backend(config.options()), asyncio.Event(), lambda state: None
            )
        )
        await asyncio.wait_for(streaming.wait(), 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(captured_closed.wait(), 3)
        await asyncio.wait_for(disconnected.wait(), 3)
