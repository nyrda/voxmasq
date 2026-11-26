"""What the settings app knows, kept current from the files, systemd, and the daemon.

`Store` holds the configuration as the files say, the daemon's `health` or the
same checks run here when no daemon answers, the service's state, the
push-to-talk bindings, and the model downloads. Pages read it and listen for
changes; nothing here touches GTK.

One subscription follows the daemon's events. It is opened again whenever the
daemon goes away, and refreshes the store on the events that change what the
pages show. "Try it" arms capture on the same subscription.
"""

import asyncio
import contextlib
import logging
import time
import weakref
from dataclasses import dataclass, field

from .. import client, configure, firstrun, health, keymasq, models, service, vocabulary
from ..config import Config, load
from . import aio

log = logging.getLogger("voxmasq.gui")
# Seconds between attempts to reach a daemon that is not running.
RETRY_SECONDS = 2
# Seconds between checks of what sends no events: Keymasq and systemd.
POLL_SECONDS = 10
# Events after which the status shown may differ.
REFRESHING = {"backend", "reload", "models", "subscribed"}


@dataclass
class Download:
    model: str
    done: int = 0
    total: int = 0
    phase: str = "checking"
    error: str | None = None
    # The setup to select once the model is installed.
    select: object = None
    task: object = field(default=None, repr=False)
    # Cancel was pressed; the thread stops within one read and keeps the parts.
    cancelling: bool = False

    @property
    def running(self):
        return self.task is not None and not self.task.done() and not self.cancelling

    @property
    def share(self):
        return self.done / self.total if self.total else 0.0


class Store:
    def __init__(self, config_path):
        self.config_path = config_path
        self.config = None
        self.config_error = None
        # "unknown", "running", "not_running", or "mismatch"
        self.daemon = "unknown"
        self.daemon_error = None
        self.health = None
        self.keymasq = None
        self.correction = None
        self.service_report = None
        self.service = None
        self.recognition = None
        self.bindings = []
        # Superkeys that dictate with an instruction, by instruction.
        self.instruction_keys = {}
        # (replacements, terms) from vocabulary.toml, or the error reading it.
        self.vocabulary = None
        self.vocabulary_error = None
        # Whether each hosted backend has a key it can use.
        self.keys = {}
        # The models installed and the bytes of partial downloads, by name.
        self.models = {}
        self.downloads = {}
        self.capture_armed = False
        self.capture_error = None
        self._listeners = []
        self._event_listeners = []
        self._capture_wanted = 0
        self._subscription = None
        self._refresh_lock = asyncio.Lock()
        self._refresh_again = False
        self._wake = asyncio.Event()
        self._tasks = []
        # One change of the files at a time: each reads, changes, and saves one whole.
        self._config_lock = asyncio.Lock()
        # Set once everything was read the first time.
        self.loaded = asyncio.Event()

    # Listening. A widget's method is held weakly, so a page that is gone stops
    # listening by itself.

    @staticmethod
    def _hold(callback):
        if hasattr(callback, "__self__"):
            return weakref.WeakMethod(callback)
        return lambda: callback

    def listen(self, callback):
        """Call `callback(store)` after every change."""
        self._listeners.append(self._hold(callback))

    def listen_events(self, callback):
        """Call `callback(event)` for every daemon event."""
        self._event_listeners.append(self._hold(callback))

    def _call(self, listeners, value):
        for reference in list(listeners):
            callback = reference()
            if callback is None:
                listeners.remove(reference)
                continue
            try:
                callback(value)
            except Exception:
                log.exception("A page failed to update")

    def changed(self):
        self._call(self._listeners, self)

    # Lifecycle

    def start(self):
        self._tasks = [aio.spawn(self._follow()), aio.spawn(self._poll())]

    def refresh_soon(self):
        aio.spawn(self.refresh())

    async def refresh(self):
        """Read everything again. Calls that overlap run once more after the current."""
        if self._refresh_lock.locked():
            self._refresh_again = True
            return
        async with self._refresh_lock:
            while True:
                self._refresh_again = False
                await self._read()
                self.loaded.set()
                self.changed()
                if not self._refresh_again:
                    break

    async def _read(self):
        try:
            self.config = await aio.blocking(load, self.config_path)
            self.config_error = None
        except (OSError, ValueError, TypeError) as error:
            self.config_error = aio.message(error)
        if self.daemon == "running":
            try:
                self.health = await client.request("health")
            except client.Error as error:
                self.health = None
                self.daemon_error = aio.message(error)
        else:
            self.health = None
        if self.health is not None:
            self.keymasq = self.health["keymasq"]
            self.correction = self.health["correction"]
        else:
            # The checks the daemon would run, here; Keymasq at its default socket
            # when the settings cannot be read.
            config = self.config or await aio.blocking(Config)
            self.keymasq = await health.keymasq(config)
            self.correction = await aio.blocking(health.correction, config)
        try:
            self.service_report, reached = await service.status()
        except OSError as error:
            self.service_report, reached = {"error": aio.message(error)}, False
        self.service = firstrun.service(self.daemon, self.service_report, reached)
        if self.config is not None:
            self.recognition = await aio.blocking(firstrun.recognition, self.config)
            self.keys = await aio.blocking(
                lambda config: {
                    name: configure.has_key(config, name) for name in configure.hosted()
                },
                self.config,
            )
        self.models = await aio.blocking(
            lambda: {name: models.status(name, self.config) for name in models.MODELS}
        )
        self.bindings = await aio.blocking(keymasq.bindings)
        self.instruction_keys = await aio.blocking(keymasq.instruction_keys)
        try:
            self.vocabulary = await aio.blocking(vocabulary.load, self.vocabulary_path)
            self.vocabulary_error = None
        except (OSError, ValueError) as error:
            self.vocabulary, self.vocabulary_error = None, aio.message(error)

    @property
    def vocabulary_path(self):
        return vocabulary.path_for(self.config_path)

    @property
    def instructions_path(self):
        return configure.instructions_path(self.config_path)

    async def _poll(self):
        while True:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(POLL_SECONDS):
                    await self._wake.wait()
            self._wake.clear()
            await self.refresh()

    def wake(self):
        """Check now what is otherwise only polled, such as after starting Keymasq."""
        self._wake.set()

    async def _follow(self):
        """Follow the daemon's events for as long as the app runs."""
        while True:
            try:
                subscription = await client.subscribe()
            except client.ProtocolMismatch as error:
                await self._gone("mismatch", error)
                continue
            except (client.Error, OSError) as error:
                await self._gone("not_running", error)
                continue
            self._subscription = subscription
            self.daemon, self.daemon_error = "running", None
            try:
                if self._capture_wanted:
                    await subscription.capture()
                await self._dispatch(subscription.hello)
                async for event in subscription:
                    await self._dispatch(event)
            except (client.Error, OSError) as error:
                log.info("The daemon's event stream ended: %s", error)
            finally:
                self._subscription = None
                await subscription.close()
            if self.capture_armed:
                self.capture_armed = False
            await self._gone("not_running", None)

    async def _gone(self, state, error):
        changed = self.daemon != state
        self.daemon = state
        self.daemon_error = aio.message(error) if error else None
        self.capture_armed = False
        if changed:
            await self.refresh()
        await asyncio.sleep(RETRY_SECONDS)

    async def _dispatch(self, event):
        kind = event.get("event")
        if kind == "capture":
            self.capture_armed = bool(event.get("armed"))
            self.capture_error = None
        elif kind == "error" and event.get("code") == "capture_taken":
            self.capture_armed = False
            self.capture_error = "taken"
        self._call(self._event_listeners, event)
        if kind in REFRESHING:
            await self.refresh()
        elif kind in {"capture", "error"}:
            self.changed()

    # Capture for "Try it"

    def want_capture(self, wanted):
        """Arm capture while some "Try it" box is on screen, and release it after."""
        before = self._capture_wanted > 0
        self._capture_wanted = max(0, self._capture_wanted + (1 if wanted else -1))
        after = self._capture_wanted > 0
        if before != after and self._subscription is not None:
            subscription = self._subscription
            aio.spawn(subscription.capture() if after else subscription.release())
        if not after:
            self.capture_error = None

    # Model downloads

    def download(self, model, select=None):
        """Download `model`, or resume it, and select the setup `select` once done."""
        current = self.downloads.get(model)
        if current is not None and current.running:
            if select is not None:
                current.select = select
            self.changed()
            return current
        # A cancelled download still stopping holds the model's lock; wait for it.
        before = current.task if current is not None else None
        entry = Download(model, total=models.MODELS[model].size, select=select)
        self.downloads[model] = entry
        entry.task = aio.spawn(self._download(entry, before))
        self.changed()
        return entry

    async def _download(self, entry, before=None):
        last = 0.0
        if before is not None and not before.done():
            await asyncio.wait([before])

        def progress(event):
            nonlocal last
            entry.done, entry.total, entry.phase = event.done, event.total, event.phase
            now = time.monotonic()
            # Pages redraw at most four times a second.
            if now - last >= 0.25:
                last = now
                self.changed()

        try:
            await models.download_async(entry.model, progress=progress)
        except asyncio.CancelledError:
            # What it fetched stays, and the page offers to resume it.
            if self.downloads.get(entry.model) is entry:
                del self.downloads[entry.model]
            self.refresh_soon()
            raise
        except (models.ModelError, OSError) as error:
            entry.error = aio.message(error)
            self.changed()
            return
        self.downloads.pop(entry.model, None)
        if entry.select is not None:
            await self.select_choice(entry.select)
        await self.refresh()

    def cancel_download(self, model):
        entry = self.downloads.get(model)
        if entry is not None and entry.task is not None:
            entry.cancelling = True
            entry.select = None
            entry.task.cancel()
            self.changed()

    def downloading(self):
        return [entry for entry in self.downloads.values() if entry.running]

    # Configuration changes, written to the files; the daemon notices them.

    async def _change(self, function, *args, **kwargs):
        async with self._config_lock:
            self.config = await aio.blocking(function, self.config_path, *args, **kwargs)
        await self.refresh()

    async def write(self, function, *args, **kwargs):
        """Run a change of instructions.toml, vocabulary.toml, or Keymasq's files, one
        at a time, then read everything again; return what it returns."""
        try:
            async with self._config_lock:
                return await aio.blocking(function, *args, **kwargs)
        finally:
            await self.refresh()

    async def change_correction(self, **changes):
        await self._change(configure.change_correction, **changes)

    async def change_output(self, **changes):
        await self._change(configure.change_output, **changes)

    def forget_pending(self, keep=None):
        """A setup picked later wins over one waiting for its download, which goes on."""
        for entry in self.downloads.values():
            if entry.model != keep:
                entry.select = None

    async def select_choice(self, choice):
        await self._change(configure.select_choice, choice)

    async def select_backend(self, backend):
        await self._change(configure.select_backend, backend)

    async def set_microphone(self, name):
        await self._change(configure.set_microphone, name)

    async def save_key(self, backend, key, changes, select=True):
        await self._change(configure.save_key, backend, key, changes, select)

    async def remove_model(self, name, force=False):
        await aio.blocking(models.remove, name, config=self.config, force=force)
        await self.refresh()

    # Service

    async def fix_service(self, action):
        """Run the service action that `firstrun.service` chose."""
        if action == "install":
            await service.install(say=log.info)
        else:
            await service.start(restart=action == "restart", say=log.info)
        await self.refresh()
