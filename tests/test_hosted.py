import asyncio
import base64
import json
import wave
from contextlib import asynccontextmanager

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from voxmasq import recording
from voxmasq.backends import BACKENDS, api, gemini, muse, openai_api, vercel
from voxmasq.config import Config
from voxmasq.training import CaptureText

MODULES = {
    "voxtral-api": api,
    "muse-api": muse,
    "vercel-api": vercel,
    "openai-api": openai_api,
    "gemini-api": gemini,
}


@pytest.fixture(params=list(MODULES))
def hosted(request, monkeypatch):
    name = request.param
    monkeypatch.setenv(BACKENDS[name].api_key_env, "test-only")
    config = Config(backend=name, output="stdout", correction={"enabled": False})
    return config, MODULES[name]


@asynccontextmanager
async def peer(module, handler, monkeypatch):
    async def protected(ws):
        try:
            await handler(ws)
        except ConnectionClosed:
            pass

    async with serve(protected, "127.0.0.1", 0) as service:
        port = service.sockets[0].getsockname()[1]
        monkeypatch.setattr(
            module, "connect", lambda url, **kw: connect(f"ws://127.0.0.1:{port}", **kw)
        )
        yield


async def handshake(ws, config, accepted=None, release=None):
    if config.backend == "vercel-api":
        # The session needs no acknowledgement; audio follows the start frame.
        assert ws.request.headers["Authorization"] == "Bearer test-only"
        assert "ai-gateway-auth.test-only" in ws.request.headers["Sec-WebSocket-Protocol"]
        assert json.loads(await ws.recv()) == {
            "type": "transcription-stream.start",
            "inputAudioFormat": {"type": "audio/pcm", "rate": 16000},
            "includeRawChunks": False,
        }
        if accepted:
            accepted.set()
        if release:
            await release.wait()
        return
    if config.backend == "voxtral-api":
        assert ws.request.headers["Authorization"] == "Bearer test-only"
        await ws.send(json.dumps({"type": "session.created"}))
        request = json.loads(await ws.recv())
        assert request["session"]["target_streaming_delay_ms"] == 480
        ack = {"type": "session.updated"}
    elif config.backend == "openai-api":
        assert ws.request.headers["Authorization"] == "Bearer test-only"
        await ws.send(json.dumps({"type": "session.created"}))
        request = json.loads(await ws.recv())
        assert request["type"] == "session.update"
        assert request["session"]["audio"]["input"] == {
            "format": {"type": "audio/pcm", "rate": 24000},
            "transcription": {"model": "gpt-live-transcribe"},
            "turn_detection": None,
        }
        ack = {"type": "session.updated"}
    elif config.backend == "gemini-api":
        assert ws.request.headers["x-goog-api-key"] == "test-only"
        assert "setup" in json.loads(await ws.recv())
        ack = {"setupComplete": {}}
    else:
        assert "Authorization" not in ws.request.headers
        request = json.loads(await ws.recv())
        assert request["authorization"] == {"accessToken": "Bearer test-only"}
        assert request["audioEncoding"] == "PCM_24KHZ"
        assert request["mode"] == "PUSH_TO_TALK"
        assert request["partialMode"] == "CUMULATIVE"
        assert request["model"] == "muse-voice-transcribe-1.0"
        ack = {"sessionId": "test-session"}
    if accepted:
        accepted.set()
    if release:
        await release.wait()
    await ws.send(json.dumps(ack))


async def collect_audio(ws, name):
    audio = bytearray()
    while True:
        message = await ws.recv()
        if isinstance(message, bytes):
            assert name in {"muse-api", "vercel-api"}
            audio.extend(message)
            continue
        event = json.loads(message)
        if name == "vercel-api":
            assert event == {"type": "transcription-stream.audio-done"}
            return bytes(audio)
        if name == "muse-api":
            assert event == {"type": "endStream"}
            return bytes(audio)
        if name == "gemini-api":
            realtime = event["realtimeInput"]
            if "audio" in realtime:
                audio.extend(base64.b64decode(realtime["audio"]["data"]))
                continue
            if "activityStart" in realtime:
                continue
            assert realtime == {"activityEnd": {}}
            return bytes(audio)
        if name == "openai-api":
            if event["type"] == "input_audio_buffer.append":
                audio.extend(base64.b64decode(event["audio"]))
                continue
            assert event == {"type": "input_audio_buffer.commit"}
            return bytes(audio)
        if event["type"] == "input_audio.append":
            audio.extend(base64.b64decode(event["audio"]))
        else:
            assert event["type"] == "input_audio.flush"
            assert json.loads(await ws.recv())["type"] == "input_audio.end"
            return bytes(audio)


async def transcript(ws, name, text, final=False):
    if name == "vercel-api":
        if final:
            await ws.send(json.dumps({"type": "transcript-final", "text": text}))
            event = {"type": "finish", "text": text, "segments": []}
        else:
            event = {"type": "transcript-partial", "text": text}
    elif name == "muse-api":
        event = {"type": "transcript", "transcript": text, "final": final}
    elif name == "gemini-api":
        if final:
            await ws.send(json.dumps({"serverContent": {"inputTranscription": {"text": text}}}))
            event = {"serverContent": {"generationComplete": True}}
        else:
            event = {"serverContent": {"interimInputTranscription": {"text": text}}}
    elif name == "openai-api":
        kind = "completed" if final else "delta"
        event = {
            "type": f"conversation.item.input_audio_transcription.{kind}",
            "item_id": "item_1",
            "content_index": 0,
            "transcript" if final else "delta": text,
        }
    else:
        event = {
            "type": "transcription.done" if final else "transcription.text.delta",
            "text": text,
        }
    await ws.send(json.dumps(event))


@pytest.mark.asyncio
async def test_capture_and_stop_during_handshake_preserve_opening_audio(
    hosted, monkeypatch, tmp_path
):
    config, module = hosted
    rate = config.options().get("sample_rate", BACKENDS[config.backend].sample_rate)
    sample = tmp_path / "speech.wav"
    pcm = b"\x00\x40" * rate
    with wave.open(str(sample), "wb") as target:
        target.setparams((1, 2, rate, 0, "NONE", ""))
        target.writeframes(pcm)
    accepted, release, listening = asyncio.Event(), asyncio.Event(), asyncio.Event()
    received = []

    async def server(ws):
        await handshake(ws, config, accepted, release)
        received.append(await collect_audio(ws, config.backend))
        await transcript(ws, config.backend, "Opening words")
        await transcript(ws, config.backend, "Opening words", final=True)

    states = []

    def state(value):
        states.append(value)
        if value == "recording":
            listening.set()

    backend = module.Backend(config.options())
    # API ready=True must not suppress capture during begin().
    await backend.prepare()
    stop = asyncio.Event()
    sink = CaptureText()
    async with peer(module, server, monkeypatch):
        task = asyncio.create_task(
            recording.record(config, backend, stop, state, sample=sample, fast=True, sink=sink)
        )
        try:
            await asyncio.wait_for(asyncio.gather(accepted.wait(), listening.wait()), 2)
            assert not received
            stop.set()
            release.set()
            result = await asyncio.wait_for(task, 2)
        finally:
            release.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert received == [pcm]
    assert sink.text == "Opening words"
    assert result["audio_seconds"] == 1
    assert states == ["recording", "flushing", "draining"]
    assert backend.ws is None


@pytest.mark.asyncio
async def test_cancel_during_handshake_closes_capture_and_socket(hosted, monkeypatch):
    config, module = hosted
    accepted, release, closed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    capture_closed = asyncio.Event()

    async def source(*args, **kw):
        try:
            yield bytes(320)
            await asyncio.Event().wait()
        finally:
            capture_closed.set()

    async def server(ws):
        try:
            await handshake(ws, config, accepted, release)
        finally:
            await ws.wait_closed()
            closed.set()

    monkeypatch.setattr(recording, "frames", source)
    backend = module.Backend(config.options())
    async with peer(module, server, monkeypatch):
        task = asyncio.create_task(
            recording.record(config, backend, asyncio.Event(), lambda s: None)
        )
        await asyncio.wait_for(accepted.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        release.set()
        await asyncio.wait_for(asyncio.gather(capture_closed.wait(), closed.wait()), 2)
    assert backend.ws is None


@pytest.mark.asyncio
# Vercel rejects sessions at the HTTP upgrade instead; see test_vercel.py.
@pytest.mark.parametrize("hosted", ["voxtral-api", "muse-api", "openai-api"], indirect=True)
async def test_rejected_handshake_closes_capture_without_exposing_provider_error(
    hosted, monkeypatch
):
    config, module = hosted
    capture_closed = asyncio.Event()

    async def source(*args, **kw):
        try:
            yield bytes(320)
        finally:
            capture_closed.set()

    async def server(ws):
        if config.backend == "muse-api":
            await ws.recv()
        await ws.send(json.dumps({"type": "error", "message": "secret test-only"}))
        await ws.wait_closed()

    monkeypatch.setattr(recording, "frames", source)
    backend = module.Backend(config.options())
    async with peer(module, server, monkeypatch):
        with pytest.raises(RuntimeError, match="connection failed") as error:
            await asyncio.wait_for(
                recording.record(config, backend, asyncio.Event(), lambda s: None), 2
            )
    assert "test-only" not in str(error.value)
    assert capture_closed.is_set()
    assert backend.ws is None


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [1000, 1011])
async def test_disconnect_before_final_is_an_error(hosted, monkeypatch, code):
    config, module = hosted

    async def server(ws):
        await handshake(ws, config)
        await collect_audio(ws, config.backend)
        await ws.close(code, "secret test-only")

    backend = module.Backend(config.options())
    async with peer(module, server, monkeypatch):
        await backend.prepare()
        await backend.begin(lambda text: None)
        # A second of audio; OpenAI skips committing a buffer too short to transcribe.
        await backend.send(bytes(16000 * 4))
        try:
            with pytest.raises(RuntimeError, match="disconnected") as error:
                await asyncio.wait_for(backend.finish(), 2)
            assert "test-only" not in str(error.value)
        finally:
            await backend.close()
    assert backend.ws is None


@pytest.mark.asyncio
async def test_muse_cumulative_streaming_final_and_repeated_sessions(monkeypatch):
    monkeypatch.setenv("META_API_KEY", "test-only")
    config = Config(backend="muse-api")
    allow_end = asyncio.Event()
    partial = asyncio.Event()
    heard = []
    sessions = []

    async def server(ws):
        await handshake(ws, config)
        sessions.append(ws)
        assert await ws.recv() == bytes(160)
        for text in ("Hello", "Hello", "Hello world"):
            await transcript(ws, "muse-api", text)
        await allow_end.wait()
        assert json.loads(await ws.recv()) == {"type": "endStream"}
        await transcript(ws, "muse-api", "Hello world.", final=True)

    def emit(text):
        heard.append(text)
        if text.text == "Hello world":
            partial.set()

    backend = muse.Backend(config.options())
    async with peer(muse, server, monkeypatch):
        for _ in range(2):
            allow_end.clear()
            partial.clear()
            await backend.prepare()
            await backend.begin(emit)
            await backend.send(bytes(320))
            await asyncio.wait_for(partial.wait(), 2)
            allow_end.set()
            await asyncio.wait_for(backend.finish(), 2)
            assert backend.ws is None
    assert len(sessions) == 2
    assert [event.text for event in heard] == ["Hello", "Hello world", "Hello world."] * 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad, message",
    [
        ({"transcript": "Hello", "final": True}, "before recording stopped"),
        ({"transcript": 42, "final": False}, "Invalid Muse"),
        ({"transcript": "Hello", "final": "yes"}, "Invalid Muse"),
    ],
)
async def test_muse_rejects_revisions_and_invalid_transcripts(monkeypatch, bad, message):
    monkeypatch.setenv("META_API_KEY", "test-only")
    config = Config(backend="muse-api")
    heard = []

    async def server(ws):
        await handshake(ws, config)
        await ws.recv()
        await transcript(ws, "muse-api", "Hello")
        await ws.send(json.dumps({"type": "transcript", **bad}))
        await ws.wait_closed()

    backend = muse.Backend(config.options())
    async with peer(muse, server, monkeypatch):
        await backend.prepare()
        await backend.begin(heard.append)
        await backend.send(bytes(320))
        try:
            with pytest.raises(RuntimeError, match=message):
                await asyncio.wait_for(asyncio.shield(backend.done), 2)
        finally:
            await backend.close()
    assert [event.text for event in heard] == ["Hello"]
