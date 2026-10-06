import asyncio
import codecs
import contextlib
import os
import shutil
import struct

from ..process import terminate


class Backend:
    # Subclasses reuse the worker protocol with another runtime and model.
    worker = "voxtral-live-worker"
    model_env = "VOXMASQ_MODEL"
    protocol = b"1"
    missing = "Voxtral inference is not installed; install the Voxmasq voxtral package"

    def __init__(self, options):
        self.options = options
        self.process = None
        self.reader_task = None
        self.events = asyncio.Queue()
        self.emit = lambda text: None
        self.recording_id = 0
        self.ready = False
        self.startup_seconds = None

    def arguments(self):
        return [str(self.options["threads"]), str(self.options["transcription_delay_ms"])]

    def validate(self):
        if not shutil.which(self.worker) or not os.environ.get(self.model_env):
            raise RuntimeError(self.missing)

    async def prepare(self):
        self.validate()
        if self.ready and self.process.returncode is None:
            return
        await self.close()
        self.events = asyncio.Queue()
        self.recording_id = 0
        self.process = await asyncio.create_subprocess_exec(
            self.worker,
            os.environ[self.model_env],
            *self.arguments(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        self.reader_task = asyncio.create_task(self._read())
        try:
            async with asyncio.timeout(90):
                if await self._expect("H") != self.protocol:
                    raise RuntimeError("Unsupported native worker protocol")
                await self._expect("L")
                self.startup_seconds = float(await self._expect("R"))
                self.ready = True
        except BaseException:
            await self.close()
            raise

    async def _read(self):
        try:
            while True:
                size = struct.unpack("<I", await self.process.stdout.readexactly(4))[0]
                if not 5 <= size <= 1024 * 1024:
                    raise RuntimeError("Invalid native worker response size")
                payload = await self.process.stdout.readexactly(size)
                tag = chr(payload[0])
                rid = struct.unpack("<I", payload[1:5])[0]
                if tag == "S":
                    if rid != self.recording_id + 1:
                        raise RuntimeError("Unexpected native recording reset")
                    self.recording_id = rid
                if rid != self.recording_id:
                    raise RuntimeError("Unexpected native recording ID")
                data = payload[5:]
                if tag in ("T", "P"):
                    self.stream(tag, data)
                else:
                    self.events.put_nowait((tag, data))
        except Exception as error:
            self.ready = False
            self.events.put_nowait(("E", str(error).encode()))

    async def _expect(self, tag):
        kind, data = await self.events.get()
        if kind == "E":
            raise RuntimeError("Local inference failed: " + data.decode(errors="replace"))
        if kind != tag:
            raise RuntimeError(f"Unexpected native event {kind}, expected {tag}")
        return data

    async def _send(self, count, pcm=b""):
        if not self.process or self.process.returncode is not None:
            raise RuntimeError("Local worker is not running")
        self.process.stdin.write(struct.pack("<I", count) + pcm)
        await self.process.stdin.drain()

    def stream(self, tag, data):
        # Text events arrive between acknowledgements and go straight to the recording.
        self.emit(self.decoder.decode(data))

    async def begin(self, emit):
        await self._begin(emit)

    async def _begin(self, emit, reset=b""):
        self.emit = emit
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.processed = 0
        await self._send(0, reset)
        await self._expect("S")

    async def send(self, pcm):
        if not pcm or len(pcm) % 4:
            raise ValueError("Invalid float PCM packet")
        await self._send(len(pcm) // 4, pcm)
        processed = int(await self._expect("A"))
        if processed != self.processed + len(pcm) // 4:
            raise RuntimeError("Invalid native audio progress")
        self.processed = processed

    async def finish(self):
        await self._send(0xFFFFFFFF)
        elapsed = float(await self._expect("D"))
        self.emit(self.decoder.decode(b"", final=True))
        self.emit = lambda text: None
        return {"inference_seconds": elapsed}

    async def cancel(self):
        # Reap the isolated worker to prevent any stale events reaching a new recording.
        # A later start reloads it before capture opens.
        await self.close()

    async def close(self):
        self.ready = False
        self.emit = lambda text: None
        if self.reader_task:
            self.reader_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.reader_task
            self.reader_task = None
        await terminate(self.process)
        self.process = None
