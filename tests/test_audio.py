import asyncio
import wave

import pytest

from voxmasq.audio import frames


def sample(path, seconds):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(bytes(int(seconds * 32000)))


@pytest.mark.asyncio
async def test_sample_tail_and_limit_are_exact(tmp_path):
    path = tmp_path / "sample.wav"
    sample(path, 1)
    stop = asyncio.Event()
    states = []
    chunks = [
        chunk
        async for chunk in frames(
            "auto",
            stop,
            160,
            0.35,
            lambda reason=None: states.append(reason),
            sample=path,
            fast=True,
        )
    ]
    assert list(map(len, chunks)) == [10240, 10240, 1920]
    assert stop.is_set()
    assert states == [None, "duration_limit"]


@pytest.mark.asyncio
async def test_cancel_with_full_sample_queue_does_not_hang(tmp_path):
    path = tmp_path / "sample.wav"
    sample(path, 60)
    source = frames("auto", asyncio.Event(), 160, 60, lambda: None, sample=path, fast=True)
    assert await anext(source)
    await asyncio.sleep(0.05)
    await asyncio.wait_for(source.aclose(), 1)


@pytest.mark.asyncio
async def test_stop_interrupts_paced_sample_wait(tmp_path):
    path = tmp_path / "sample.wav"
    sample(path, 1)
    stop = asyncio.Event()
    source = frames("auto", stop, 640, 60, lambda: None, sample=path)
    task = asyncio.create_task(anext(source, None))
    await asyncio.sleep(0.01)
    stop.set()
    assert await asyncio.wait_for(task, 0.1) is None
    await source.aclose()
