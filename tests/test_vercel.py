import asyncio
import json
import logging
import wave
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from voxmasq import cli
from voxmasq.backends import Transcript, model_name, vercel
from voxmasq.config import Config, load, save
from voxmasq.recording import record
from voxmasq.training import CaptureText

MAI = "microsoft/mai-transcribe-2-streaming"


@asynccontextmanager
async def gateway(monkeypatch, session, process_request=None, options=None, starts=None):
    """A fake gateway session; yields the backend after begin() and the URLs it used.
    Start frames are appended to `starts` when given."""
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-only")
    urls = []

    async def handler(ws):
        start = json.loads(await ws.recv())
        assert start["type"] == "transcription-stream.start"
        if starts is not None:
            starts.append(start)
        await session(ws)

    async with serve(
        handler,
        "127.0.0.1",
        0,
        subprotocols=["ai-gateway-transcription.v1"],
        process_request=process_request,
    ) as server:
        port = server.sockets[0].getsockname()[1]

        async def patched(url, **kw):
            urls.append(url)
            return await connect(f"ws://127.0.0.1:{port}", **kw)

        monkeypatch.setattr(vercel, "connect", patched)
        config = Config(backend="vercel-api", backends={"vercel-api": options or {}})
        backend = vercel.Backend(config.options())
        try:
            await backend.prepare()
            yield backend, urls
        finally:
            await backend.close()


async def run(monkeypatch, session, process_request=None, options=None, terms=(), starts=None):
    """Record one packet; return emitted text, metrics, and connection URLs."""
    heard = []
    async with gateway(monkeypatch, session, process_request, options, starts) as (
        backend,
        urls,
    ):
        await backend.begin(heard.append, terms=terms)
        await backend.send(bytes(320))
        metrics = await asyncio.wait_for(backend.finish(), 2)
    return heard, metrics, urls


async def replay(ws, parts):
    assert isinstance(await ws.recv(), bytes)
    for part in parts:
        await ws.send(json.dumps(part))
    assert json.loads(await ws.recv()) == {"type": "transcription-stream.audio-done"}


def finish(text):
    return {"type": "finish", "text": text, "segments": []}


def delta(text):
    return {"type": "transcript-delta", "id": "item", "delta": text}


def partial(text):
    return {"type": "transcript-partial", "id": "item", "text": text}


def final(text):
    return {"type": "transcript-final", "id": "item", "text": text}


# Part sequences follow the live gateway: MAI sends deltas with the provisional
# tail as partial text, Gemini replaces a whole-segment partial with a delta,
# grok sends partial and final utterances, and whisper deltas lead with a space.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "parts, end, drafts",
    [
        (
            [
                partial("And so"),
                partial("And so, my fellow"),
                delta("And so"),
                partial(", my fellow"),
                delta(","),
                partial(" my fellow"),
                partial(" my fellow Americans."),
                delta(" my fellow Americans."),
                final("And so, my fellow Americans."),
            ],
            "And so, my fellow Americans.",
            ["And so", "And so, my fellow", "And so, my fellow Americans."],
        ),
        (
            [partial("And so, my fellow"), delta("And so my fellow"), final("And so my fellow")],
            "And so my fellow",
            ["And so, my fellow", "And so my fellow"],
        ),
        (
            [partial("Ask not"), final("Ask not."), partial("what"), final("what you can do.")],
            "Ask not. what you can do.",
            ["Ask not", "Ask not.", "Ask not. what", "Ask not. what you can do."],
        ),
        (
            [{"type": "response-metadata"}, {"type": "future-part"}, delta(" And"), delta(" so")],
            "And so",
            ["And", "And so"],
        ),
    ],
    ids=["mai", "gemini", "grok", "whisper"],
)
async def test_parts_build_revisable_draft_and_final(monkeypatch, parts, end, drafts):
    async def session(ws):
        await replay(ws, parts)
        await ws.send(json.dumps(finish(end)))

    heard, _, _ = await run(monkeypatch, session)
    assert heard == [*map(Transcript, drafts), Transcript(end, final=True)]


@pytest.mark.asyncio
async def test_session_uses_model_rate_and_reports_warnings(monkeypatch):
    model = "openai/gpt-realtime-whisper"

    async def session(ws):
        warning = {"type": "unsupported", "feature": "providerOptions.azure"}
        await ws.send(json.dumps({"type": "stream-start", "warnings": [warning]}))
        await replay(ws, [])
        await ws.send(json.dumps(finish("")))

    async def check(connection, request):
        assert request.headers["ai-model-id"] == model
        assert request.headers["ai-gateway-auth-method"] == "api-key"

    heard, metrics, urls = await run(
        monkeypatch, session, check, {"model": model, "sample_rate": 24000}
    )
    assert urls == [f"{vercel.URL}?ai-model-id=openai%2Fgpt-realtime-whisper"]
    assert heard == [Transcript("", final=True)]
    assert metrics == {"provider_warnings": ["unsupported: providerOptions.azure"]}


ONE_TURN = {"streaming": {"automaticActivityDetection": {"disabled": True}}}


# Probed live: Google refuses a session with 1001 terms, and the gateway warns
# that MAI's streaming session does not take `azure.phraseList`.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options, terms, provider",
    [
        (
            {"model": "google/gemini-3.5-transcribe-live", "mode": "smart"},
            [],
            {"google": {**ONE_TURN, "mode": "SMART"}},
        ),
        (
            {"model": "google/gemini-transcribe-live-1"},
            [f"term{i}" for i in range(1002)],
            {"google": {**ONE_TURN, "customVocabulary": [f"term{i}" for i in range(1000)]}},
        ),
        ({"model": MAI, "mode": "smart"}, ["Hyprland"], None),
    ],
    ids=["google-smart", "google-capped", "mai"],
)
async def test_google_models_get_vocabulary_and_one_turn(
    monkeypatch, capsys, options, terms, provider
):
    async def session(ws):
        await replay(ws, [])
        await ws.send(json.dumps(finish("")))

    starts = []
    await run(
        monkeypatch, session, options={**options, "sample_rate": 16000}, terms=terms, starts=starts
    )
    assert starts[0].get("providerOptions", "absent") == (provider or "absent")
    capped = "sends the first 1000 of 1002 vocabulary hints" in capsys.readouterr().err
    assert capped == (len(terms) > 1000)


@pytest.mark.asyncio
async def test_dictation_vocabulary_reaches_google_models(monkeypatch, tmp_path):
    sample = tmp_path / "sample.wav"
    with wave.open(str(sample), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        output.writeframes(b"\x00\x40" * 8000)

    async def session(ws):
        while isinstance(message := await ws.recv(), bytes):
            pass
        assert json.loads(message) == {"type": "transcription-stream.audio-done"}
        await ws.send(json.dumps(finish("Ship Hyprland.")))

    starts = []
    options = {"model": "google/gemini-transcribe-live-1"}
    config = Config(
        backend="vercel-api",
        output="stdout",
        correction={"enabled": False},
        backends={"vercel-api": options},
    )
    sink = CaptureText()
    async with gateway(monkeypatch, session, options=options, starts=starts) as (backend, _):
        await record(
            config,
            backend,
            asyncio.Event(),
            lambda _: None,
            sample=sample,
            fast=True,
            sink=sink,
            mappings={"key mask": "Keymasq"},
            terms=["Hyprland", " Hyprland ", "", "   "],
        )
    assert sink.text == "Ship Hyprland."
    vocabulary = ["Hyprland", "Keymasq"]
    assert starts[0]["providerOptions"] == {"google": {**ONE_TURN, "customVocabulary": vocabulary}}


@pytest.mark.asyncio
async def test_final_transcript_does_not_wait_for_the_socket_to_close(monkeypatch):
    # The gateway answers the close handshake but holds the TCP connection open.
    closing, released = asyncio.Event(), asyncio.Event()
    closed = []

    async def session(ws):
        await replay(ws, [])
        await ws.send(json.dumps(finish("Hello.")))

    heard = []
    async with gateway(monkeypatch, session) as (backend, _):
        await backend.begin(heard.append)
        ws = backend.ws
        close = ws.close

        async def held():
            closing.set()
            await released.wait()
            await close()
            closed.append(ws)

        monkeypatch.setattr(ws, "close", held)
        await backend.send(bytes(320))
        try:
            await asyncio.wait_for(backend.finish(), 1)
            assert heard == [Transcript("Hello.", final=True)]
            assert backend.ws is None
            # The close has started and is still held, after the final transcript.
            await asyncio.wait_for(closing.wait(), 1)
            assert not closed
        finally:
            released.set()
        await asyncio.wait_for(asyncio.gather(*vercel.CLOSING), 1)
    assert closed == [ws]
    assert not vercel.CLOSING


@pytest.mark.asyncio
async def test_debug_logging_does_not_record_the_key(monkeypatch, caplog):
    async def session(ws):
        await replay(ws, [])
        await ws.send(json.dumps(finish("")))

    caplog.set_level(logging.DEBUG)
    await run(monkeypatch, session)
    # The fake gateway's own debug log shows the level took effect.
    assert any(r.name == "websockets.server" for r in caplog.records)
    client = [r.getMessage() for r in caplog.records if r.name != "websockets.server"]
    assert not any("test-only" in message for message in client)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status, body, message",
    [
        (401, {"type": "authentication_error"}, "rejected the API key"),
        (400, {"type": "invalid_request_error"}, f"cannot stream {MAI}"),
        (429, {"type": "rate_limit_exceeded"}, "rate limit"),
        (500, "not json", "connection failed"),
    ],
)
async def test_rejected_upgrade_names_the_cause_without_provider_text(
    monkeypatch, status, body, message
):
    async def reject(connection, request):
        text = (
            json.dumps({"error": {**body, "message": "secret test-only"}})
            if isinstance(body, dict)
            else body
        )
        return connection.respond(status, text)

    with pytest.raises(RuntimeError, match=message) as error:
        await run(monkeypatch, None, reject)
    assert "test-only" not in str(error.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "part, message",
    [
        (
            {"type": "error", "error": {"type": "model_not_found", "message": "secret test-only"}},
            f"does not know model {MAI}",
        ),
        ({"type": "error", "error": "secret test-only"}, "transcription failed"),
        (finish("Hello"), "ended before recording stopped"),
        ({"type": "transcript-delta", "delta": 42}, "Invalid"),
    ],
)
async def test_stream_failures_end_the_recording(monkeypatch, part, message):
    async def session(ws):
        await ws.recv()
        await ws.send(json.dumps(part))
        await ws.wait_closed()

    async with gateway(monkeypatch, session) as (backend, _):
        await backend.begin(lambda text: None)
        await backend.send(bytes(320))
        with pytest.raises(RuntimeError, match=message) as error:
            await asyncio.wait_for(asyncio.shield(backend.done), 2)
    assert "test-only" not in str(error.value)


@pytest.fixture
def gateway_catalog(tmp_path, monkeypatch):
    catalog = tmp_path / "models.json"
    models = [
        {
            "id": MAI,
            "name": "MAI-Transcribe-2-Streaming",
            "description": "Ranked first",
            "type": "transcription",
            "tags": ["websocket-transcription"],
        },
        {
            "id": "spacexai/grok-stt",
            "name": "Grok STT",
            "type": "transcription",
            "tags": ["websocket-transcription"],
        },
        {"id": "openai/whisper-1", "type": "transcription"},
        {"id": "openai/gpt-6", "type": "language", "tags": ["websocket-transcription"]},
    ]
    catalog.write_text(json.dumps({"object": "list", "data": models}))
    monkeypatch.setattr(vercel, "CATALOG", catalog.as_uri())
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-only")

    async def offline(request, **kwargs):
        return None

    monkeypatch.setattr(cli, "control", offline)
    return catalog


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model, rejection",
    [
        ("spacexai/grok-stt", None),
        ("openai/whisper-1", "openai/whisper-1 is batch-only"),
        ("openai/gpt-6", "is not a transcription model"),
        ("nope/nothing", "is not a transcription model"),
    ],
)
async def test_configure_accepts_only_streaming_catalog_models(
    gateway_catalog, tmp_path, model, rejection
):
    path = tmp_path / "config.toml"
    args = cli.parser().parse_args(
        ["--config", str(path), "backend", "configure", "vercel-api", "--set", "model", model]
    )
    if rejection is None:
        assert await cli.dispatch(args) == 0
        assert load(path).options("vercel-api")["model"] == model
        return
    with pytest.raises(ValueError, match=rejection) as error:
        await cli.dispatch(args)
    assert f"streaming models: {MAI}, spacexai/grok-stt" in str(error.value)
    assert not path.exists()


@pytest.mark.asyncio
async def test_configure_saves_without_catalog_but_doctor_fails(
    gateway_catalog, tmp_path, monkeypatch, capsys
):
    gateway_catalog.unlink()
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    path = tmp_path / "config.toml"
    args = cli.parser().parse_args(
        ["--config", str(path), "backend", "configure", "vercel-api", "--set", "model", MAI]
    )
    assert await cli.dispatch(args) == 0
    assert "saving without checking the model" in capsys.readouterr().err
    config = load(path)
    config.backend, config.output = "vercel-api", "stdout"
    save(config, path)
    assert await cli.dispatch(Namespace(command="doctor", config=path)) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["checks"]["configuration"] is True
    assert report["checks"]["model"] is False
    assert "model catalog" in report["error"]


def test_model_must_name_creator_and_model(monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-only")
    with pytest.raises(ValueError, match="creator/model"):
        vercel.Backend(
            Config(backends={"vercel-api": {"model": "mai"}}).options("vercel-api")
        ).validate()


@pytest.mark.asyncio
async def test_streaming_models_are_listed_by_name(gateway_catalog, tmp_path, capsys):
    path = tmp_path / "config.toml"
    path.write_text('[backends.vercel-api]\nmodel = "spacexai/grok-stt"\n')
    args = cli.parser().parse_args(
        ["--config", str(path), "backend", "models", "vercel-api", "--json"]
    )
    assert await cli.dispatch(args) == 0
    # Batch-only and other models are left out, and so are the catalog's descriptions.
    assert json.loads(capsys.readouterr().out) == [
        {"id": MAI, "name": "MAI-Transcribe-2-Streaming", "creator": "microsoft", "in_use": False},
        {"id": "spacexai/grok-stt", "name": "Grok STT", "creator": "spacexai", "in_use": True},
    ]
    options = load(path).options("vercel-api")
    names = {model: entry["name"] for model, entry in vercel.streaming_models().items()}
    assert model_name("vercel-api", options, names) == "Grok STT"
    assert model_name("vercel-api", options) == "spacexai/grok-stt"
