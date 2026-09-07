import asyncio
import contextlib
import json
import os
import signal
import sys
import uuid

from .backends import BACKENDS
from .config import load, runtime_dir, save
from .process import instance_lock
from .recording import record


class Daemon:
    def __init__(self, config, path):
        self.config, self.path = config, path
        self.backend = BACKENDS[config.backend].create(config)
        self.state = "starting"
        self.active = None
        self.stop_capture = asyncio.Event()
        self.shutdown = asyncio.Event()
        self.lock = asyncio.Lock()
        self.clients = set()
        self.last_result = None
        self.error = None
        self.recording_id = None

    def snapshot(self):
        return {
            "status": "ok",
            "state": self.state,
            "backend": self.config.backend,
            "ready": self.backend.ready,
            "output": self.config.output,
            "recording_id": self.recording_id,
            "last_result": self.last_result,
            "error": self.error,
        }

    def set_state(self, state):
        self.state = state
        print(f"Voxmasq: {state}", file=sys.stderr, flush=True)

    async def _record(self):
        try:
            result = await record(self.config, self.backend, self.stop_capture, self.set_state)
            self.last_result = {"recording_id": self.recording_id, "status": "completed", **result}
        except asyncio.CancelledError:
            self.last_result = {"recording_id": self.recording_id, "status": "cancelled"}
        except Exception as error:
            self.error = str(error)
            self.last_result = {
                "recording_id": self.recording_id,
                "status": "failed",
                "error": self.error,
            }
            print(f"Voxmasq: {self.error}", file=sys.stderr, flush=True)
        finally:
            self.set_state("error" if self.error and not self.backend.ready else "idle")

    async def configure(self, config):
        candidate = BACKENDS[config.backend].create(config)
        candidate.validate()
        self.set_state("switching")
        await self.backend.close()
        self.backend = candidate
        self.config = config
        try:
            await candidate.prepare()
            save(config, self.path)
            self.error = None
            self.set_state("idle")
        except Exception as error:
            await candidate.close()
            self.error = str(error)
            self.set_state("error")
            raise

    async def command(self, request):
        name = request["command"]
        if name == "status":
            return self.snapshot()
        # Status and cancellation of startup remain responsive during preparation.
        if name == "shutdown":
            self.shutdown.set()
            return self.snapshot()
        async with self.lock:
            if self.state in {"starting", "switching"}:
                raise RuntimeError("Backend is not ready")
            running = self.active is not None and not self.active.done()
            if name == "toggle":
                if self.state in {"flushing", "draining"}:
                    return self.snapshot()
                name = "stop" if running else "start"
            if name == "start":
                if self.state in {"connecting", "recording"}:
                    return self.snapshot()
                if running:
                    raise RuntimeError("Previous recording is still finishing")
                if self.state == "error":
                    raise RuntimeError("Select a backend again to recover from the backend error")
                self.error = None
                self.stop_capture = asyncio.Event()
                self.recording_id = uuid.uuid4().hex
                self.set_state("connecting")
                self.active = asyncio.create_task(self._record())
            elif name in {"stop", "cancel"}:
                if running:
                    self.stop_capture.set()
                    if name == "cancel" or self.state == "connecting":
                        self.active.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await self.active
                        if self.state == "connecting":
                            self.last_result = {
                                "recording_id": self.recording_id,
                                "status": "cancelled",
                            }
                            self.set_state("idle")
                    elif self.state == "recording":
                        self.set_state("flushing")
            elif name in {"backend", "configure"}:
                if running:
                    raise RuntimeError("Stop the recording before changing configuration")
                if "config_path" in request and request["config_path"] != str(self.path.resolve()):
                    raise RuntimeError(
                        "The running daemon uses a different configuration file; pass its --config path"
                    )
                config = load(self.path)
                if name == "backend":
                    config.backend = request["backend"]
                elif "config" in request:
                    from .config import Config

                    config = Config(**request["config"])
                config.validate()
                await self.configure(config)
            else:
                raise ValueError(f"Unknown command: {name}")
            return self.snapshot()

    async def wait_for_command(self, request, accepted):
        rid = accepted.get("recording_id")
        name = request["command"]
        deadline = asyncio.get_running_loop().time() + request.get("timeout", 30)
        while True:
            result = self.snapshot()
            last = result.get("last_result") or {}
            if last.get("recording_id") == rid:
                if last["status"] == "failed":
                    return {"status": "error", "message": last["error"]}
                return result
            if name == "start" and result["state"] == "recording" and result["recording_id"] == rid:
                return result
            if result["state"] in {"idle", "error"} or result["recording_id"] != rid:
                return result
            if asyncio.get_running_loop().time() >= deadline:
                return {
                    "status": "timeout",
                    "message": "Stopped waiting; the recording may still be active",
                }
            await asyncio.sleep(0.02)

    async def client(self, reader, writer):
        task = asyncio.current_task()
        self.clients.add(task)
        try:
            try:
                request = json.loads(await asyncio.wait_for(reader.readline(), 5))
                if not isinstance(request, dict):
                    raise ValueError("Request must be an object")
                timeout = request.get("timeout", 30)
                if type(timeout) not in {int, float} or not 0 < timeout <= 3600:
                    raise ValueError("timeout must be between 0 and 3600 seconds")
                response = await self.command(request)
                if request.get("wait") and request["command"] in {"start", "stop", "cancel"}:
                    response = await self.wait_for_command(request, response)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, TimeoutError) as error:
                response = {"status": "error", "message": str(error)}
            writer.write((json.dumps(response) + "\n").encode())
            await writer.drain()
        except (OSError, ConnectionError):
            pass
        finally:
            self.clients.discard(task)
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def run(self):
        with instance_lock():
            path = runtime_dir() / "control.sock"
            path.unlink(missing_ok=True)
            server = await asyncio.start_unix_server(self.client, path=str(path), limit=65536)
            os.chmod(path, 0o600)
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, self.shutdown.set)
            opener = asyncio.create_task(self.backend.prepare())
            stopper = asyncio.create_task(self.shutdown.wait())
            try:
                done, _ = await asyncio.wait([opener, stopper], return_when=asyncio.FIRST_COMPLETED)
                if opener in done:
                    try:
                        opener.result()
                        self.set_state("idle")
                    except Exception as error:
                        self.error = str(error)
                        self.set_state("error")
                while not self.shutdown.is_set():
                    process = getattr(self.backend, "process", None)
                    if self.state == "idle" and process and process.returncode is not None:
                        self.error = "Local worker exited; select the backend again to reload"
                        self.set_state("error")
                    try:
                        await asyncio.wait_for(self.shutdown.wait(), 0.5)
                    except TimeoutError:
                        pass
            finally:
                opener.cancel()
                stopper.cancel()
                await asyncio.gather(opener, stopper, return_exceptions=True)
                server.close()
                await server.wait_closed()
                for client in list(self.clients):
                    client.cancel()
                await asyncio.gather(*self.clients, return_exceptions=True)
                if self.active and not self.active.done():
                    self.active.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await self.active
                await self.backend.close()
                path.unlink(missing_ok=True)
                for sig in (signal.SIGINT, signal.SIGTERM):
                    loop.remove_signal_handler(sig)


async def control(request, *, optional=False):
    try:
        path = runtime_dir() / "control.sock"
    except RuntimeError:
        if optional:
            return None
        raise
    try:
        reader, writer = await asyncio.open_unix_connection(str(path))
    except (FileNotFoundError, ConnectionRefusedError):
        if optional:
            return None
        raise RuntimeError(
            "Voxmasq is not running; use `systemctl --user start voxmasq` or `voxmasq daemon`"
        ) from None
    try:
        writer.write((json.dumps(request) + "\n").encode())
        await writer.drain()
        timeout = max(request.get("timeout", 30), 90) + 5
        return json.loads(await asyncio.wait_for(reader.readline(), timeout))
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
