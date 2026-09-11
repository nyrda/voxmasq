import asyncio
import wave

import pytest

from voxmasq.config import Config
from voxmasq.recording import record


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

    async def begin(self, emit):
        self.emit = emit

    async def send(self, pcm):
        self.audio.extend(pcm)

    async def finish(self):
        self.finished = True
        self.emit("test")
        return {}

    async def cancel(self):
        self.cancelled = True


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

    def state(value):
        states.append(value)
        if value == "recording":
            listening.set()

    task = asyncio.create_task(
        record(
            Config(output="stdout"),
            backend,
            stop,
            state,
            sample=path,
            fast=True,
        )
    )
    await asyncio.wait_for(listening.wait(), 1)
    assert not backend.ready
    # The producer can capture the entire sample while inference is unavailable.
    await asyncio.sleep(0.02)
    stop.set()
    backend.loaded.set()
    result = await asyncio.wait_for(task, 1)
    assert result["audio_seconds"] == 1
    assert bytes(backend.audio) == b"\x00\x00\x00\x3f" * 16000
    assert backend.finished and not backend.cancelled
    assert states == ["recording", "flushing", "draining"]


@pytest.mark.asyncio
async def test_cancel_during_reload_closes_capture(tmp_path):
    path = tmp_path / "sample.wav"
    wav(path)
    backend = ColdBackend()
    stop = asyncio.Event()
    listening = asyncio.Event()
    task = asyncio.create_task(
        record(
            Config(output="stdout"),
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
