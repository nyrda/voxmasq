"""Private, connection-owned training recordings using the daemon's backend."""

import asyncio
import json
import uuid

from .client import PROTOCOL


class CaptureText:
    error = None

    def __init__(self):
        self.text = ""
        self.chars = 0

    async def open(self):
        return self

    def append(self, text):
        if len(self.text) + len(text) > 16384:
            raise RuntimeError("Training transcript exceeded 16384 characters")
        self.text += text
        self.chars += len(text)

    def replace(self, text, *, final=False):
        if len(text) > 16384:
            raise RuntimeError("Training transcript exceeded 16384 characters")
        self.text = text
        self.chars = len(text)

    async def drain(self):
        pass

    async def close(self):
        pass


async def serve(app, reader, writer, request):
    from .daemon import CommandError

    async with app.lock:
        if request.get("config_path") != str(app.path.resolve()):
            raise CommandError("Training must use the daemon's configuration file", "config_path")
        if app.training or app.state != "idle" or (app.active and not app.active.done()):
            raise CommandError("Finish dictation or the other training session first", "busy")
        app.training = True
    incoming = owned = None
    capture = None

    async def send(event):
        writer.write((json.dumps(event) + "\n").encode())
        await asyncio.wait_for(writer.drain(), 3)

    try:
        await send(
            {
                "event": "session",
                "protocol": PROTOCOL,
                "backend": app.config.backend,
                "microphone": app.config.microphone,
            }
        )
        incoming = asyncio.create_task(reader.readline())
        previous = None
        while True:
            if previous != app.state:
                await send({"event": "state", "state": app.state})
                previous = app.state
            done, _ = await asyncio.wait(
                [incoming] + ([owned] if owned else []),
                timeout=0.05,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if incoming in done:
                line = incoming.result()
                if not line:
                    break
                message = json.loads(line)
                if not isinstance(message, dict):
                    raise ValueError("Training command must be an object")
                name = message.get("command")
                if name == "start":
                    if owned is not None:
                        raise RuntimeError("Training recording has not finished")
                    capture = CaptureText()
                    app.error = None
                    app.last_result = None
                    app.stop_capture = asyncio.Event()
                    app.recording_id = uuid.uuid4().hex
                    app.recording = app.config
                    app.captured_by = None
                    app.set_state("connecting")
                    owned = app.active = asyncio.create_task(app._record(sink=capture))
                elif name in {"stop", "cancel"}:
                    if owned:
                        app.stop_capture.set()
                        if name == "cancel":
                            owned.cancel()
                        elif app.state == "recording":
                            app.set_state("flushing")
                elif name == "close":
                    break
                else:
                    raise ValueError("Unknown training command")
                incoming = asyncio.create_task(reader.readline())
            if owned and owned.done():
                await asyncio.gather(owned, return_exceptions=True)
                if app.state == "connecting":
                    app.set_state("idle")
                result = app.last_result or {}
                status = result.get("status", "cancelled")
                await send(
                    {
                        "event": "result",
                        "status": status,
                        "text": capture.text if status == "completed" else "",
                        "message": "Training recording failed; check voxmasq status"
                        if status == "failed"
                        else "",
                    }
                )
                capture.text = ""
                owned = None
    finally:
        if incoming:
            incoming.cancel()
            await asyncio.gather(incoming, return_exceptions=True)
        if owned:
            owned.cancel()
            await asyncio.gather(owned, return_exceptions=True)
            if app.state in {"connecting", "recording", "flushing", "correcting", "draining"}:
                app.set_state("idle")
        if capture:
            capture.text = ""
        app.training = False
