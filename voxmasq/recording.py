import asyncio
import time

from .audio import frames
from .backends import BACKENDS
from .output import Output


async def record(config, backend, stop, state, *, sample=None, fast=False, seconds=60):
    spec = BACKENDS[config.backend]
    seconds = min(seconds, spec.max_seconds)
    output = Output(config)
    started = time.monotonic()
    first_text = None
    audio_seconds = 0
    events = 0
    stop_reason = "stopped"
    success = False
    metrics = {}

    def emit(text):
        nonlocal first_text, events
        if text:
            first_text = first_text if first_text is not None else time.monotonic() - started
            events += 1
            output.append(text)

    def ready(reason=None):
        nonlocal stop_reason
        if reason:
            stop_reason = reason
        else:
            state("recording")

    try:
        await backend.prepare()
        await output.open()
        await backend.begin(emit)
        if stop.is_set():
            raise asyncio.CancelledError
        chunk_ms = config.options().get("chunk_ms", 160)
        source = frames(config.microphone, stop, chunk_ms, seconds, ready, sample=sample, fast=fast)
        try:
            async for pcm in source:
                if output.error:
                    raise output.error
                await asyncio.wait_for(backend.send(pcm), 30)
                audio_seconds += len(pcm) / 64000
        finally:
            await source.aclose()
        state("flushing")
        metrics = await asyncio.wait_for(backend.finish(), spec.flush_timeout)
        state("draining")
        await output.drain()
        success = True
        if config.output == "stdout":
            print(flush=True)
        return {
            "audio_seconds": round(audio_seconds, 3),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "first_text_seconds": round(first_text, 3) if first_text is not None else None,
            "characters": output.chars,
            "text_events": events,
            "stop_reason": stop_reason,
            **metrics,
        }
    finally:
        stop.set()
        if not success:
            await backend.cancel()
        await output.close()
