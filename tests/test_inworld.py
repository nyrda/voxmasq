import asyncio
import base64
import json

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from voxmasq.backends import Transcript, inworld, muse
from voxmasq.config import Config


@pytest.mark.asyncio
@pytest.mark.parametrize("tail", [False, True])
async def test_inworld_natural_turns_revisions_and_stop_at_boundary(monkeypatch, tail):
    monkeypatch.setenv("INWORLD_API_KEY", "test-only")
    received = []
    audio = []
    finalized = asyncio.Event()

    async def peer(ws):
        assert ws.request.headers["Authorization"] == "Basic test-only"
        config = json.loads(await ws.recv())["transcribeConfig"]
        assert config["modelId"] == inworld.MODEL
        assert "inworldSttV1Config" not in config
        for text in ["Send it to Mark.", "Send it to Martin."]:
            await ws.send(json.dumps({"result": {"transcription": {"transcript": text}}}))
        while True:
            request = json.loads(await ws.recv())
            if "audioChunk" in request:
                audio.append(base64.b64decode(request["audioChunk"]["content"]))
                if len(audio) == 1:
                    await ws.send(
                        json.dumps(
                            {
                                "result": {
                                    "transcription": {
                                        "transcript": "Send it to Martin.",
                                        "isFinal": True,
                                    }
                                }
                            }
                        )
                    )
            elif "endTurn" in request:
                text = "" if len(audio) == 1 else "Tomorrow."
                await ws.send(
                    json.dumps(
                        {
                            "result": {
                                "transcription": {
                                    "transcript": text,
                                    "isFinal": True,
                                }
                            }
                        }
                    )
                )
            elif "closeStream" in request:
                await ws.send(json.dumps({"result": {"usage": {"transcribedAudioMs": 21000}}}))
                break
        await ws.wait_closed()

    async with serve(peer, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(
            inworld, "connect", lambda url, **kw: connect(f"ws://127.0.0.1:{port}", **kw)
        )
        backend = inworld.Backend(Config(backend="inworld-api").options())
        try:
            await backend.prepare()

            def emit(event):
                received.append(event)
                if event.text == "Send it to Martin." and len(received) >= 3:
                    finalized.set()

            await backend.begin(emit)
            await asyncio.wait_for(backend.send(bytes(20 * 16000 * 4)), 2)
            await asyncio.wait_for(finalized.wait(), 2)
            if tail:
                await backend.send(bytes(16000 * 4))
            await asyncio.wait_for(backend.finish(), 2)
        finally:
            await backend.close()
    assert received[:2] == [Transcript("Send it to Mark."), Transcript("Send it to Martin.")]
    expected = "Send it to Martin. Tomorrow." if tail else "Send it to Martin."
    assert received[-1].text == expected
    assert sum(map(len, audio)) == (21 if tail else 20) * 32000


def test_muse_accepts_word_corrections_and_empty_final():
    backend = muse.Backend({})
    backend.transcript = ""
    backend.finishing = False
    heard = []
    for text in ["Mark.", "Martin.", ""]:
        assert not backend._handle({"type": "transcript", "transcript": text}, heard.append)
    backend.finishing = True
    assert backend._handle({"type": "transcript", "transcript": "", "final": True}, heard.append)
    assert heard == [
        Transcript("Mark."),
        Transcript("Martin."),
        Transcript(""),
        Transcript("", True),
    ]


def test_inworld_credentials_and_error_redaction(monkeypatch, tmp_path):
    monkeypatch.setenv("MISTRAL_API_KEY", "wrong-provider")
    monkeypatch.delenv("INWORLD_API_KEY", raising=False)
    backend = inworld.Backend({"api_key_file": str(tmp_path / "absent")})
    with pytest.raises(ValueError, match="configure inworld-api"):
        backend.validate()
    monkeypatch.setenv("INWORLD_API_KEY", "test-inworld")
    backend.validate()
    with pytest.raises(RuntimeError, match="Inworld transcription failed") as error:
        backend._handle({"error": {"message": "secret test-inworld"}}, lambda _: None)
    assert "test-inworld" not in str(error.value)
    config = Config(backend="inworld-api")
    assert config.options()["chunk_ms"] == 80
    assert config.options()["api_key_file"].endswith("/credentials/inworld-api")


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [False, True])
async def test_inworld_rejects_failure_without_final(monkeypatch, error):
    monkeypatch.setenv("INWORLD_API_KEY", "test-only")

    async def peer(ws):
        await ws.recv()
        await ws.recv()
        if error:
            await ws.send(json.dumps({"error": {"code": 7, "message": "secret test-only"}}))
        else:
            await ws.close(1011, "secret test-only")

    async with serve(peer, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(
            inworld, "connect", lambda url, **kw: connect(f"ws://127.0.0.1:{port}", **kw)
        )
        backend = inworld.Backend(Config(backend="inworld-api").options())
        try:
            await backend.begin(lambda _: None)
            await backend.send(bytes(16000 * 4))
            with pytest.raises(RuntimeError) as failure:
                await asyncio.wait_for(asyncio.shield(backend.done), 2)
            assert "test-only" not in str(failure.value)
        finally:
            await backend.close()
        assert backend.ws is None
