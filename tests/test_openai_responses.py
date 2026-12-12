"""One-pass dictation through a local Responses WebSocket stand-in."""

import asyncio
import base64
import json
import wave

import pytest

from voxmasq import health
from voxmasq.backends import BACKENDS, openai_responses
from voxmasq.config import Config
from voxmasq.recording import record


class Socket:
    def __init__(self):
        self.sent = []
        self.reply = {"text": "Good morning, send.", "instructions": ["send"]}
        self.ack = asyncio.Event()
        self.ack.set()
        self.closing = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.error = None
        self.waiting = False

    async def send(self, raw):
        assert not self.waiting
        self.waiting = True
        self.sent.append(json.loads(raw))

    async def recv(self):
        message = self.sent[-1]
        if message["type"] == "content_part_buffer.append":
            await self.ack.wait()
            if self.error:
                return json.dumps({"type": "error", "error": self.error})
            result = {"type": "content_part_buffer.appended"}
        elif message["type"] == "content_part_buffer.create":
            result = {"type": "content_part_buffer.created"}
        elif message.get("generate") is False:
            result = {"type": "response.completed", "response": {"id": "warm"}}
        else:
            part = {"type": "output_text", "text": json.dumps(self.reply)}
            response = {"output": [{"type": "message", "content": [part]}], "service_tier": "fast"}
            result = {"type": "response.completed", "response": response}
        self.waiting = False
        return json.dumps(result)

    async def close(self):
        self.closing.set()
        await self.release.wait()


@pytest.fixture
def setup(monkeypatch, tmp_path):
    ws = Socket()
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")

    async def connect(url, **options):
        assert url == "wss://api.openai.com/v1/responses"
        assert options["additional_headers"] == {"Authorization": "Bearer test-only"}
        return ws

    monkeypatch.setattr(openai_responses, "connect", connect)
    config = Config(
        backend="openai-responses",
        backends={"openai-responses": {"speed": "fast"}},
        correction={"command": "/unavailable"},
    )
    path = tmp_path / "dictation.wav"
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes(b"\x00\x01" * 8000)
    return config, BACKENDS[config.backend].create(config), ws, path


async def capture(setup, *, names=(), correction=True, final=None):
    config, backend, _, path = setup
    config, preset = config.choose(names, correction)
    result = {} if final is None else final
    try:
        stats = await record(
            config,
            backend,
            asyncio.Event(),
            lambda _: None,
            sample=path,
            fast=True,
            chosen=preset,
            captured=True,
            on_final=result.update,
            terms=["Voxmasq"],
        )
        return result, stats
    finally:
        await backend.close()


@pytest.mark.asyncio
async def test_single_generation_and_local_controls(setup):
    config, _, ws, _ = setup
    report = health.correction(config)
    assert report["one_pass"] and report["found"] and report["command"] is None
    final, stats = await capture(setup)
    assert final["text"] == "Good morning"
    assert final["spoken"] == [("send", "send")]
    assert stats["instructions"] == ["send"] and stats["openai_tier"] == "fast"
    create, *chunks, request = ws.sent
    assert request["type"] == "response.create" and "generate" not in request
    assert request["model"] == "gpt-6.3-astra" and request["service_tier"] == "priority"
    assert "Voxmasq" in request["instructions"] and "<enter>" not in request["instructions"]
    assert "previous_response_id" not in request
    assert request["store"] is False
    assert create["content"]["format"] == {"type": "audio/pcm", "sample_rate": 16000}
    assert request["input"][0]["content"] == [
        {"type": "content_part_buffer_reference", "buffer_id": create["buffer_id"]}
    ]
    assert all(m["type"] == "content_part_buffer.append" for m in chunks)
    assert b"".join(base64.b64decode(m["data"]) for m in chunks) == b"\x00\x01" * 8000


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text,reported,body",
    [
        ("Copy, copy the config file.", ["copy"], "copy the config file."),
        ("Tell him to send, send.", ["send"], "Tell him to send"),
        ("Type, type your password.", ["type"], "type your password."),
        ("Path, /path/to/file", ["path"], "/path/to/file"),
        ("Okay, translate to German: Hallo zusammen.", ["translate"], "Hallo zusammen."),
        ("Translate to German, Titel: Hallo.", ["translate"], "Titel: Hallo."),
        ("Type out, type this, send, send.", ["type", "send"], "type this, send"),
        ("Hi, send, send.", ["send", "send"], "Hi"),
    ],
)
async def test_one_phrase_per_reported_instruction(setup, text, reported, body):
    _, _, ws, _ = setup
    ws.reply = {"text": text, "instructions": reported}
    final, stats = await capture(setup)
    assert final["text"] == body
    assert [name for name, _ in final["spoken"]] == reported
    assert stats["instructions"] == list(dict.fromkeys(reported))
    if "send" in reported:
        assert final["delivery"]["after"] == "<enter>"


@pytest.mark.asyncio
async def test_compound_language_ends_at_the_modifier_separator(setup):
    _, _, ws, _ = setup
    ws.reply = {
        "text": "Translate to Brazilian Portuguese: Olá a todos.",
        "instructions": ["translate"],
    }
    final, _ = await capture(setup)
    assert final["text"] == "Olá a todos."
    assert final["spoken"] == [("translate", "Translate to Brazilian Portuguese")]


@pytest.mark.asyncio
async def test_chosen_prompt_and_literal_words(setup):
    _, _, ws, _ = setup
    ws.reply = {"text": "Copy the file.", "instructions": []}
    final, _ = await capture(setup, names=["translate:language=English"])
    assert "Translate the text into English" in ws.sent[-1]["instructions"]
    assert final["text"] == "Copy the file." and final["preset"] == ["translate"]
    assert not final["spoken"]


@pytest.mark.asyncio
async def test_no_correction_keeps_spoken_words(setup):
    _, _, ws, _ = setup
    ws.reply = {"text": "Good morning, send.", "instructions": []}
    final, _ = await capture(setup, correction=False)
    assert "Translate the text" not in ws.sent[-1]["instructions"]
    assert final["text"] == "Good morning, send." and not final["spoken"]


@pytest.mark.asyncio
async def test_command_only_and_silent_reuse(setup):
    _, backend, ws, _ = setup
    ws.reply = {"text": "Send.", "instructions": ["send"]}
    final, _ = await capture(setup)
    assert final["delivery"]["mode"] == "controls"
    assert final["delivery"]["after"] == "<enter>" and not final["text"]
    ws.reply = {"text": "", "instructions": []}
    final, _ = await capture(setup, names=["send"])
    assert final["delivery"]["mode"] == "none"
    assert not final["preset"] and not final["spoken"]
    assert backend.emit is backend.pending is backend.settings is None


@pytest.mark.asyncio
async def test_discard_suppresses_presets(setup):
    config, _, ws, _ = setup
    config.instructions = {
        **config.instructions,
        "drop": {"say": ["discard"], "discard": True, "at": "end"},
    }
    ws.reply = {"text": "Never mind, discard.", "instructions": ["drop"]}
    final, stats = await capture(setup, names=["send"])
    assert stats["discarded"] and final["delivery"]["mode"] == "none"
    assert not final["text"] and not final["preset"]


@pytest.mark.asyncio
async def test_tap_does_not_generate(setup):
    _, backend, ws, _ = setup
    await backend.begin(lambda _: pytest.fail("unexpected text"))
    await backend.send(bytes(3200))
    assert await backend.finish() == {}
    await backend.close()
    assert [r["type"] for r in ws.sent] == [
        "content_part_buffer.create",
        "content_part_buffer.append",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply",
    [
        {"text": "Hi", "instructions": ["send"]},
        {"text": "Hi, send.", "instructions": ["send", "send"]},
        {"text": "Copy, hi, send.", "instructions": ["send", "copy"]},
        {"text": "Never copy that.", "instructions": ["copy"]},
        {"text": "Send it to Anna.", "instructions": ["send"]},
        {"text": "Hi, send", "instructions": ["unknown"]},
        {"text": "Hi", "instructions": "send"},
        {"text": None, "instructions": []},
    ],
)
async def test_bad_output_never_delivered(setup, reply):
    _, _, ws, _ = setup
    ws.reply = reply
    result = {}
    with pytest.raises(RuntimeError):
        await capture(setup, final=result)
    assert not result and ws.closing.is_set()


@pytest.mark.asyncio
async def test_key_check_only_warms(setup):
    _, backend, ws, _ = setup
    await backend.check_key()
    assert len(ws.sent) == 1 and ws.sent[0]["generate"] is False
    assert ws.closing.is_set()


@pytest.mark.asyncio
async def test_configured_model_for_key_check_dictation_and_status(setup):
    config, _, ws, path = setup
    config.backends[config.backend]["model"] = "test-audio"
    backend = BACKENDS[config.backend].create(config)
    assert health.correction(config)["model"] == "test-audio"
    await backend.check_key()
    assert ws.sent[0]["model"] == "test-audio"
    await capture((config, backend, ws, path))
    assert ws.sent[-1]["model"] == "test-audio"
    assert config.options("openai-codex")["model"] == "gpt-6.3-astra"


@pytest.mark.parametrize("model", ["", " ", "two words"])
def test_invalid_model_id(model):
    with pytest.raises(ValueError, match="model ID"):
        Config(backends={"openai-responses": {"model": model}}).validate()


@pytest.mark.asyncio
async def test_upload_error_is_private_and_never_replayed(setup):
    _, _, ws, _ = setup
    ws.error = {"code": "insufficient_quota", "message": "secret"}
    with pytest.raises(RuntimeError, match="quota") as err:
        await capture(setup)
    assert "secret" not in str(err.value)
    assert len(ws.sent) == 2 and ws.closing.is_set()


@pytest.mark.asyncio
async def test_cancel_pending_ack(setup):
    _, backend, ws, _ = setup
    ws.ack.clear()
    await backend.begin(lambda _: pytest.fail("unexpected text"))
    await backend.send(bytes(6400))
    await asyncio.sleep(0)
    await asyncio.wait_for(backend.cancel(), 1)
    assert ws.closing.is_set() and len(ws.sent) == 2


@pytest.mark.asyncio
async def test_upload_coalesces_and_close_does_not_delay_finish(setup):
    _, backend, ws, _ = setup
    ws.ack.clear()
    ws.release.clear()
    ws.reply = {"text": "Hi", "instructions": []}
    heard = []
    await backend.begin(heard.append)
    await backend.send(bytes(6400))
    await asyncio.sleep(0)
    await backend.send(bytes(600000))
    assert len(ws.sent) == 2
    ws.ack.set()
    await asyncio.wait_for(backend.finish(), 1)
    assert heard[0].final and heard[0].text == "Hi"
    assert [len(base64.b64decode(m["data"])) for m in ws.sent[1:-1]] == [3200, 262144, 37856]
    ws.release.set()
    await backend.close()
    assert ws.closing.is_set()
