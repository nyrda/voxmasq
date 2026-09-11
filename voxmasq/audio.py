import array
import asyncio
import json
import math
import sys
import time
import wave

from .process import terminate

RATE = 16000


async def microphones():
    process = await asyncio.create_subprocess_exec("pw-dump", stdout=asyncio.subprocess.PIPE)
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), 5)
    finally:
        await terminate(process)
    if process.returncode:
        raise RuntimeError("Cannot list PipeWire microphones")
    sources = []
    for node in json.loads(stdout):
        props = (node.get("info") or {}).get("props", {})
        if props.get("media.class") == "Audio/Source" and props.get("node.name"):
            sources.append(
                {
                    "name": props["node.name"],
                    "description": props.get("node.description", props["node.name"]),
                }
            )
    return sources


def pcm16_to_float(data):
    samples = array.array("h")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    result = array.array("f", (sample / 32768 for sample in samples))
    if sys.byteorder != "little":
        result.byteswap()
    return result.tobytes()


async def frames(
    microphone, stop, chunk_ms, seconds, ready, sample=None, fast=False, buffer_seconds=5
):
    chunk_samples = RATE * chunk_ms // 1000
    chunk_bytes = chunk_samples * 4
    queue = asyncio.Queue(maxsize=max(1, math.ceil(buffer_seconds * 1000 / chunk_ms)))
    failure = None
    process = None
    reader = None
    source = None
    stopped_by_limit = False
    if sample:
        source = wave.open(str(sample), "rb")
        if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, RATE):
            source.close()
            raise ValueError("Sample must be mono PCM16 WAV at 16000 Hz")
    else:
        process = await asyncio.create_subprocess_exec(
            "pw-record",
            "--raw",
            "--rate",
            str(RATE),
            "--channels",
            "1",
            "--format",
            "f32",
            "--latency",
            "40ms",
            "--target",
            microphone,
            "-",
            stdout=asyncio.subprocess.PIPE,
        )
        reader = process.stdout

    async def stop_process():
        await stop.wait()
        await terminate(process)

    async def produce():
        nonlocal failure, stopped_by_limit
        count = 0
        started = time.monotonic()
        limit = int(seconds * RATE)
        try:
            while count < limit:
                if source:
                    if stop.is_set():
                        break
                    data = pcm16_to_float(source.readframes(min(chunk_samples, limit - count)))
                    if not data:
                        break
                    if not fast:
                        delay = started + (count + len(data) / 4) / RATE - time.monotonic()
                        if delay > 0:
                            try:
                                await asyncio.wait_for(stop.wait(), delay)
                                break
                            except TimeoutError:
                                pass
                else:
                    try:
                        data = await reader.readexactly(min(chunk_bytes, (limit - count) * 4))
                    except asyncio.IncompleteReadError as error:
                        data = error.partial
                        if not data:
                            break
                if len(data) % 4:
                    raise RuntimeError("Truncated microphone PCM frame")
                count += len(data) // 4
                if source:
                    await queue.put(data)
                else:
                    try:
                        queue.put_nowait(data)
                    except asyncio.QueueFull:
                        raise RuntimeError(
                            f"Audio buffer exceeded {buffer_seconds:g} seconds; recording stopped"
                        ) from None
            if count >= limit:
                stopped_by_limit = True
                stop.set()
            if process and not stop.is_set():
                raise RuntimeError("Microphone capture ended unexpectedly")
        except Exception as error:
            failure = error
        finally:
            await terminate(process)
            if not asyncio.current_task().cancelling():
                await queue.put(None)

    stopper = asyncio.create_task(stop_process())
    producer = asyncio.create_task(produce())
    ready()
    try:
        while True:
            data = await queue.get()
            if failure:
                raise failure
            if data is None:
                break
            yield data
    finally:
        producer.cancel()
        stopper.cancel()
        await asyncio.gather(producer, stopper, return_exceptions=True)
        await terminate(process)
        if source:
            source.close()
    if stopped_by_limit:
        ready("duration_limit")
