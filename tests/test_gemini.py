import asyncio
import base64
import json
import wave
from contextlib import asynccontextmanager

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from voxmasq import recording
from voxmasq.backends import Transcript, gemini
from voxmasq.config import Config
from voxmasq.recording import record
from voxmasq.training import CaptureText

START = {"realtimeInput": {"activityStart": {}}}
END = {"realtimeInput": {"activityEnd": {}}}


def interim(text):
    return {"serverContent": {"interimInputTranscription": {"text": text}}}


async def finished(ws, text):
    # Gemini's order after activityEnd: the transcript, generationComplete, ACTIVITY_END.
    await ws.send(json.dumps({"serverContent": {"inputTranscription": {"text": text}}}))
    await ws.send(json.dumps({"serverContent": {"generationComplete": True}}))
    await ended(ws)


async def ended(ws):
    await ws.send(json.dumps({"serverContent": {}, "voiceActivity": {"type": "ACTIVITY_END"}}))


async def session(ws):
    assert ws.request.headers["x-goog-api-key"] == "test-only"
    setup = json.loads(await ws.recv())["setup"]
    await ws.send(json.dumps({"setupComplete": {}}))
    assert json.loads(await ws.recv()) == START
    return setup


async def turn_audio(ws):
    audio = bytearray()
    while (event := json.loads(await ws.recv())) != END:
        chunk = event["realtimeInput"]["audio"]
        assert chunk["mimeType"] == "audio/pcm;rate=16000"
        audio.extend(base64.b64decode(chunk["data"]))
    return bytes(audio)


@asynccontextmanager
async def serving(monkeypatch, peer):
    async with serve(peer, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(
            gemini, "connect", lambda url, **kw: connect(f"ws://127.0.0.1:{port}", **kw)
        )
        yield


@pytest.fixture
def backend(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    return gemini.Backend(Config(backend="gemini-api").options())


@pytest.mark.asyncio
async def test_one_turn_streams_a_draft_and_the_final_transcript_replaces_it(monkeypatch, backend):
    heard, setups, audio = [], [], []
    drafted = asyncio.Event()

    async def peer(ws):
        setups.append(await session(ws))
        # Interims are the whole turn so far, sent again unchanged while speech pauses.
        for text in [" Send it", "Send it", "Send it to Mark"]:
            await ws.send(json.dumps(interim(text)))
        audio.append(await turn_audio(ws))
        await finished(ws, "Send it to Martin.")
        await ws.wait_closed()

    def emit(event):
        heard.append(event)
        if event.text == "Send it to Mark":
            drafted.set()

    async with serving(monkeypatch, peer):
        try:
            await backend.begin(emit)
            await backend.send(bytes(1600 * 4))
            await asyncio.wait_for(drafted.wait(), 2)
            await asyncio.wait_for(backend.finish(), 2)
        finally:
            await backend.close()
    assert heard == [
        Transcript("Send it"),
        Transcript("Send it to Mark"),
        Transcript("Send it to Martin.", final=True),
    ]
    assert audio == [bytes(1600 * 2)]
    # Google's own speech detection would split the recording at pauses.
    assert setups[0]["realtimeInputConfig"] == {"automaticActivityDetection": {"disabled": True}}
    assert setups[0]["model"] == "models/gemini-transcribe-live-1"
    # Verbatim transcription is Google's default, so it sends no mode.
    assert "mode" not in setups[0]["inputAudioTranscription"]
    assert backend.ws is None


@pytest.mark.asyncio
async def test_vocabulary_reaches_gemini_as_custom_vocabulary(
    monkeypatch, backend, tmp_path, capsys
):
    sample = tmp_path / "sample.wav"
    with wave.open(str(sample), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        output.writeframes(b"\x00\x40" * 8000)
    transcriptions = []

    async def peer(ws):
        transcriptions.append((await session(ws))["inputAudioTranscription"])
        await turn_audio(ws)
        await finished(ws, "Ship Hyprland.")
        await ws.wait_closed()

    many = [f"term{i}" for i in range(1001)]
    config = Config(backend="gemini-api", output="stdout", correction={"enabled": False})
    async with serving(monkeypatch, peer):
        try:
            for terms in (["Hyprland", " Hyprland "], many):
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
                    terms=terms,
                )
                assert sink.text == "Ship Hyprland."
        finally:
            await backend.close()
    assert transcriptions[0] == {"customVocabulary": ["Hyprland", "Keymasq"]}
    # Google refuses the whole session for more than 1000 terms.
    assert len(transcriptions[1]["customVocabulary"]) == 1000
    assert "uses the first 1000 of 1002 vocabulary hints" in capsys.readouterr().err


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "drafts, text, end",
    [
        # As for silence: neither a transcript nor generationComplete, only the end.
        ([], "", {"serverContent": {}, "voiceActivity": {"type": "ACTIVITY_END"}}),
        # A turn Gemini closes without a transcript keeps what the draft heard.
        (["Hello there"], "Hello there", {"serverContent": {"generationComplete": True}}),
        (["Hello there"], "Hello there", {"serverContent": {"turnComplete": True}}),
    ],
    ids=["silence", "draft", "turn-complete"],
)
async def test_a_turn_ended_without_a_transcript_waits_briefly_for_it(
    monkeypatch, backend, drafts, text, end
):
    monkeypatch.setattr(gemini, "LATE_FINAL_SECONDS", 0.05)
    heard = []

    async def peer(ws):
        await session(ws)
        for draft in drafts:
            await ws.send(json.dumps(interim(draft)))
        await turn_audio(ws)
        await ws.send(json.dumps(end))
        await ws.wait_closed()

    async with serving(monkeypatch, peer):
        try:
            await backend.begin(heard.append)
            await backend.send(bytes(1600 * 4))
            await asyncio.wait_for(backend.finish(), 2)
        finally:
            await backend.close()
    assert heard[-1] == Transcript(text, final=True)


@pytest.mark.asyncio
async def test_a_final_transcript_after_the_end_of_the_turn_is_used(monkeypatch, backend):
    heard = []

    async def peer(ws):
        await session(ws)
        await ws.send(json.dumps(interim("Send it to Mark")))
        await turn_audio(ws)
        # Google does not order the transcript with the turn's other messages.
        await ws.send(json.dumps({"serverContent": {"generationComplete": True}}))
        await ended(ws)
        await asyncio.sleep(0.2)
        await ws.send(
            json.dumps({"serverContent": {"inputTranscription": {"text": "Send it to Martin."}}})
        )
        await ws.wait_closed()

    async with serving(monkeypatch, peer):
        try:
            await backend.begin(heard.append)
            await backend.send(bytes(1600 * 4))
            await asyncio.wait_for(backend.finish(), 2)
        finally:
            await backend.close()
    assert heard == [Transcript("Send it to Mark"), Transcript("Send it to Martin.", final=True)]


SENTENCES = "Open the docs and run the tests. Then push the branch and open a pull request. "


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "draft, final, kept",
    [
        # Gemini can drop repeated speech from the final transcript.
        (SENTENCES * 3, SENTENCES, SENTENCES * 3),
        # A final that formats the draft more briefly is still the final.
        ("That is one hundred percent right.", "That is 100% right.", "That is 100% right."),
    ],
    ids=["dropped", "formatted"],
)
async def test_the_draft_replaces_a_final_transcript_only_when_it_dropped_speech(
    monkeypatch, backend, capsys, draft, final, kept
):
    heard = []

    async def peer(ws):
        await session(ws)
        await ws.send(json.dumps(interim(draft)))
        await turn_audio(ws)
        await finished(ws, final)
        await ws.wait_closed()

    async with serving(monkeypatch, peer):
        try:
            await backend.begin(heard.append)
            await backend.send(bytes(1600 * 4))
            await asyncio.wait_for(backend.finish(), 2)
        finally:
            await backend.close()
    assert heard[-1] == Transcript(kept.strip(), final=True)
    dropped = "final transcript dropped speech" in capsys.readouterr().err
    assert dropped == (kept != final)


@pytest.mark.asyncio
async def test_smart_mode_asks_for_smart_transcription_and_keeps_its_shorter_final(
    monkeypatch, capsys
):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    config = Config(backend="gemini-api", backends={"gemini-api": {"mode": "smart"}})
    backend = gemini.Backend(config.options())
    heard, setups = [], []
    # Interims stay literal, and the final drops the fillers and the false start.
    draft = "So um the the meeting is on Monday, uh, no wait, Friday at ten, um, yeah, I think."
    final = "The meeting is on Friday at 10."

    async def peer(ws):
        setups.append(await session(ws))
        await ws.send(json.dumps(interim(draft)))
        await turn_audio(ws)
        await finished(ws, final)
        await ws.wait_closed()

    async with serving(monkeypatch, peer):
        try:
            await backend.begin(heard.append)
            await backend.send(bytes(1600 * 4))
            await asyncio.wait_for(backend.finish(), 2)
        finally:
            await backend.close()
    assert setups[0]["inputAudioTranscription"] == {"mode": "SMART"}
    assert heard == [Transcript(draft), Transcript(final, final=True)]
    assert "dropped speech" not in capsys.readouterr().err


async def refuse(ws, reason):
    # Google refuses a session by closing the socket with a reason instead of setupComplete.
    await ws.recv()
    await ws.close(1008, f"{reason} test-only")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, message",
    [
        ("API key not valid. Please pass a valid API key.", "Gemini rejected the API key"),
        (
            "custom_vocabulary cannot contain more than 1000 entries.",
            "Gemini rejected the vocabulary hints",
        ),
    ],
)
async def test_a_refused_session_names_the_cause_and_closes_capture(
    monkeypatch, backend, reason, message
):
    capture_closed = asyncio.Event()

    async def source(*args, **kw):
        try:
            yield bytes(320)
        finally:
            capture_closed.set()

    monkeypatch.setattr(recording, "frames", source)
    config = Config(backend="gemini-api", output="stdout", correction={"enabled": False})
    async with serving(monkeypatch, lambda ws: refuse(ws, reason)):
        with pytest.raises(RuntimeError, match=message) as error:
            await asyncio.wait_for(
                recording.record(config, backend, asyncio.Event(), lambda s: None), 2
            )
    assert "test-only" not in str(error.value)
    assert capture_closed.is_set()
    assert backend.ws is None


@pytest.mark.asyncio
async def test_the_key_check_reports_a_rejected_key(monkeypatch, backend):
    async with serving(monkeypatch, lambda ws: refuse(ws, "API key not valid.")):
        with pytest.raises(RuntimeError, match="Gemini rejected the API key") as error:
            await asyncio.wait_for(backend.check_key(), 2)
    assert "test-only" not in str(error.value)
    assert backend.ws is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, message",
    [
        ("Resource has been exhausted (e.g. check quota).", "Gemini quota, rate, or spend limit"),
        ("Internal error encountered.", "Gemini disconnected before transcription finished"),
    ],
)
async def test_a_session_closed_before_stop_names_the_cause(monkeypatch, backend, reason, message):
    async def peer(ws):
        await session(ws)
        await ws.close(1011, f"{reason} test-only")

    async with serving(monkeypatch, peer):
        try:
            await backend.begin(lambda _: None)
            # The close arrives while recording, before stop sends activityEnd.
            with pytest.raises(RuntimeError):
                await asyncio.wait_for(asyncio.shield(backend.done), 2)
            for step in (backend.send(bytes(1600 * 4)), backend.finish()):
                with pytest.raises(RuntimeError, match=message) as error:
                    await asyncio.wait_for(step, 2)
                assert "test-only" not in str(error.value)
        finally:
            await backend.close()
    assert backend.ws is None
