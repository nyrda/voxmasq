"""The daemon's control protocol, for the CLI and the settings app.

Each connection to the private Unix socket sends one JSON request line. Most commands
get one response line and the daemon closes the connection. `subscribe` and
`training` keep it open and stream events. Everything here is plain asyncio without
blocking calls, so it runs on any event loop, including GLib's through PyGObject.
"""

import asyncio
import contextlib
import json

from .config import runtime_dir

# Raised whenever a request or response changes shape. Requests carry it, the daemon
# refuses another, and every response carries the daemon's.
PROTOCOL = 2
# Lines hold whole drafts and results, at most 16,384 characters of text each.
LINE_LIMIT = 1024 * 1024
CONNECT_SECONDS = 2


class Error(Exception):
    """A control request failed; `code` says why, as the daemon's error codes do."""

    code = "failed"

    def __init__(self, message, code=None):
        super().__init__(message)
        if code:
            self.code = code


class NotRunning(Error):
    code = "not_running"

    def __init__(self, message=None):
        super().__init__(
            message
            or "Voxmasq is not running; use `systemctl --user start voxmasq` or `voxmasq daemon`"
        )


class ProtocolMismatch(Error):
    code = "protocol"


class WaitTimeout(Error):
    code = "timeout"


def socket_path():
    return runtime_dir() / "control.sock"


def check(response):
    """Raise ProtocolMismatch unless a response comes from a daemon of this protocol."""
    if not isinstance(response, dict):
        raise ProtocolMismatch("The daemon sent something other than a JSON object")
    theirs = response.get("protocol")
    if response.get("code") == "protocol" or theirs != PROTOCOL:
        raise ProtocolMismatch(
            f"The running daemon speaks control protocol {theirs or 'unknown'}, this "
            f"voxmasq {PROTOCOL}; restart the service after installing one version"
        )
    return response


async def open_connection(request):
    """Connect and send one request; return the reader and writer."""
    try:
        path = socket_path()
    except RuntimeError as error:
        raise NotRunning(str(error)) from None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(path), limit=LINE_LIMIT), CONNECT_SECONDS
        )
    except (FileNotFoundError, ConnectionRefusedError, TimeoutError):
        raise NotRunning() from None
    try:
        writer.write((json.dumps({**request, "protocol": PROTOCOL}) + "\n").encode())
        await asyncio.wait_for(writer.drain(), CONNECT_SECONDS)
    except TimeoutError:
        await close(writer)
        raise Error("The daemon did not take the request in time", "timeout") from None
    except OSError as error:
        await close(writer)
        raise Error(f"The connection to the daemon failed: {error}") from None
    except BaseException:
        await close(writer)
        raise
    return reader, writer


async def read(reader, timeout=None):
    """One JSON line, or None at the end of the stream."""
    try:
        line = await asyncio.wait_for(reader.readline(), timeout)
    except TimeoutError:
        raise Error("The daemon did not answer in time", "timeout") from None
    except ValueError:
        raise Error("The daemon sent a line over the size limit") from None
    except OSError as error:
        raise Error(f"The connection to the daemon failed: {error}") from None
    if not line:
        return None
    try:
        return json.loads(line)
    except ValueError:
        raise ProtocolMismatch("The daemon sent a line that is not JSON") from None


async def close(writer):
    """Close a connection, dropping what a daemon that stopped reading never took."""
    if writer.transport.get_write_buffer_size():
        writer.transport.abort()
    writer.close()
    with contextlib.suppress(OSError, TimeoutError):
        await asyncio.wait_for(writer.wait_closed(), CONNECT_SECONDS)


def response_timeout(request):
    """How long a client waits for its response: past the daemon's own deadlines."""
    if request.get("command") in {"correct", "suggest"}:
        # The daemon bounds the correction by its timeout_seconds, at most 3,600.
        return 3600 + 10
    return max(request.get("timeout", 30), 90) + 5


async def control(request, *, optional=False):
    """Send one request and return the daemon's response as it is, errors included.

    Without a daemon this raises NotRunning, or returns None when `optional`."""
    try:
        reader, writer = await open_connection(request)
    except NotRunning:
        if optional:
            return None
        raise
    try:
        response = await read(reader, response_timeout(request))
    finally:
        await close(writer)
    if response is None:
        raise Error("The daemon closed the connection without a response")
    return check(response)


async def request(command, **fields):
    """Send one command; return its response or raise Error with the daemon's code."""
    response = await control({"command": command, **fields})
    if response.get("status") == "timeout":
        raise WaitTimeout(response.get("message", "Stopped waiting"))
    if response.get("status") != "ok":
        raise Error(response.get("message", "Operation failed"), response.get("code"))
    return response


class Subscription:
    """The daemon's event stream, as an async iterator of event objects.

    `hello` is the daemon's first reply: its state, as `status` reports it. Iteration
    ends when the daemon closes the stream, after a `closed` event that says why when
    it can. Leaving `async with`, or `close()`, ends the subscription and any capture.
    """

    def __init__(self, reader, writer, hello):
        self.reader, self.writer, self.hello = reader, writer, hello

    async def send(self, command):
        try:
            self.writer.write((json.dumps({"command": command}) + "\n").encode())
            await asyncio.wait_for(self.writer.drain(), CONNECT_SECONDS)
        except TimeoutError:
            raise Error("The daemon did not take the request in time", "timeout") from None
        except OSError as error:
            raise Error(f"The connection to the daemon failed: {error}") from None

    async def capture(self):
        """Arm capture. A `capture` event confirms it, or an `error` event refuses it."""
        await self.send("capture")

    async def release(self):
        """Disarm capture. A `capture` event confirms it."""
        await self.send("release")

    def __aiter__(self):
        return self

    async def __anext__(self):
        event = await read(self.reader)
        if event is None:
            raise StopAsyncIteration
        return event

    async def close(self):
        await close(self.writer)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.close()


async def subscribe(capture=False):
    """Subscribe to the daemon's events, arming capture from the start if asked.

    Raises Error with code `capture_taken` when another client captures already."""
    reader, writer = await open_connection({"command": "subscribe", "capture": capture})
    try:
        hello = await read(reader, CONNECT_SECONDS + 5)
        if hello is None:
            raise Error("The daemon closed the connection without a response")
        check(hello)
        if hello.get("status") != "ok":
            raise Error(hello.get("message", "Subscription failed"), hello.get("code"))
    except BaseException:
        await close(writer)
        raise
    return Subscription(reader, writer, hello)


class Training:
    """The daemon's private training session. Recordings started here use the
    daemon's backend and microphone, and their raw text comes back only here, in
    `result` events; `state` events say when a recording listens. Closing the
    connection cancels a recording and frees the daemon."""

    def __init__(self, reader, writer, session):
        self.reader, self.writer, self.session = reader, writer, session

    async def send(self, command):
        try:
            self.writer.write((json.dumps({"command": command}) + "\n").encode())
            await asyncio.wait_for(self.writer.drain(), CONNECT_SECONDS)
        except TimeoutError:
            raise Error("The daemon did not take the request in time", "timeout") from None
        except OSError as error:
            raise Error(f"The connection to the daemon failed: {error}") from None

    async def start(self):
        await self.send("start")

    async def stop(self):
        await self.send("stop")

    async def cancel(self):
        await self.send("cancel")

    async def next(self):
        """The next event; raises Error when the session ends or fails."""
        event = await read(self.reader)
        if event is None:
            raise Error("The training session closed")
        if event.get("status") == "error":
            check(event)
            raise Error(event.get("message", "Training failed"), event.get("code"))
        return event

    async def close(self):
        await close(self.writer)


async def training(config_path):
    """Open a training session for the daemon's configuration file. Raises Error
    with code `busy` during a dictation or another training session."""
    reader, writer = await open_connection(
        {"command": "training", "config_path": str(config_path.resolve())}
    )
    try:
        session = await read(reader, CONNECT_SECONDS + 5)
        if session is None:
            raise Error("The daemon closed the connection without a response")
        check(session)
        if session.get("status") == "error":
            raise Error(session.get("message", "Training failed"), session.get("code"))
        if session.get("event") != "session":
            raise Error("The daemon did not start a training session")
    except BaseException:
        await close(writer)
        raise
    return Training(reader, writer, session)
