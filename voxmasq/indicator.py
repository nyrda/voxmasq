"""Daemon side of the recording overlay. Best effort: failures never affect dictation."""

import array
import asyncio
import json
import math
import os
import sys

from .locations import overlay_command, overlay_installed
from .process import terminate

LEVEL_RATE = 25
TEXT_LIMIT = 4000
VISIBLE = {"connecting", "recording", "flushing", "correcting", "draining", "done", "error"}


def levels(pcm, sample_rate):
    """Map float PCM to 0..1 loudness values, one per 1/25 second window."""
    samples = array.array("f")
    samples.frombytes(pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    window = sample_rate // LEVEL_RATE
    values = []
    for start in range(0, len(samples) - window + 1, window):
        chunk = samples[start : start + window]
        rms = math.sqrt(sum(v * v for v in chunk) / window) if window else 0.0
        db = 20 * math.log10(rms) if rms > 1e-6 else -120.0
        values.append(round(max(0.0, min(1.0, (db + 55) / 45)) ** 1.4, 3))
    return values


class Indicator:
    """Owns one overlay process for the daemon's lifetime; all methods are non-blocking."""

    def __init__(self, settings):
        self.settings = settings
        self.process = None
        self.failed = False
        self.backlog = []
        self.task = None
        self.text = None

    def running(self):
        return self.process is not None and self.process.returncode is None

    async def _spawn(self):
        # The library lookup can run ldconfig, so it stays off the event loop.
        if not os.environ.get("WAYLAND_DISPLAY") or not await asyncio.to_thread(overlay_installed):
            self.failed = True
            return
        try:
            self.process = await asyncio.create_subprocess_exec(
                *overlay_command(),
                "--style",
                self.settings["style"],
                "--position",
                self.settings["position"],
                "--margin",
                str(self.settings["margin"]),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            self.failed = True
            return
        backlog, self.backlog = self.backlog, []
        for message in backlog:
            self._write(message)

    def _write(self, message):
        stdin = self.process.stdin
        # Drop updates rather than block the daemon if the overlay stalls.
        if stdin.is_closing() or stdin.transport.get_write_buffer_size() > 65536:
            return
        stdin.write((json.dumps(message) + "\n").encode())

    def _post(self, message, *, start=False):
        if self.failed:
            return
        if self.running():
            self._write(message)
            return
        if not start and not self.backlog:
            return
        if len(self.backlog) < 256:
            self.backlog.append(message)
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._spawn())

    def show(self, state, message=""):
        if state in {"connecting", "recording"}:
            self.text = None
        visible = state in VISIBLE
        self._post(
            {"type": "state", "state": state if visible else "hidden", "message": message},
            start=state in {"connecting", "recording"},
        )

    def audio(self, pcm, sample_rate):
        values = levels(pcm, sample_rate)
        if values:
            self._post({"type": "levels", "values": values})

    def loading(self, active):
        self._post({"type": "loading", "loading": active})

    def transcript(self, text):
        text = text[-TEXT_LIMIT:]
        if text != self.text:
            self.text = text
            self._post({"type": "text", "text": text})

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        process, self.process = self.process, None
        if process and process.returncode is None:
            process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), 1)
            except TimeoutError:
                pass
            await terminate(process)
