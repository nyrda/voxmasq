"""Daemon side of the recording overlay. Best effort: failures never affect dictation."""

import array
import asyncio
import contextlib
import json
import math
import os
import sys

from .locations import overlay
from .process import host_environment, terminate

LEVEL_RATE = 25
TEXT_LIMIT = 4000
VISIBLE = {"connecting", "recording", "flushing", "correcting", "draining", "done", "error"}
# States that end a recording: the overlay fades out what it shows and exits.
FINAL = {"done", "error"}
# How long an overlay may take to exit once its stdin closes. Error outcomes stay
# up the longest, 2.55 seconds.
EXIT_SECONDS = 5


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
    """Starts an overlay process for each recording; all methods are non-blocking.

    Once a recording has its outcome, the daemon closes the overlay's stdin, and
    the overlay fades out and exits on its own. Nothing runs between recordings.
    """

    def __init__(self, settings):
        self.settings = settings
        self.process = None  # the overlay of the current recording
        self.leaving = None  # the previous overlay, fading out
        self.failed = False
        # The current recording's overlay went away early: notifications take
        # over until the next recording starts another.
        self.lost = False
        self.backlog = []
        self.task = None
        self.watchers = set()
        self.stopped = set()  # overlays Voxmasq terminated itself
        self.text = None

    def running(self):
        return self.process is not None and self.process.returncode is None

    async def _spawn(self):
        path = overlay()
        if not os.environ.get("WAYLAND_DISPLAY") or not path:
            self.failed = True
            return
        try:
            process = await asyncio.create_subprocess_exec(
                path,
                "--position",
                self.settings["position"],
                "--margin",
                str(self.settings["margin"]),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                env=host_environment(),
            )
        except OSError:
            self.failed = True
            return
        self.process = process
        watcher = asyncio.create_task(self._watch(process))
        self.watchers.add(watcher)
        watcher.add_done_callback(self.watchers.discard)
        backlog, self.backlog = self.backlog, []
        for message in backlog:
            if message is None:
                self._release()
            else:
                self._write(message)

    async def _watch(self, process):
        # The overlay exits 0 after fading out. Any other exit that Voxmasq did
        # not cause, such as a compositor without wlr-layer-shell or a crash,
        # hands over to notifications.
        code = await process.wait()
        stopped = process in self.stopped
        self.stopped.discard(process)
        if stopped:
            return
        if code != 0:
            self.failed = True
            print("Voxmasq: overlay failed; notifications take over", file=sys.stderr, flush=True)
        elif process is self.process:
            # The compositor closed its surface, such as when its output went away.
            self.process = None
            self.lost = True
            print(
                "Voxmasq: overlay closed; notifications take over for this recording",
                file=sys.stderr,
                flush=True,
            )

    def _write(self, message):
        stdin = self.process.stdin
        # Drop updates rather than block the daemon if the overlay stalls.
        if stdin.is_closing() or stdin.transport.get_write_buffer_size() > 65536:
            return
        stdin.write((json.dumps(message) + "\n").encode())

    def _release(self):
        """Close the overlay's stdin; it finishes fading out on its own."""
        process, self.process = self.process, None
        if process is not None:
            if not process.stdin.is_closing():
                process.stdin.close()
            self.leaving = process
            task = asyncio.create_task(self._reap(process))
            self.watchers.add(task)
            task.add_done_callback(self.watchers.discard)

    async def _reap(self, process):
        """Terminates an overlay that is still running well after its stdin closed,
        such as one stuck on a compositor that stopped answering."""
        try:
            await asyncio.wait_for(process.wait(), EXIT_SECONDS)
        except TimeoutError:
            self.stopped.add(process)
            await terminate(process)

    def _post(self, message, *, start=False, end=False):
        if self.failed:
            return
        if self.running():
            self._write(message)
            if end:
                self._release()
            return
        if not start and not self.backlog:
            return
        if start and None in self.backlog:
            # A recording that ended before its overlay appeared shows nothing.
            self.backlog = []
        if len(self.backlog) < 256:
            self.backlog.append(message)
        if end:
            self.backlog.append(None)
        if self.task is None or self.task.done():
            # A new recording replaces the previous overlay's fade-out.
            if self.leaving is not None and self.leaving.returncode is None:
                self._stop(self.leaving)
            self.task = asyncio.create_task(self._spawn())

    def _stop(self, process):
        """Terminates an overlay without waiting; close() waits for it."""
        self.stopped.add(process)
        task = asyncio.create_task(terminate(process))
        self.watchers.add(task)
        task.add_done_callback(self.watchers.discard)

    def show(self, state, message=""):
        if state in {"connecting", "recording"}:
            self.text = None
            self.lost = False
        visible = state in VISIBLE
        self._post(
            {"type": "state", "state": state if visible else "hidden", "message": message},
            start=state in {"connecting", "recording"},
            end=state in FINAL or not visible,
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

    async def close(self, *, fade=False):
        """Stops the overlay, after letting an outcome fade out when asked."""
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self._release()
        process, self.leaving = self.leaving, None
        if process and process.returncode is None:
            if fade:
                # Error outcomes stay up the longest, 2.55 seconds.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(process.wait(), 3)
            self.stopped.add(process)
            await terminate(process)
        await asyncio.gather(*self.watchers, return_exceptions=True)
