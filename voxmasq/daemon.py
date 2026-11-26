import asyncio
import contextlib
import copy
import dataclasses
import json
import os
import signal
import sys
import time
import uuid

from . import models
from .backends import BACKENDS
from .config import load, runtime_dir, save
from .indicator import Indicator
from .notifications import Notifications
from .process import instance_lock
from .recording import record
from .vocabulary import load as load_vocabulary
from .vocabulary import path_for
from .watch import changes

DELIVERED = {"paste": "Pasted", "type": "Typed", "clipboard": "Copied"}


def providers(config, correction=True):
    """The dictation backend and correction engine, with their models, for the log."""
    text = f"dictation {config.backend}"
    # qwen-local logs what auto chose when its worker loads.
    for key in ("model", "device", "region"):
        if (value := config.options().get(key)) and value != "auto":
            text += f", {key} {value}"
    if not correction:
        return text
    settings = config.corrector()
    if settings is None:
        return text + "; correction off"
    text += (
        f"; correction {settings['engine']}, model {settings['model']}, "
        f"reasoning {settings['reasoning']}"
    )
    # pi_fast.ts requests a tier only from OpenAI providers.
    provider = settings["model"].partition("/")[0]
    openai = settings["engine"] == "codex" or (
        settings["engine"] == "pi" and provider in {"openai", "openai-codex"}
    )
    if openai and settings["speed"] != "standard":
        text += f", {settings['speed']}"
    return text


class Daemon:
    def __init__(self, config, path, overrides=None):
        self.config, self.path = config, path
        # Settings given on the command line, which hold whatever config.toml says.
        self.overrides = overrides or {}
        # The settings config.toml held when it was last read: at startup, these.
        self.loaded = config.as_dict()
        # The configuration of the current or last recording, with its choices at start.
        self.recording = config
        self.backend = BACKENDS[config.backend].create(config)
        self.state = "starting"
        self.idle_since = time.monotonic()
        self.active = None
        self.training = False
        self.stop_capture = asyncio.Event()
        self.shutdown = asyncio.Event()
        self.lock = asyncio.Lock()
        self.clients = set()
        self.last_result = None
        self.error = None
        self.recording_id = None
        self.notifications = Notifications(config.value("notifications", "enabled"))
        self.indicator = Indicator(config.indicator()) if config.indicator() else None
        self.preparing = None

    def overlay_active(self):
        return self.indicator is not None and not self.indicator.failed

    def snapshot(self):
        return {
            "status": "ok",
            "state": self.state,
            "backend": self.config.backend,
            "ready": self.backend.ready,
            "output": self.config.output,
            "training": self.training,
            "recording_id": self.recording_id,
            "last_result": self.last_result,
            "error": self.error,
        }

    def set_state(self, state):
        previous = self.state
        self.state = state
        if state == "idle":
            self.idle_since = time.monotonic()
        if state != previous:
            recording = state in {"connecting", "recording", "flushing", "correcting"}
            if self.indicator and not self.training and recording:
                self.indicator.show(state)
            if state == "recording" and not self.overlay_active():
                self.notifications.show("Listening", ongoing=True)
            elif state == "flushing" and not self.overlay_active():
                self.notifications.show("Finishing…", ongoing=True)
            elif state == "error":
                self.notifications.show("Dictation failed. Run voxmasq status for details.")
        line = f"Voxmasq: {state}"
        if state == "recording" and state != previous:
            # Training recordings are never corrected.
            line += f" with {providers(self.recording, correction=not self.training)}"
        print(line, file=sys.stderr, flush=True)

    async def _record(self, *, sink=None, chosen=None, names=()):
        attempted_inference = False
        config = self.recording
        try:
            options = {}
            if sink is not None:
                options["sink"] = sink
            else:
                mappings, terms = await asyncio.to_thread(load_vocabulary, path_for(self.path))
                options.update(mappings=mappings, terms=terms)
            attempted_inference = True
            result = await record(
                config,
                self.backend,
                self.stop_capture,
                self.set_state,
                indicator=self.indicator if sink is None else None,
                chosen=chosen,
                **options,
            )
            self.last_result = {"recording_id": self.recording_id, "status": "completed", **result}
            if result.get("correction_error"):
                print(f"Voxmasq: correction skipped: {result['correction_error']}", file=sys.stderr)
            if self.indicator and sink is None:
                if result.get("discarded"):
                    done = "Discarded"
                elif config.output != "keymasq":
                    done = "Done"
                elif config.corrector() is None:
                    done = "Typed"  # typed live while recording
                else:
                    done = DELIVERED.get(result.get("insert"), "Done")
                if result.get("correction_error"):
                    done += " uncorrected"
                applied = dict.fromkeys([*names, *result.get("instructions", ())])
                if applied:
                    done += " · " + ", ".join(applied)
                self.indicator.show("error" if result.get("correction_error") else "done", done)
            if not self.overlay_active():
                self.notifications.show("Finished")
        except asyncio.CancelledError:
            self.last_result = {"recording_id": self.recording_id, "status": "cancelled"}
            if self.indicator:
                self.indicator.show("hidden")
            if not self.overlay_active():
                self.notifications.show("Cancelled")
        except Exception as error:
            self.error = str(error)
            self.last_result = {
                "recording_id": self.recording_id,
                "status": "failed",
                "error": self.error,
            }
            if self.indicator:
                clipboard = "on the clipboard" in self.error
                self.indicator.show(
                    "error", "Copied to clipboard" if clipboard else "Dictation failed"
                )
            if self.backend.ready or not attempted_inference:
                self.notifications.show("Dictation failed. Run voxmasq status for details.")
            print(f"Voxmasq: {self.error}", file=sys.stderr, flush=True)
        finally:
            self.set_state(
                "error" if self.error and attempted_inference and not self.backend.ready else "idle"
            )

    async def reload(self):
        """Take the saved settings and instructions; return which of the two changed,
        as "settings" and "instructions".

        A recording keeps the configuration it started with: instructions apply to the
        next one, and changed settings wait until the daemon is idle."""
        changed = []
        while True:
            async with self.lock:
                config = await asyncio.to_thread(load, self.path)
                for key, value in self.overrides.items():
                    setattr(config, key, value)
                config.validate()
                if config.instructions != self.config.instructions:
                    self.config = dataclasses.replace(self.config, instructions=config.instructions)
                    changed = ["instructions"]
                saved = config.as_dict()
                # An unchanged file and the daemon's own saves change nothing.
                if saved in (self.loaded, self.config.as_dict()):
                    self.loaded = saved
                    return changed
                running = self.active is not None and not self.active.done()
                if not (running or self.training or self.state in {"starting", "switching"}):
                    # Noted first, so a file that cannot be applied is reported once.
                    self.loaded = saved
                    await self.configure(config, persist=False, restart=False)
                    return ["settings", *changed]
            await asyncio.sleep(0.2)

    async def settings_changed(self):
        changed = await self.reload()
        # Named by what changed.
        return f"{' and '.join(changed).capitalize()} loaded" if changed else None

    async def models_changed(self):
        """Load qwen-local again once idle when Qwen models were downloaded or
        removed, and return what changed.

        A missing model that arrives ends the error, auto picks the model that is
        now preferred, and removing the model in use reports it at once."""
        while True:
            async with self.lock:
                if self.config.backend != "qwen-local":
                    return None
                have = await asyncio.to_thread(models.installed)
                seen = self.backend.seen
                if have == seen:
                    return None
                running = self.active is not None and not self.active.done()
                if not (running or self.training or self.state in {"starting", "switching"}):
                    try:
                        await self.configure(self.config, persist=False, restart=True)
                    except Exception as error:
                        # A failed check keeps the previous worker, whose model may
                        # be gone, so it is closed and reported.
                        self.backend.seen = have
                        if self.state != "error":
                            await self.backend.close()
                            self.error = str(error)
                            self.set_state("error")
                        raise
                    added = [f"{models.MODELS[n].label} installed" for n in have if n not in seen]
                    gone = [f"{models.MODELS[n].label} removed" for n in seen if n not in have]
                    return ", ".join(added + gone) or None
            await asyncio.sleep(0.2)

    async def watch(self, folder, suffix, label, apply, failed):
        """Run `apply` when files ending in `suffix` change in `folder`, and show the
        message it returns, or `failed` with its error."""
        # The first pass only catches changes made while the daemon started.
        announce = False
        try:
            folder.parent.mkdir(parents=True, exist_ok=True)
            async for _ in changes(folder, suffix):
                try:
                    message = await apply()
                except Exception as error:
                    message = f"{failed}: {error}"
                else:
                    message = message if announce else None
                if message:
                    print(f"Voxmasq: {message}", file=sys.stderr, flush=True)
                    self.notifications.show(message)
                announce = True
        except Exception as error:
            message = f"Not watching {label}: {error}"
            print(f"Voxmasq: {message}", file=sys.stderr, flush=True)
            self.notifications.show(message)

    async def evict_idle_backend(self):
        # Serialize eviction with start/configuration so a new recording cannot
        # acquire a worker that is still being closed.
        if self.lock.locked():
            return
        async with self.lock:
            timeout = self.config.options().get("idle_timeout_seconds", 0)
            running = self.active is not None and not self.active.done()
            if (
                timeout
                and self.state == "idle"
                and not running
                and self.backend.ready
                and time.monotonic() - self.idle_since >= timeout
            ):
                await self.backend.close()
                print("Voxmasq: unloaded idle backend", file=sys.stderr, flush=True)

    async def prepare_correction(self, previous=None):
        """Start the Codex app server ahead of recordings, or stop it when unused."""
        from . import correction

        # Run after the previous preparation, so it cannot start a server this one retires.
        if previous:
            await asyncio.gather(previous, return_exceptions=True)
        try:
            await correction.prepare(self.config.corrector())
        except Exception as error:
            print(f"Voxmasq: correction engine did not start: {error}", file=sys.stderr, flush=True)

    async def initialize_backend(self):
        self.backend.validate()
        if not BACKENDS[self.config.backend].capture_during_prepare:
            await self.backend.prepare()

    async def configure(self, config, *, persist=True, restart=True):
        """Apply a configuration, and save it unless it was read from config.toml.

        The backend is replaced when its settings changed, when it failed, or when
        `restart` asks for it; otherwise a loaded model stays loaded."""
        # The file gets the configuration as given; the daemon keeps its command line.
        saved, config = config, dataclasses.replace(config, **self.overrides)
        restart = (
            restart
            or self.state == "error"
            or config.backend != self.config.backend
            or config.options() != self.config.options()
        )
        if restart:
            candidate = BACKENDS[config.backend].create(config)
            candidate.validate()
            self.set_state("switching")
            await self.backend.close()
            self.backend = candidate
        elif persist:
            save(saved, self.path)
        if config.indicator() != self.config.indicator():
            if self.indicator:
                await self.indicator.close()
            self.indicator = Indicator(config.indicator()) if config.indicator() else None
        self.config = config
        self.notifications.enabled = config.value("notifications", "enabled")
        try:
            if restart:
                await self.initialize_backend()
                if persist:
                    save(saved, self.path)
            print(f"Voxmasq: {providers(config)}", file=sys.stderr, flush=True)
            self.preparing = asyncio.create_task(self.prepare_correction(self.preparing))
            if restart:
                self.error = None
                self.set_state("idle")
        except Exception as error:
            if restart:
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
            if self.training:
                raise RuntimeError("Vocabulary training owns the daemon; close the trainer first")
            if self.state in {"starting", "switching"}:
                raise RuntimeError("Backend is not ready")
            running = self.active is not None and not self.active.done()
            if name == "toggle":
                if self.state in {"flushing", "correcting", "draining"}:
                    return self.snapshot()
                name = "stop" if running else "start"
            if name == "start":
                if self.state in {"connecting", "recording"}:
                    return self.snapshot()
                if running:
                    raise RuntimeError("Previous recording is still finishing")
                if self.state == "error":
                    raise RuntimeError("Select a backend again to recover from the backend error")
                names = request.get("with", [])
                correction = request.get("correction")
                if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
                    raise ValueError("with must be a list of instruction names")
                if correction is not None and type(correction) is not bool:
                    raise ValueError("correction must be true or false")
                # Recordings keep the configuration they started with.
                self.recording, chosen = self.config.choose(names, correction)
                self.error = None
                self.stop_capture = asyncio.Event()
                self.recording_id = uuid.uuid4().hex
                self.set_state("connecting")
                # The overlay names what was chosen, without slot values.
                names = [name.partition(":")[0] for name in names]
                self.active = asyncio.create_task(self._record(chosen=chosen, names=names))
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
                            self.notifications.show("Cancelled")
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

                    # Instructions are not sent; keep the ones just read from their files.
                    config = Config(**request["config"], instructions=config.instructions)
                config.validate()
                target = request.get("backend_name")
                if target is not None and target != self.config.backend:
                    BACKENDS[target].create(config).validate()
                    updated = copy.deepcopy(self.config)
                    # Only what was set, so defaults stay out of the file.
                    if options := config.backends.get(target):
                        updated.backends[target] = options
                    else:
                        updated.backends.pop(target, None)
                    save(updated, self.path)
                    self.config = updated
                    return self.snapshot()
                # Selecting a backend also reloads one that failed or lost its worker.
                restart = name == "backend" or request.get("restart") is True
                await self.configure(config, restart=restart)
            else:
                raise ValueError(f"Unknown command: {name}")
            return self.snapshot()

    async def wait_for_command(self, request, accepted):
        rid = accepted.get("recording_id")
        name = request["command"]
        if rid is None:
            # No-op commands such as stop while idle have nothing to wait for.
            return accepted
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
                if request.get("command") == "training":
                    from .training import serve

                    await serve(self, reader, writer, request)
                    return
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
            print(f"Voxmasq: {providers(self.config)}", file=sys.stderr, flush=True)
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, self.shutdown.set)
            opener = asyncio.create_task(self.initialize_backend())
            self.preparing = asyncio.create_task(self.prepare_correction())
            stopper = asyncio.create_task(self.shutdown.wait())
            folder = self.path.parent
            # The settings file under whatever name --config gave it, instructions.toml,
            # and vocabulary.toml, which changes nothing here since each recording reads it.
            names = (self.path.name, ".toml")
            watchers = [
                asyncio.create_task(
                    self.watch(
                        folder,
                        names,
                        "configuration",
                        self.settings_changed,
                        "Configuration not loaded",
                    )
                ),
                # Downloads and removals rename a model's folder in or out whole.
                asyncio.create_task(
                    self.watch(
                        models.root(),
                        tuple(models.MODELS),
                        "Qwen models",
                        self.models_changed,
                        "Qwen model change",
                    )
                ),
            ]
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
                    await self.evict_idle_backend()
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
                for watcher in watchers:
                    watcher.cancel()
                await asyncio.gather(opener, stopper, *watchers, return_exceptions=True)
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
                from .correction import retire

                if self.preparing:
                    self.preparing.cancel()
                    await asyncio.gather(self.preparing, return_exceptions=True)
                await retire()
                if self.indicator:
                    await self.indicator.close()
                await self.notifications.close()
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
