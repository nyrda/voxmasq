"""Lifecycle shared by hosted transcription protocols."""

import asyncio
import contextlib
import json

from websockets.exceptions import WebSocketException

from ..audio import float_to_pcm16
from ..config import api_key


class WebSocketBackend:
    # How long a key check waits after the session opened for the provider to refuse
    # the key: providers that confirm the session or refuse at the upgrade need little.
    key_settle_seconds = 1.5

    def __init__(self, options):
        self.options = options
        self.ws = None
        self.reader_task = None
        self.ready = False

    def key(self):
        # A key being checked before it is saved comes with the options.
        return self.options.get("api_key") or api_key(self.options, self.name)

    def validate(self):
        self.key()

    async def check_key(self):
        """Open a session as a dictation does and close it without sending audio, so
        the provider checks the key. Raises RuntimeError when it refuses or cannot be
        reached; the message never carries the provider's response."""
        self.validate()
        await self.begin(lambda _: None)
        try:
            # Some providers accept the connection and refuse the session right after.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(asyncio.shield(self.done), self.key_settle_seconds)
            if self.done.done():
                self.done.result()
                raise RuntimeError(f"{self.label} ended the session at once")
        finally:
            await self.cancel()

    async def prepare(self):
        # Ready means configuration is valid, not that an idle session is open.
        self.validate()
        self.ready = True

    async def begin(self, emit):
        self.done = asyncio.get_running_loop().create_future()
        self.finishing = False
        try:
            self.ws = await self._connect()
            await self._handshake()
            self.reader_task = asyncio.create_task(self._read(emit))
        except asyncio.CancelledError:
            await self.cancel()
            raise
        except Exception:
            await self.cancel()
            raise RuntimeError(
                f"{self.label} connection failed; check credentials, billing, and connectivity"
            ) from None

    async def _read(self, emit):
        try:
            async for message in self.ws:
                event = json.loads(message)
                if not isinstance(event, dict):
                    raise RuntimeError(f"Invalid {self.label} event")
                if event.get("type") == "error":
                    raise RuntimeError(self._failed(event))
                if self._handle(event, emit):
                    self.done.set_result(None)
                    return
            raise RuntimeError(self._disconnected())
        except Exception as error:
            if isinstance(error, WebSocketException):
                error = RuntimeError(self._disconnected())
            if not self.done.done():
                self.done.set_exception(error)

    def _disconnected(self, what="disconnected before transcription finished"):
        """Why the provider closed the session, for providers that say so in the close
        frame; never the provider's own words."""
        return f"{self.label} {what}"

    def _closed(self, what):
        """The error for a session found closed while writing to it: the reader's when
        it already ended the session, else why the provider closed it."""
        if self.done.done() and not self.done.cancelled() and self.done.exception():
            return self.done.exception()
        return RuntimeError(self._disconnected(what))

    def _failed(self, event):
        # Provider errors may contain credentials or request details.
        return f"{self.label} transcription failed; check credentials, quota, and connection"

    async def send(self, pcm):
        if self.done.done():
            self.done.result()
            raise RuntimeError(f"{self.label} recording already ended")
        try:
            await self._send_audio(float_to_pcm16(pcm))
        except WebSocketException:
            raise self._closed("disconnected while sending audio") from None

    async def finish(self):
        self.finishing = True
        # A session the provider already ended reports why instead of a failed write.
        if not self.done.done():
            try:
                await self._end_audio()
            except WebSocketException:
                raise self._closed("disconnected before transcription finished") from None
        await self.done
        await self.cancel()
        return {}

    async def cancel(self):
        if self.reader_task:
            self.reader_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.reader_task
            self.reader_task = None
        if self.ws:
            await self.ws.close()
            self.ws = None
        if hasattr(self, "done") and self.done.done() and not self.done.cancelled():
            self.done.exception()

    async def close(self):
        await self.cancel()
        self.ready = False
