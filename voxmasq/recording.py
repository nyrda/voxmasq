import asyncio
import time

from .audio import frames
from .backends import BACKENDS, Transcript
from .output import Output
from .vocabulary import Replacer


async def record(
    config, backend, stop, state, *, sample=None, fast=False, seconds=60, mappings=None, sink=None
):
    spec = BACKENDS[config.backend]
    sample_rate = config.options().get("sample_rate", 16000)
    seconds = min(seconds, spec.max_seconds)
    output = sink if sink is not None else Output(config)
    replacer = Replacer(mappings or {})
    started = time.monotonic()
    first_text = None
    audio_seconds = 0
    events = 0
    stop_reason = "stopped"
    success = False
    metrics = {}
    snapshot = None

    def emit(text):
        nonlocal first_text, events, snapshot
        if isinstance(text, Transcript):
            snapshot = text.text
            if snapshot:
                first_text = first_text if first_text is not None else time.monotonic() - started
                events += 1
            # Recompute vocabulary against the current version, never stale deltas.
            corrected = Replacer(mappings or {}).feed(snapshot, final=text.final)
            output.replace(corrected, final=text.final)
            if text.final and sink is None:
                output.finish_dictation()
            return
        if text:
            first_text = first_text if first_text is not None else time.monotonic() - started
            events += 1
            output.append(replacer.feed(text))

    def ready(reason=None):
        nonlocal stop_reason
        if reason:
            stop_reason = reason
        else:
            state("recording")

    source = None
    first_chunk = None

    def capture(buffer_seconds=5):
        return frames(
            config.microphone,
            stop,
            config.options().get("chunk_ms", 160),
            seconds,
            ready,
            sample=sample,
            fast=fast,
            buffer_seconds=buffer_seconds,
            sample_rate=sample_rate,
        )

    try:
        if stop.is_set():
            raise asyncio.CancelledError
        # Buffer at most one recording while loading a model or opening a session.
        # Starting the generator opens capture and starts its independent producer.
        if spec.capture_during_begin or (spec.capture_during_prepare and not backend.ready):
            source = capture(buffer_seconds=seconds)
            first_chunk = asyncio.create_task(anext(source, None))
        await backend.prepare()
        await output.open()
        await backend.begin(emit)
        if source is None:
            if stop.is_set():
                raise asyncio.CancelledError
            source = capture()
        else:
            pcm = await first_chunk
            if pcm is not None:
                await asyncio.wait_for(backend.send(pcm), 30)
                audio_seconds += len(pcm) / (sample_rate * 4)
        async for pcm in source:
            if output.error:
                raise output.error
            await asyncio.wait_for(backend.send(pcm), 30)
            audio_seconds += len(pcm) / (sample_rate * 4)
        state("flushing")
        metrics = await asyncio.wait_for(backend.finish(), spec.flush_timeout)
        if snapshot is None:
            output.append(replacer.finish())
        else:
            output.replace(Replacer(mappings or {}).feed(snapshot, final=True), final=True)
        if sink is None:
            output.finish_dictation()
        state("draining")
        await output.drain()
        success = True
        if sink is None and config.output == "stdout":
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
        if first_chunk:
            first_chunk.cancel()
            await asyncio.gather(first_chunk, return_exceptions=True)
        if source:
            await source.aclose()
        if not success:
            await backend.cancel()
        await output.close()
