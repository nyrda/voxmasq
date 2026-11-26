import array
import asyncio
import contextlib
import json
import math
import sys
import time
import wave

from .locations import tool
from .process import host_environment, terminate

RATE = 16000


async def microphones():
    """PipeWire's microphones, as `sources` describes them."""
    process = await asyncio.create_subprocess_exec(
        tool("pw-dump"), stdout=asyncio.subprocess.PIPE, env=host_environment()
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), 5)
    finally:
        await terminate(process)
    if process.returncode:
        raise RuntimeError("Cannot list PipeWire microphones")
    return sources(json.loads(stdout))


# How a device is connected, by `device.bus`.
BUSES = {"usb": "USB", "pci": "Built-in", "bluetooth": "Bluetooth", "firewire": "FireWire"}
# What a device is, by `device.form-factor`.
FORMS = {
    "microphone": "microphone",
    "webcam": "webcam",
    "headset": "headset",
    "handset": "handset",
    "hands-free": "hands-free set",
    "headphone": "headphones",
}


def sources(dump):
    """The audio sources in a `pw-dump`, each a dict:

    - `name`: the node name that `microphone` takes.
    - `description`: the name PipeWire shows, such as "Yeti Stereo Microphone Analog
      Stereo".
    - `detail`: what tells it from the others: how it is connected or that it is a
      virtual source, such as a filter, then the card or vendor where the description
      does not say it, and the node name for sources whose descriptions are equal.
    - `default`: whether it is the system's default microphone now.
    """
    devices, default, nodes = {}, None, []
    for item in dump if isinstance(dump, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("info") or {}, dict):
            continue
        props = (item.get("info") or {}).get("props") or {}
        if not isinstance(props, dict):
            continue
        # pw-dump writes values that look like numbers as numbers.
        props = {
            key: value if isinstance(value, bool) else str(value)
            for key, value in props.items()
            if value is not None
        }
        if item.get("type") == "PipeWire:Interface:Device":
            devices[str(item.get("id"))] = props
        elif item.get("type") == "PipeWire:Interface:Metadata":
            for entry in item.get("metadata") or []:
                if isinstance(entry, dict) and entry.get("key") == "default.audio.source":
                    value = entry.get("value")
                    if isinstance(value, str):
                        with contextlib.suppress(ValueError):
                            value = json.loads(value)
                    if isinstance(value, dict):
                        default = value.get("name")
        elif props.get("media.class") == "Audio/Source" and props.get("node.name"):
            nodes.append(props)
    found = []
    for props in nodes:
        name = props["node.name"]
        description = props.get("node.description") or props.get("node.nick") or name
        device = devices.get(props.get("device.id")) or {}
        found.append(
            {
                "name": name,
                "description": description,
                "detail": source_detail(props, device, description),
                "default": name == default,
            }
        )
    counts = {}
    for source in found:
        counts[source["description"]] = counts.get(source["description"], 0) + 1
    for source in found:
        if counts[source["description"]] > 1:
            source["detail"] = " · ".join(filter(None, (source["detail"], source["name"])))
    return found


def source_detail(props, device, description):
    if props.get("node.virtual") or not (props.get("device.api") or device):
        group = str(props.get("node.link-group") or props.get("node.group") or "")
        made = None
        if group.startswith("filter-chain"):
            made = "filter chain"
        elif group.startswith("echo-cancel"):
            made = "echo cancellation"
        return " · ".join(filter(None, ("Virtual source", made)))
    bus = props.get("device.bus") or device.get("device.bus")
    form = props.get("device.form-factor") or device.get("device.form-factor")
    kind = " ".join(filter(None, (BUSES.get(bus), FORMS.get(form, "audio input"))))
    kind = kind[:1].upper() + kind[1:]
    shown = description.lower()
    extra = next(
        (
            value
            for value in (
                props.get("node.nick"),
                device.get("device.vendor.name"),
                device.get("device.description"),
            )
            if value and value.lower() not in shown
        ),
        None,
    )
    return " · ".join(filter(None, (kind, extra)))


# The level meter reads 50 ms of 16 kHz mono float samples at a time, and shows
# the loudest sample of each on a scale from FLOOR_DB to full scale. A stream
# that sends nothing for LEVEL_TIMEOUT seconds counts as ended.
LEVEL_RATE = 16000
LEVEL_MS = 50
LEVEL_TIMEOUT = 2
FLOOR_DB = -50.0


def level(data):
    """How loud float32 samples are: 0 at or below FLOOR_DB, 1 at full scale, in
    between by their peak in decibels, as meters show it."""
    samples = array.array("f")
    samples.frombytes(data[: len(data) - len(data) % 4])
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max((abs(value) for value in samples if math.isfinite(value)), default=0.0)
    if peak <= 0:
        return 0.0
    return min(1.0, max(0.0, 1 - 20 * math.log10(peak) / FLOOR_DB))


async def levels(microphone):
    """Yield the microphone's level 20 times a second until the caller stops, from a
    `pw-record` stream of its own. PipeWire mixes it beside other streams, so it
    never takes the microphone from a dictation. Raises RuntimeError when the stream
    cannot be opened, ends, or stops sending samples."""
    size = LEVEL_RATE * LEVEL_MS // 1000 * 4
    process = await asyncio.create_subprocess_exec(
        tool("pw-record"),
        "--raw",
        "--rate",
        str(LEVEL_RATE),
        "--channels",
        "1",
        "--format",
        "f32",
        "--latency",
        f"{LEVEL_MS}ms",
        "--properties",
        '{ "node.name": "voxmasq-level", "node.description": "Voxmasq level meter" }',
        "--target",
        microphone,
        "-",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=host_environment(),
    )
    try:
        while True:
            try:
                data = await asyncio.wait_for(process.stdout.readexactly(size), LEVEL_TIMEOUT)
            except (asyncio.IncompleteReadError, TimeoutError):
                raise RuntimeError("The microphone's level cannot be read") from None
            yield level(data)
    finally:
        await terminate(process)


def pcm16_to_float(data):
    samples = array.array("h")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    result = array.array("f", (sample / 32768 for sample in samples))
    if sys.byteorder != "little":
        result.byteswap()
    return result.tobytes()


def float_to_pcm16(data):
    if not data or len(data) % 4:
        raise ValueError("Invalid float PCM packet")
    samples = array.array("f")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    values = array.array(
        "h",
        (
            min(32767, max(-32768, round(value * 32768))) if math.isfinite(value) else 0
            for value in samples
        ),
    )
    if sys.byteorder != "little":
        values.byteswap()
    return values.tobytes()


async def frames(
    microphone,
    stop,
    chunk_ms,
    seconds,
    ready,
    sample=None,
    fast=False,
    buffer_seconds=5,
    sample_rate=RATE,
):
    chunk_samples = sample_rate * chunk_ms // 1000
    chunk_bytes = chunk_samples * 4
    queue = asyncio.Queue(maxsize=max(1, math.ceil(buffer_seconds * 1000 / chunk_ms)))
    failure = None
    process = None
    reader = None
    source = None
    stopped_by_limit = False
    if sample:
        source = wave.open(str(sample), "rb")  # noqa: SIM115 - closed across yields in finally
        if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (
            1,
            2,
            sample_rate,
        ):
            source.close()
            raise ValueError(f"Sample must be mono PCM16 WAV at {sample_rate} Hz")
    else:
        process = await asyncio.create_subprocess_exec(
            tool("pw-record"),
            "--raw",
            "--rate",
            str(sample_rate),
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
            env=host_environment(),
        )
        reader = process.stdout

    async def stop_process():
        await stop.wait()
        await terminate(process)

    async def produce():
        nonlocal failure, stopped_by_limit
        count = 0
        started = time.monotonic()
        limit = int(seconds * sample_rate)
        try:
            while count < limit:
                if source:
                    if stop.is_set():
                        break
                    data = pcm16_to_float(source.readframes(min(chunk_samples, limit - count)))
                    if not data:
                        break
                    if not fast:
                        delay = started + (count + len(data) / 4) / sample_rate - time.monotonic()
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
