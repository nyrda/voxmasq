import asyncio
import wave

import pytest

from voxmasq.config import DEFAULT_INSTRUCTIONS, Config, load_files
from voxmasq.recording import record

# The instructions Voxmasq ships, such as send, type, and copy.
SHIPPED = load_files(DEFAULT_INSTRUCTIONS)


class ColdBackend:
    ready = False

    def __init__(self):
        self.loaded = asyncio.Event()
        self.audio = bytearray()
        self.cancelled = False
        self.finished = False

    async def prepare(self):
        await self.loaded.wait()
        self.ready = True

    async def begin(self, emit, terms=()):
        self.emit = emit

    async def send(self, pcm):
        self.audio.extend(pcm)

    async def finish(self):
        self.finished = True
        self.emit("test")
        return {}

    async def cancel(self):
        self.cancelled = True


class Overlay:
    def __init__(self):
        self.loading_states = []

    def loading(self, active):
        self.loading_states.append(active)

    def audio(self, pcm, sample_rate):
        pass

    def transcript(self, text):
        pass


def wav(path):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        output.writeframes(b"\x00\x40" * 16000)


@pytest.mark.asyncio
async def test_stop_during_reload_preserves_captured_audio(tmp_path):
    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    stop = asyncio.Event()
    listening = asyncio.Event()
    states = []
    overlay = Overlay()

    def state(value):
        states.append(value)
        if value == "recording":
            listening.set()

    task = asyncio.create_task(
        record(
            Config(backend="qwen-local", output="stdout", correction={"enabled": False}),
            backend,
            stop,
            state,
            sample=path,
            fast=True,
            indicator=overlay,
        )
    )
    await asyncio.wait_for(listening.wait(), 1)
    assert not backend.ready
    # The overlay says the model is loading until it is ready.
    assert overlay.loading_states == [True]
    # The producer can capture the entire sample while inference is unavailable.
    await asyncio.sleep(0.02)
    stop.set()
    backend.loaded.set()
    result = await asyncio.wait_for(task, 1)
    assert result["audio_seconds"] == 1
    assert bytes(backend.audio) == b"\x00\x00\x00\x3f" * 16000
    assert backend.finished and not backend.cancelled
    assert states == ["recording", "flushing", "draining"]
    assert overlay.loading_states == [True, False]


@pytest.mark.asyncio
async def test_cancel_during_reload_closes_capture(tmp_path):
    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    stop = asyncio.Event()
    listening = asyncio.Event()
    task = asyncio.create_task(
        record(
            Config(output="stdout", correction={"enabled": False}),
            backend,
            stop,
            lambda _: listening.set(),
            sample=path,
        )
    )
    await asyncio.wait_for(listening.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 1)
    assert stop.is_set() and backend.cancelled
    assert not backend.finished and not backend.audio


@pytest.mark.asyncio
async def test_streaming_corrections_flush_before_output_drain(tmp_path):
    from voxmasq.training import CaptureText

    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    backend.loaded.set()

    async def finish():
        backend.emit("key ")
        backend.emit("mask")
        return {}

    backend.finish = finish
    sink = CaptureText()
    result = await record(
        Config(output="keymasq"),
        backend,
        asyncio.Event(),
        lambda _: None,
        sample=path,
        fast=True,
        sink=sink,
        mappings={"key mask": "Keymasq"},
    )
    assert sink.text == "Keymasq"
    assert result["characters"] == len("Keymasq")


@pytest.mark.asyncio
async def test_revisions_recompute_vocabulary_and_training_snapshot(tmp_path):
    from voxmasq.backends import Transcript
    from voxmasq.training import CaptureText

    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    backend.loaded.set()
    sink = CaptureText()

    async def finish():
        backend.emit(Transcript("use key mask."))
        assert sink.text == "use Keymasq."
        backend.emit(Transcript("use key master."))
        assert sink.text == "use key master."
        backend.emit(Transcript("key mask", final=True))
        assert sink.text == "Keymasq"
        return {}

    backend.finish = finish
    result = await record(
        Config(),
        backend,
        asyncio.Event(),
        lambda _: None,
        sample=path,
        fast=True,
        sink=sink,
        mappings={"key mask": "Keymasq"},
    )
    assert sink.text == "Keymasq"
    assert result["characters"] == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("revisable", [False, True])
async def test_with_correction_only_the_final_transcript_is_delivered(
    tmp_path, delivered, revisable
):
    from voxmasq.backends import Transcript

    sent = delivered
    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    backend.loaded.set()

    async def finish():
        for version in ("Send it to key", "Send it to key mask, send."):
            backend.emit(Transcript(version) if revisable else version[len("Send it to key") :])
            # Revisions and deltas while flushing never reach the focused application.
            assert sent == []
        return {}

    backend.finish = finish
    backend.emit = None

    async def begin(emit, terms=()):
        backend.emit = emit
        if not revisable:
            emit("Send it to key")

    backend.begin = begin
    result = await record(
        Config(keymasq={"session_socket": "/unused"}, correction={"timeout_seconds": 2}),
        backend,
        asyncio.Event(),
        lambda _: None,
        sample=path,
        fast=True,
        mappings={"key mask": "Keymasq"},
    )
    # Without a correction engine, the spoken send is matched exactly.
    assert sent == [
        ("clipboard", "Send it to Keymasq"),
        ("keymasq", "<shortcut:shift+insert><wait:150><enter>"),
    ]
    assert result["instructions"] == ["send"] and result["insert"] == "paste"


@pytest.mark.asyncio
async def test_text_a_spoken_prompt_missed_is_only_copied(tmp_path, delivered):
    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    backend.loaded.set()

    async def finish():
        backend.emit("Translate to English, guten Morgen, send.")
        return {}

    backend.finish = finish
    translate = {"say": ["translate to {language}"], "prompt": "Translate into {language}."}
    result = await record(
        Config(
            keymasq={"session_socket": "/unused"},
            correction={"timeout_seconds": 2},
            instructions={**SHIPPED, "translate": translate},
        ),
        backend,
        asyncio.Event(),
        lambda _: None,
        sample=path,
        fast=True,
    )
    # Without a correction engine, nothing was translated: neither the German text
    # nor the Enter of "send" reaches the application.
    assert delivered == [("clipboard", "guten Morgen")]
    assert result["instructions"] == ["translate", "send"] and result["insert"] == "clipboard"


@pytest.mark.asyncio
@pytest.mark.parametrize("revisable", [False, True])
@pytest.mark.parametrize("spacing", [False, True])
@pytest.mark.parametrize(
    "text, expected", [("Hello.", "Hello. "), ("Hello. ", "Hello. "), ("", "")]
)
async def test_completed_dictations_are_separated(
    tmp_path, monkeypatch, revisable, text, expected, spacing
):
    from voxmasq import output
    from voxmasq.backends import Transcript

    typed = []

    class Session:
        async def connect(self, path):
            return self

        async def request(self, payload):
            typed.append(payload["text"])
            return {"playback_id": "test"}

        async def completion(self, ident):
            pass

        async def close(self):
            pass

    monkeypatch.setattr(output, "Session", Session)
    path = tmp_path / "sample.wav"
    wav(path)
    for _ in range(2):
        backend = ColdBackend()
        backend.loaded.set()

        async def finish(b=backend):
            b.emit(Transcript(text, final=True) if revisable else text)
            return {}

        backend.finish = finish
        await record(
            Config(
                keymasq={"session_socket": "/unused", "trailing_space": spacing},
                correction={"enabled": False},
            ),
            backend,
            asyncio.Event(),
            lambda _: None,
            sample=path,
            fast=True,
        )
    assert "".join(typed) == (expected if spacing else text) * 2


@pytest.mark.asyncio
async def test_final_space_is_sent_before_backend_cleanup_returns(tmp_path, monkeypatch):
    from voxmasq import output
    from voxmasq.backends import Transcript

    sent = asyncio.Event()
    typed = []

    class Session:
        async def connect(self, path):
            return self

        async def request(self, payload):
            typed.append(payload["text"])
            sent.set()
            return {"playback_id": "test"}

        async def completion(self, ident):
            pass

        async def close(self):
            pass

    monkeypatch.setattr(output, "Session", Session)
    sample = tmp_path / "sample.wav"
    wav(sample)
    backend = ColdBackend()
    backend.loaded.set()

    async def finish():
        backend.emit(Transcript("Done.", final=True))
        # Simulate cleanup blocked until output has already received the separator.
        await asyncio.wait_for(sent.wait(), 1)
        assert typed == ["Done. "]
        return {}

    backend.finish = finish
    await record(
        Config(keymasq={"session_socket": "/unused"}, correction={"enabled": False}),
        backend,
        asyncio.Event(),
        lambda _: None,
        sample=sample,
        fast=True,
    )
    assert typed == ["Done. "]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "spoken, expected",
    [
        # Chosen controls come first, and a spoken insert mode overrides a chosen one.
        (
            "Type out, good morning.",
            [("clipboard", "good morning."), ("keymasq", "<macro:G>good morning.")],
        ),
        ("Good morning.", [("clipboard", "Good morning.")]),
        # A chosen instruction that is also said applies once.
        ("Guild chat, type, hi.", [("clipboard", "hi."), ("keymasq", "<macro:G>hi.")]),
        # A spoken insert mode still wins when it was also chosen.
        ("Copy, type, hi.", [("clipboard", "hi."), ("keymasq", "<macro:G>hi.")]),
        # A recording without text or spoken instructions sends nothing.
        ("", []),
    ],
)
async def test_instructions_chosen_or_always_on_count_as_said_first(
    tmp_path, delivered, spoken, expected
):
    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    backend.loaded.set()

    async def finish():
        backend.emit(spoken)
        return {}

    backend.finish = finish
    # One is chosen for this dictation, the other applies to every dictation.
    guild = {"say": ["guild chat"], "before": "<macro:G>", "always": True}
    config, chosen = Config(
        keymasq={"session_socket": "/unused"},
        correction={"timeout_seconds": 2},
        instructions={**SHIPPED, "guild": guild},
    ).choose(["copy"])
    await record(
        config, backend, asyncio.Event(), lambda _: None, sample=path, fast=True, chosen=chosen
    )
    assert delivered == expected


@pytest.mark.asyncio
async def test_a_spoken_discard_drops_the_text_and_every_instruction(tmp_path, delivered):
    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    backend.loaded.set()

    async def finish():
        backend.emit("Pull the bore, send, scratch that.")
        return {}

    backend.finish = finish
    party = {"before": "/p ", "after": "<enter>"}
    scratch = {"say": ["scratch that"], "at": "end", "discard": True}
    config, chosen = Config(
        keymasq={"session_socket": "/unused"},
        correction={"timeout_seconds": 2},
        instructions={**SHIPPED, "party": party, "scratch": scratch},
    ).choose(["party"])
    result = await record(
        config, backend, asyncio.Event(), lambda _: None, sample=path, fast=True, chosen=chosen
    )
    # Nothing is copied, and neither the chosen party chat keys nor the spoken Enter play.
    assert delivered == []
    assert result["discarded"] is True and result["instructions"] == ["send", "scratch"]


TYPED = [("keymasq", "<macro:P>Hello"), ("keymasq", "<enter>")]


@pytest.mark.asyncio
@pytest.mark.parametrize("revisable", [False, True])
@pytest.mark.parametrize(
    "spoken, expected",
    [
        ("Hello", TYPED),
        # Nothing typed: no macro and no Enter.
        ("", []),
    ],
)
async def test_live_typing_plays_chosen_controls_around_the_text(
    tmp_path, delivered, revisable, spoken, expected
):
    from voxmasq.backends import Transcript

    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    backend.loaded.set()

    async def finish():
        backend.emit(Transcript(spoken, final=True) if revisable else spoken)
        return {}

    backend.finish = finish
    # Always-on instructions that live typing cannot honor are left out.
    tidy = {"prompt": "Clean it up.", "always": True}
    config, chosen = Config(
        keymasq={"session_socket": "/unused"},
        correction={"enabled": False},
        instructions={**SHIPPED, "party": {"before": "<macro:P>"}, "tidy": tidy},
    ).choose(["party", "send", "type"])
    await record(
        config, backend, asyncio.Event(), lambda _: None, sample=path, fast=True, chosen=chosen
    )
    # Controls replace the trailing space, as with delivered text.
    assert delivered == expected


@pytest.mark.parametrize(
    "names, error",
    [(["clean-up"], "A prompt needs correction on"), (["copy"], "cannot paste or only copy")],
)
def test_live_typing_rejects_choices_it_cannot_honor(names, error):
    with pytest.raises(ValueError, match=error):
        Config(correction={"enabled": False}).choose(names)


@pytest.mark.asyncio
@pytest.mark.parametrize("insert", ["paste", "type"])
async def test_clipboard_fallback_updates_reported_delivery_mode(
    tmp_path, delivered, monkeypatch, insert
):
    from voxmasq import output

    async def fail_copy(text):
        raise output.ClipboardError("Clipboard copy failed: wl-copy is not installed")

    monkeypatch.setattr(output, "copy", fail_copy)
    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    backend.loaded.set()

    async def finish():
        backend.emit("Hello.")
        return {}

    backend.finish = finish
    final = {}
    metrics = await record(
        Config(
            keymasq={"session_socket": "/unused", "insert": insert},
            correction={"timeout_seconds": 2},
        ),
        backend,
        asyncio.Event(),
        lambda _: None,
        sample=path,
        fast=True,
        on_final=final.update,
    )
    assert metrics["insert"] == "type"
    assert final["delivery"]["mode"] == "type"
    assert final["delivery"]["copy"] is False
    assert final["delivery"]["paste_shortcut"] is None
    assert delivered == [("keymasq", "Hello. ")]
