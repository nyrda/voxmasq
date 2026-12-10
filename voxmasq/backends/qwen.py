"""Qwen3-ASR through the llama.cpp worker, on the private qwen-1 pipe protocol."""

import asyncio
import contextlib
import struct
import sys

from .. import models
from ..locations import qwen_worker
from ..process import host_environment, terminate
from . import Transcript

# One bulleted hint per line: a comma list makes the model recite it when speech
# starts with the first hint, and an English sentence makes it translate German.
HEADER = "Preserve spelling:"
# Matches native/qwen/worker.cpp's 1 MiB prompt limit.
MAX_PROMPT_BYTES = 1024 * 1024


async def check_gpu(worker):
    """Whether the worker finds a GPU, and its device list, without loading a model."""
    process = await asyncio.create_subprocess_exec(
        worker,
        "--check-gpu",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
        env=host_environment(),
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), 15)
    except TimeoutError:
        return False, "GPU check timed out"
    finally:
        await terminate(process)
    return process.returncode == 0, stderr.decode(errors="replace").strip()


def label(name):
    return models.MODELS[name].label


class Backend:
    protocol = b"qwen-1"
    missing = (
        "The Qwen worker is not installed; install the default Voxmasq package, "
        "or build native/qwen as described in the README"
    )

    def __init__(self, options):
        self.options = options
        self.process = None
        self.reader_task = None
        self.events = asyncio.Queue()
        self.emit = lambda text: None
        self.recording_id = 0
        self.ready = False
        self.startup_seconds = None
        # The device and model the worker runs, once resolved from the settings, and
        # the GPU check's result, kept even when resolving fails so retries skip it.
        self.device = self.model = self.gpu = None
        self.worker = None
        # The installed models when last validated, which the daemon compares to
        # reload the backend when models are downloaded or removed.
        self.seen = None
        self.loaded = None

    def validate(self):
        installed = self.seen = models.installed()
        self.worker = qwen_worker()
        if not self.worker:
            raise RuntimeError(self.missing)
        model = self.options.get("model", "auto")
        if not installed:
            # The model the settings ask for, or the one auto prefers on their device.
            if model == "auto":
                model = "0.6b" if self.options.get("device") == "cpu" else "1.7b"
            raise RuntimeError(
                f"No Qwen3-ASR model is installed; {models.download_hint(model)}, "
                "or `voxmasq setup` to choose one"
            )
        if model != "auto" and model not in installed:
            have = ", ".join(label(m) for m in installed)
            raise RuntimeError(
                f"{label(model)} is not installed, only {have}; {models.download_hint(model)}"
            )
        if model == "auto" and self.options.get("device") == "cpu" and "0.6b" not in installed:
            raise RuntimeError(self.cpu_missing("The"))

    def cpu_missing(self, cause):
        return (
            f"{cause} CPU needs Qwen3-ASR 0.6B, which is not installed; "
            f"{models.download_hint('0.6b')}, set model to 1.7b to run 1.7B on the CPU "
            "with seconds of delay, or use a hosted backend"
        )

    async def resolve(self):
        """Pick the device and model: auto takes a GPU when there is one, then 1.7B
        on a GPU and 0.6B on the CPU, where 1.7B lags seconds behind speech."""
        if self.device and models.path(self.model).is_dir():
            return {"device": self.device, "model": self.model}
        # The chosen model was removed: choose again, or report what is missing.
        self.device = self.model = None
        self.validate()
        device = self.options.get("device", "auto")
        if device != "cpu":
            if self.gpu is None:
                self.gpu = await check_gpu(self.worker)
            found, detail = self.gpu
            if not found and device == "gpu":
                raise RuntimeError(
                    f"{detail or 'No supported GPU available'}; qwen-local needs a GPU with a "
                    "Vulkan driver, or an NVIDIA GPU with the qwen-cuda package. Set device to "
                    "cpu to use the processor, or use a hosted backend"
                )
            if not found:
                # The worker's device list shows why, such as a driver that did not load.
                print(f"Voxmasq: no GPU for qwen-local, using the CPU\n{detail}", file=sys.stderr)
            device = "gpu" if found else "cpu"
        model = self.options.get("model", "auto")
        if model == "auto":
            model = models.preferred(device, self.seen)
            if model is None:
                raise RuntimeError(self.cpu_missing("No GPU found, and the"))
        self.device, self.model = device, model
        return {"device": device, "model": model}

    async def check(self):
        return await self.resolve()

    async def prepare(self):
        await self.resolve()
        if self.ready and self.process.returncode is None and self.loaded == self.model:
            return
        await self.close()
        self.events = asyncio.Queue()
        self.recording_id = 0
        threads = self.options.get("threads", 0)
        self.process = await asyncio.create_subprocess_exec(
            self.worker,
            "--device",
            self.device,
            *(["--threads", str(threads)] if threads else []),
            str(models.path(self.model)),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            env=host_environment(),
        )
        self.reader_task = asyncio.create_task(self._read())
        try:
            async with asyncio.timeout(90):
                if await self._expect("H") != self.protocol:
                    raise RuntimeError("Unsupported native worker protocol")
                await self._expect("L")
                self.startup_seconds = float(await self._expect("R"))
                self.ready = True
                self.loaded = self.model
        except BaseException:
            await self.close()
            raise
        print(
            f"Voxmasq: {label(self.model)} loaded on the {self.device.upper()} "
            f"in {self.startup_seconds:.1f}s",
            file=sys.stderr,
            flush=True,
        )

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
        hints = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
        prompt = b""
        if hints:
            parts = [HEADER.encode()]
            size = len(parts[0])
            kept = 0
            for hint in hints:
                entry = ("\n- " + hint).encode()
                if size + len(entry) > MAX_PROMPT_BYTES:
                    break
                parts.append(entry)
                size += len(entry)
                kept += 1
            if kept < len(hints):
                print(
                    f"Voxmasq: qwen-local uses the first {kept} of {len(hints)} vocabulary hints",
                    file=sys.stderr,
                    flush=True,
                )
            prompt = b"".join(parts) if kept else b""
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
