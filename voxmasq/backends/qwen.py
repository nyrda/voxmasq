"""Qwen3-ASR through the llama.cpp worker, on the private qwen-1 pipe protocol."""

import asyncio
import contextlib
import os
import shutil
import struct

from ..process import terminate
from . import Transcript

# One bulleted hint per line: a comma list makes the model recite it when speech
# starts with the first hint, and an English sentence makes it translate German.
HEADER = "Preserve spelling:"


class Backend:
    worker = "qwen-live-worker"
    model_env = "VOXMASQ_QWEN_MODEL"
    protocol = b"qwen-1"
    missing = "Qwen inference is not installed; install the default Voxmasq package"

    def __init__(self, options):
        self.options = options
        self.process = None
        self.reader_task = None
        self.events = asyncio.Queue()
        self.emit = lambda text: None
        self.recording_id = 0
        self.ready = False
        self.startup_seconds = None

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
                if tag == "P":
                    # Each P event is the whole current hypothesis; later ones may
                    # revise it, and the final transcript at flush is authoritative.
                    self.emit(Transcript(data.decode(errors="replace")))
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

    async def begin(self, emit, terms=()):
        # Spelling hints bias recognition; they are not forced into the output.
        hints = dict.fromkeys(t.strip() for t in terms if t.strip())
        prompt = "".join([HEADER, *("\n- " + hint for hint in hints)]).encode() if hints else b""
        self.emit = emit
        self.processed = 0
        await self._send(0, struct.pack("<I", len(prompt)) + prompt)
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
        final = (await self._expect("F")).decode(errors="replace")
        elapsed = float(await self._expect("D"))
        self.emit(Transcript(final, final=True))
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
