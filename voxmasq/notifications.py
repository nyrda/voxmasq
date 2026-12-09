"""Best-effort desktop status, serialized to replace one notification."""

import asyncio

from .locations import tool
from .process import host_environment, terminate


class Notifications:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.notification_id = 0
        self.pending = None
        self.task = None

    def show(self, message, *, ongoing=False, error=False):
        """Replace the notification; `ongoing` ones stay until replaced, and an
        `error` stays long enough to read."""
        if not self.enabled:
            return
        self.pending = (message, 300000 if ongoing else 10000 if error else 2000)
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run())

    async def _run(self):
        while self.pending is not None:
            message, expire = self.pending
            self.pending = None
            process = None
            try:
                process = await asyncio.create_subprocess_exec(
                    tool("notify-send"),
                    "--app-name=Voxmasq",
                    "--icon=audio-input-microphone",
                    "--hint=boolean:suppress-sound:true",
                    "--transient",
                    "--print-id",
                    f"--replace-id={self.notification_id}",
                    f"--expire-time={expire}",
                    "Voxmasq",
                    message,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env=host_environment(),
                )
                stdout, _ = await asyncio.wait_for(process.communicate(), 2)
                if process.returncode == 0:
                    self.notification_id = int(stdout.strip())
            except (OSError, ValueError, TimeoutError):
                pass
            finally:
                await terminate(process)

    async def close(self):
        if self.task:
            try:
                await asyncio.wait_for(asyncio.shield(self.task), 2)
            except TimeoutError:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
