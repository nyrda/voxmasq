import asyncio
import base64
import json
import wave
from contextlib import asynccontextmanager
from http import HTTPStatus

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from voxmasq.backends import Transcript, openai_api
from voxmasq.config import Config
from voxmasq.recording import record
from voxmasq.training import CaptureText

EVENT = "conversation.item.input_audio_transcription."


async def session(ws):
    await ws.send(json.dumps({"type": "session.created"}))
    request = json.loads(await ws.recv())
    await ws.send(json.dumps({"type": "session.updated"}))
    return request["session"]["audio"]["input"]["transcription"]


async def committed_audio(ws):
    audio = bytearray()
    while (event := json.loads(await ws.recv()))["type"] == "input_audio_buffer.append":
        audio.extend(base64.b64decode(event["audio"]))
    assert event == {"type": "input_audio_buffer.commit"}
    return bytes(audio)


@asynccontextmanager
async def serving(monkeypatch, peer, **kw):
    async with serve(peer, "127.0.0.1", 0, **kw) as server:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(
            openai_api,
            "connect",
            lambda url, **options: connect(f"ws://127.0.0.1:{port}", **options),
        )
        yield


@pytest.mark.asyncio
async def test_deltas_stream_a_draft_and_the_completed_transcript_replaces_it(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    heard, audio = [], []
    drafted = asyncio.Event()

    async def peer(ws):
        await session(ws)
        # gpt-live-transcribe sends deltas while audio arrives, before any commit.
        for delta in [" Send it", "", " to Mark"]:
            await ws.send(json.dumps({"type": EVENT + "delta", "item_id": "a", "delta": delta}))
        audio.append(await committed_audio(ws))
        await ws.send(json.dumps({"type": "input_audio_buffer.committed", "item_id": "a"}))
        await ws.send(
            json.dumps(
                {"type": EVENT + "completed", "item_id": "a", "transcript": "Send it to Martin."}
            )
        )
        await ws.wait_closed()

    def emit(event):
        heard.append(event)
        if event.text == "Send it to Mark":
            drafted.set()

    async with serving(monkeypatch, peer):
        backend = openai_api.Backend(Config(backend="openai-api").options())
        try:
            await backend.prepare()
            await backend.begin(emit)
            await backend.send(bytes(24000 * 4))
            await asyncio.wait_for(drafted.wait(), 2)
            await asyncio.wait_for(backend.finish(), 2)
        finally:
            await backend.close()
    # A leading space would make live typing retype the draft.
    assert heard == [
        Transcript("Send it"),
        Transcript("Send it to Mark"),
        Transcript("Send it to Martin.", final=True),
    ]
    assert audio == [bytes(24000 * 2)]


@pytest.mark.asyncio
async def test_vocabulary_reaches_openai_as_usable_keywords(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    sample = tmp_path / "sample.wav"
    with wave.open(str(sample), "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", ""))
        output.writeframes(b"\x00\x40" * 12000)
    transcriptions = []

    async def peer(ws):
        transcriptions.append(await session(ws))
        await committed_audio(ws)
        await ws.send(json.dumps({"type": EVENT + "completed", "transcript": "Ship Hyprland."}))
        await ws.wait_closed()

    config = Config(backend="openai-api", output="stdout", correction={"enabled": False})
    async with serving(monkeypatch, peer):
        backend = openai_api.Backend(config.options())
        try:
            for _ in range(2):
                sink = CaptureText()
                await record(
                    config,
                    backend,
                    asyncio.Event(),
                    lambda _: None,
                    sample=sample,
                    fast=True,
                    sink=sink,
                    mappings={"key mask": "Keymasq"},
                    terms=["Hyprland", "<br>", "Hyprland"],
                )
                assert sink.text == "Ship Hyprland."
        finally:
            await backend.close()
    expected = {"model": "gpt-live-transcribe", "keywords": ["Hyprland", "Keymasq"]}
    assert transcriptions == [expected, expected]
    # The whole session update would fail on these; the warning is shown once.
    assert capsys.readouterr().err.splitlines() == [
        "Voxmasq: OpenAI skips vocabulary hints with < or >: <br>"
    ]


@pytest.mark.asyncio
async def test_too_short_recording_finishes_empty_without_committing(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    requests = []

    async def peer(ws):
        await session(ws)
        async for message in ws:
            requests.append(json.loads(message)["type"])

    heard = []
    async with serving(monkeypatch, peer):
        backend = openai_api.Backend(Config(backend="openai-api").options())
        try:
            await backend.begin(heard.append)
            # 50 ms of audio; OpenAI rejects committing under 100 ms.
            await backend.send(bytes(1200 * 4))
            await asyncio.wait_for(backend.finish(), 2)
        finally:
            await backend.close()
    assert requests == ["input_audio_buffer.append"]
    assert heard == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rejection, message",
    [
        (None, "OpenAI rejected the API key; check OPENAI_API_KEY"),
        ({"type": "insufficient_quota", "code": None}, "OpenAI quota or spend limit reached"),
        # As OpenAI answered a keyword it cannot use, instead of session.updated.
        (
            {
                "type": "invalid_request_error",
                "code": "invalid_value",
                "param": "session.audio.input.transcription.keywords",
            },
            "OpenAI rejected the vocabulary hints",
        ),
    ],
)
async def test_rejected_session_names_the_cause_without_provider_text(
    monkeypatch, rejection, message
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")

    def unauthorized(connection, request):
        return connection.respond(HTTPStatus.UNAUTHORIZED, "secret test-only\n")

    async def peer(ws):
        await ws.send(json.dumps({"type": "session.created"}))
        await ws.recv()
        error = {**rejection, "message": "secret test-only"}
        await ws.send(json.dumps({"type": "error", "error": error}))
        await ws.wait_closed()

    kw = {"process_request": unauthorized} if rejection is None else {}
    async with serving(monkeypatch, peer, **kw):
        backend = openai_api.Backend(Config(backend="openai-api").options())
        with pytest.raises(RuntimeError, match=message) as error:
            await backend.begin(lambda _: None)
    assert "test-only" not in str(error.value)
    assert backend.ws is None
