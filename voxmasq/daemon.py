import asyncio
import collections
import contextlib
import copy
import dataclasses
import json
import os
import signal
import sys
import time
import uuid

from . import __version__, health, models, wayland
from .backends import BACKENDS
from .client import PROTOCOL, socket_path
from .config import Config, choices, load, load_instructions, save
from .indicator import Indicator
from .notifications import Notifications
from .output import ClipboardError
from .process import instance_lock
from .recording import applied, correct_text, record
from .vocabulary import TermsError, path_for, selected_terms, terms_dir
from .vocabulary import load as load_vocabulary
from .watch import changes

DELIVERED = {"paste": "Pasted", "type": "Typed", "clipboard": "Copied"}
DICTATION_FAILED = "Dictation failed. Run voxmasq status for details."
CLIPBOARD_FAILED = "Dictation not delivered: the clipboard is unavailable. Run voxmasq status."
CLIPBOARD_FAILED_TYPED = "Typed, but the clipboard is unavailable. Run voxmasq status."
# Requests hold at most 16,384 characters of text to correct.
REQUEST_LIMIT = 256 * 1024
RUNNING = {"connecting", "recording", "flushing", "correcting", "draining"}


class CommandError(RuntimeError):
    """A refused command, with the error code its response carries."""

    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


def line(message):
    return (json.dumps(message) + "\n").encode()


class Subscriber:
    """One event stream. Publishing only queues, so a subscriber that reads slowly or
    not at all never delays recording or delivery: once its queue is full, or a write
    to it stalls, it is dropped."""

    LIMIT = 256
    WRITE_SECONDS = 5

    def __init__(self):
        self.events = collections.deque()
        self.wake = asyncio.Event()
        self.closed = None
        # The task writing to the client, stopped when the subscriber is dropped.
        self.pumping = None

    def push(self, event):
        if self.closed:
            return
        last = self.events[-1] if self.events else None
        if (
            event["event"] == "draft"
            and last
            and last["event"] == "draft"
            and last["recording_id"] == event["recording_id"]
        ):
            # A draft replaces the whole previous one, so a pending one is outdated.
            self.events[-1] = event
        elif len(self.events) >= self.LIMIT:
            self.close("dropped", "The subscriber did not read its events")
            return
        else:
            self.events.append(event)
        self.wake.set()

    def close(self, reason, message=""):
        if self.closed:
            return
        self.closed = reason
        if reason == "dropped":
            self.events.clear()
            if self.pumping and not self.pumping.done():
                # Its writes stall, so its connection just ends.
                self.pumping.cancel()
                return
        self.events.append({"event": "closed", "reason": reason, "message": message})
        self.wake.set()

    async def pump(self, writer):
        """Write queued events until the subscriber closes or stalls."""
        # Drain then waits until every byte reached the socket, so a client that stops
        # reading meets the write deadline even when little is pending.
        writer.transport.set_write_buffer_limits(high=0)
        while True:
            await self.wake.wait()
            self.wake.clear()
            while self.events:
                writer.write(line(self.events.popleft()))
            if self.closed:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(writer.drain(), 0.5)
                return
            try:
                await asyncio.wait_for(writer.drain(), self.WRITE_SECONDS)
            except TimeoutError:
                self.closed = "dropped"
                return


def ms(seconds):
    return f"{max(0, round(seconds * 1000))}ms"


def asr_label(config, backend=None):
    parts = []
    options = config.options()
    for key in ("model", "device", "region", "speed"):
        value = options.get(key)
        if value == "auto" and backend is not None:
            value = getattr(backend, key, None)
        if value and value != "auto":
            parts.append(str(value))
    return f"{config.backend}({','.join(parts)})" if parts else config.backend


def corr_label(config, correction=True):
    if not correction:
        return "off"
    settings = config.corrector()
    if settings is None:
        return "off"
    if BACKENDS[config.backend].one_pass:
        return "one-pass"
    parts = [settings["model"], settings["reasoning"]]
    # pi_fast.ts requests a tier only from OpenAI providers.
    provider = settings["model"].partition("/")[0]
    openai = settings["engine"] == "codex" or (
        settings["engine"] == "pi" and provider in {"openai", "openai-codex"}
    )
    if openai and settings["speed"] != "standard":
        parts.append(settings["speed"])
    return f"{settings['engine']}({','.join(parts)})"


def format_tokens(counts):
    if not counts:
        return None
    parts = [f"{counts['input']}in", f"{counts['cached']}c", f"{counts['output']}out"]
    if (reasoning := counts.get("reasoning")) is not None:
        parts.append(f"{reasoning}r")
    return "/".join(parts)


def timing(config, result, *, backend=None, correction=True):
    """One completed dictation's models, per-step durations after stop, and context
    as compact `key=value` pairs for the journal and `scripts/latency.py`."""
    pairs = [
        ("asr", asr_label(config, backend)),
        ("corr", corr_label(config, correction=correction)),
    ]
    if (audio := result.get("audio_seconds")) is not None:
        pairs.append(("audio", f"{audio:.2f}s"))
    timeline = result.get("timeline") or {}
    prev = 0.0
    if "audio_closed" in timeline:
        pairs.append(("close", ms(timeline["audio_closed"])))
        prev = timeline["audio_closed"]
    if "draft_final" in timeline:
        pairs.append(("draft", ms(timeline["draft_final"] - prev)))
        prev = timeline["draft_final"]
    if "correction_done" in timeline:
        if "correction_sent" in timeline:
            pairs.append(("wait", ms(timeline["correction_sent"] - prev)))
            if waited := result.get("correction_waited_for"):
                pairs.append(("waited", waited))
            if "first_token" in timeline:
                pairs.append(("ttft", ms(timeline["first_token"] - timeline["correction_sent"])))
                pairs.append(("gen", ms(timeline["correction_done"] - timeline["first_token"])))
            else:
                pairs.append(
                    ("turn", ms(timeline["correction_done"] - timeline["correction_sent"]))
                )
        else:
            pairs.append(("wait", ms(timeline["correction_done"] - prev)))
            if waited := result.get("correction_waited_for"):
                pairs.append(("waited", waited))
        prev = timeline["correction_done"]
    if "delivered" in timeline:
        pairs.append(("deliver", ms(timeline["delivered"] - prev)))
        pairs.append(("total", ms(timeline["delivered"])))
    elif timeline:
        pairs.append(("total", ms(max(timeline.values()))))
    if (rest := result.get("correction_rest_characters")) is not None:
        pairs.append(("rest", f"{rest}ch"))
    if tok := format_tokens(result.get("correction_tokens")):
        pairs.append(("tok", tok))
    return "done " + " ".join(f"{k}={v}" for k, v in pairs)


def providers(config, correction=True):
    """The dictation backend and correction engine, with their models, for the log."""
    text = f"dictation {config.backend}"
    # qwen-local logs what auto chose when its worker loads.
    for key in ("model", "device", "region", "speed"):
        if (value := config.options().get(key)) and value != "auto":
            text += f", {key} {value}"
    if not correction:
        return text
    settings = config.corrector()
    if settings is None:
        return text + "; correction off"
    if BACKENDS[config.backend].one_pass:
        return text + "; one-pass correction"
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
        self.display_seen = None
        self.preparing = None
        self.subscribers = set()
        # The subscriber that receives dictations instead of Keymasq or stdout.
        self.capture = None
        self.correcting = False
        self.suggesting = False
        # The last time config.toml, instructions.toml, or vocabulary.toml was read.
        self.reloaded = {"ok": True, "file": None, "error": None, "at": None}
        self.backend_seen = None
        # The installed Qwen models last published.
        self.models_seen = None
        # The last dictation whose result was published, and the capture it started with.
        self.reported = None
        self.captured_by = None

    def overlay_active(self):
        indicator = self.indicator
        return indicator is not None and not indicator.failed and not indicator.lost

    def running(self):
        return self.active is not None and not self.active.done()

    def backend_status(self):
        """The selected backend: `ready`, `loading`, `unloaded` until the first dictation
        loads it, or `error` with the message."""
        if self.state == "error":
            status = "error"
        elif self.state in {"starting", "switching"} or (self.running() and not self.backend.ready):
            status = "loading"
        else:
            status = "ready" if self.backend.ready else "unloaded"
        return {
            "name": self.config.backend,
            "status": status,
            "ready": self.backend.ready,
            "error": self.error if status == "error" else None,
        }

    def snapshot(self):
        return {
            "status": "ok",
            "protocol": PROTOCOL,
            "version": __version__,
            "state": self.state,
            "error": self.error,
            "backend": self.backend_status(),
            "output": self.config.output,
            "training": self.training,
            "recording_id": self.recording_id,
            "last_result": self.last_result,
            "capture": self.capture is not None,
            "reload": self.reloaded,
        }

    async def health(self):
        """The status, plus everything the settings app shows: the correction engine,
        the Keymasq session, the push-to-talk superkey, and the configuration file."""
        report = self.snapshot()
        report["backend"] = {**report["backend"], **await asyncio.to_thread(self.models)}
        report["correction"] = health.correction(self.config)
        report["keymasq"] = await health.keymasq(self.config)
        report["superkey"] = health.superkey()
        report["display"] = {
            "needed": health.display_needed(self.config),
            **await wayland.refresh(),
        }
        report["config_path"] = str(self.path)
        return report

    def models(self):
        """The Qwen models, each with whether it is installed or partly downloaded, and
        whether qwen-local has a model it may load; None for a hosted backend."""
        found = [models.status(name, self.config) for name in models.MODELS]
        usable = bool(models.users(self.config)) if self.config.backend == "qwen-local" else None
        return {"models": found, "model_installed": usable}

    def publish(self, event, to=None):
        """Queue an event for every subscriber, or for `to` only."""
        for subscriber in [to] if to else list(self.subscribers):
            subscriber.push(event)

    def check_backend(self):
        status = self.backend_status()
        if status != self.backend_seen:
            self.backend_seen = status
            self.publish({"event": "backend", **status})

    def arm(self, subscriber):
        if self.capture is not None and self.capture is not subscriber:
            raise CommandError(
                "Another client is capturing dictations; close it first", "capture_taken"
            )
        if self.capture is None:
            self.capture = subscriber
            self.publish({"event": "capture", "armed": True})

    def disarm(self, subscriber):
        if self.capture is subscriber:
            self.capture = None
            self.publish({"event": "capture", "armed": False})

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
                self.notifications.show(DICTATION_FAILED, error=True)
        if state != previous:
            self.publish(
                {
                    "event": "state",
                    "state": state,
                    "recording_id": self.recording_id,
                    "training": self.training,
                    "captured": state in RUNNING and self.captured_by is not None,
                    "error": self.error,
                }
            )
            self.check_backend()

    async def _record(
        self, *, sink=None, chosen=None, names=(), given=None, term_lists=(), capture=None
    ):
        """Run one dictation. A captured one reports to `capture` and delivers nothing,
        even if that subscriber has gone. Training's `sink` keeps its text private."""
        attempted_inference = False
        config = self.recording
        rid = self.recording_id
        final = {}
        result = None
        captured = capture is not None
        try:
            options = {}
            if sink is not None:
                options["sink"] = sink
            else:
                vocab = await asyncio.to_thread(load_vocabulary, path_for(self.path))
                mappings = vocab.replacements
                terms = vocab.resolve(term_lists)

                def on_text(text):
                    if captured and self.capture is not capture:
                        # Released or disconnected: its text goes nowhere.
                        return
                    draft = {"event": "draft", "recording_id": rid, "captured": captured}
                    self.publish({**draft, "text": text}, capture)

                options.update(
                    mappings=mappings,
                    terms=terms,
                    captured=captured,
                    on_text=on_text,
                    on_final=final.update,
                )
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
            summary = timing(config, result, backend=self.backend, correction=not self.training)
            print(f"Voxmasq: {summary}", file=sys.stderr, flush=True)
            if self.indicator and sink is None:
                if result.get("discarded"):
                    done = "Discarded"
                elif captured:
                    done = "Captured"
                elif config.output != "keymasq":
                    done = "Done"
                elif config.corrector() is None:
                    done = "Typed"  # typed live while recording
                else:
                    done = DELIVERED.get(result.get("insert"), "Done")
                if result.get("correction_error"):
                    done += " uncorrected"
                if result.get("delivery_warning"):
                    done += ", clipboard failed"
                shown = dict.fromkeys([*names, *result.get("instructions", ())])
                if shown:
                    done += " · " + ", ".join(shown)
                failed = result.get("correction_error") or result.get("delivery_warning")
                self.indicator.show("error" if failed else "done", done)
            if warning := result.get("delivery_warning"):
                print(f"Voxmasq: {warning}", file=sys.stderr, flush=True)
            if not self.overlay_active():
                if warning:
                    self.notifications.show(CLIPBOARD_FAILED_TYPED, error=True)
                else:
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
                # Errors can quote a provider's response, so only Voxmasq's own are named.
                clipboard = isinstance(error, ClipboardError) or isinstance(
                    error.__cause__, ClipboardError
                )
                self.notifications.show(
                    CLIPBOARD_FAILED if clipboard else DICTATION_FAILED, error=True
                )
            print(f"Voxmasq: {self.error}", file=sys.stderr, flush=True)
        finally:
            if sink is None:
                self.report(rid, config, final, result, given or {}, capture)
            self.set_state(
                "error" if self.error and attempted_inference and not self.backend.ready else "idle"
            )

    def report(self, rid, config, final, result, given, capture):
        """Publish a dictation's outcome. A captured dictation's text goes only to the
        client that captured it; others learn that it ended."""
        self.reported = rid
        last = self.last_result if (self.last_result or {}).get("recording_id") == rid else {}
        status = last.get("status", "cancelled")
        event = {
            "event": "result",
            "recording_id": rid,
            "status": status,
            "error": last.get("error"),
            "captured": capture is not None,
        }
        # The text goes to the capturing client only while it still holds capture.
        holder = capture if capture is not None and self.capture is capture else None
        if capture is not None:
            for subscriber in self.subscribers - {holder}:
                subscriber.push(event)
            if holder is None:
                return
        delivery = final.get("delivery")
        if delivery is not None:
            sends = delivery["mode"] != "none"
            delivered = status == "completed" and capture is None and sends
            delivery = {**delivery, "captured": capture is not None, "delivered": delivered}
        full = {
            **event,
            "text": final.get("text"),
            "draft": final.get("draft"),
            "instructions": applied(config.catalog(), given, final) if final else [],
            "delivery": delivery,
            "metrics": result,
        }
        if holder is not None:
            holder.push(full)
        else:
            self.publish(full)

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
                # A text correction keeps the engine it started with, like a recording.
                busy = running or self.training or self.correcting or self.suggesting
                if not (busy or self.state in {"starting", "switching"}):
                    # Noted first, so a file that cannot be applied is reported once.
                    self.loaded = saved
                    await self.configure(config, persist=False, restart=False)
                    return ["settings", *changed]
            await asyncio.sleep(0.2)

    def failed_file(self):
        """Which file a failed reload could not use: instructions.toml when it is invalid
        on its own, else the settings file."""
        try:
            instructions = load_instructions(self.path.parent / "instructions.toml")
            Config(instructions=instructions).validate_instructions()
        except Exception:
            return "instructions.toml"
        return self.path.name

    def note_reload(self, outcome):
        self.reloaded = {**outcome, "at": time.time()}
        self.publish({"event": "reload", **self.reloaded})

    async def settings_changed(self):
        """Take saved settings and instructions, and check vocabulary.toml, which each
        recording reads; note the outcome for status and subscribers."""
        try:
            changed = await self.reload()
        except Exception as error:
            file = await asyncio.to_thread(self.failed_file)
            self.note_reload({"ok": False, "file": file, "error": str(error)})
            raise
        try:
            vocab = await asyncio.to_thread(load_vocabulary, path_for(self.path))
        except Exception as error:
            file = "terms" if isinstance(error, TermsError) else "vocabulary.toml"
            self.note_reload({"ok": False, "file": file, "error": str(error)})
            return f"Vocabulary not loaded: {error}"
        dangling = [
            f"[{inst}] -> {term_list}"
            for inst, entry in self.config.instructions.items()
            for term_list in entry.get("terms", ())
            if term_list not in vocab.lists
        ]
        if dangling:
            message = f"Instructions reference missing term list(s): {', '.join(dangling)}"
            self.note_reload({"ok": False, "file": "instructions.toml", "error": message})
            return f"Vocabulary not loaded: {message}"
        self.note_reload({"ok": True, "file": None, "error": None, "changed": changed})
        # Named by what changed.
        return f"{' and '.join(changed).capitalize()} loaded" if changed else None

    async def terms_changed(self):
        """Re-check vocabulary and configuration after a term list file changes."""
        return await self.settings_changed()

    async def models_changed(self):
        """Load qwen-local again once idle when Qwen models were downloaded or
        removed, and return what changed.

        A missing model that arrives ends the error, auto picks the model that is
        now preferred, and removing the model in use reports it at once."""
        installed = await asyncio.to_thread(models.installed)
        if installed != self.models_seen:
            self.models_seen = installed
            self.publish({"event": "models", "installed": installed})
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
            settings = None if BACKENDS[self.config.backend].one_pass else self.config.corrector()
            await correction.prepare(settings)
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
        unavailable = None
        if restart:
            candidate = BACKENDS[config.backend].create(config)
            try:
                candidate.validate()
            except Exception as error:
                # A command fails as asked. A saved file is valid, but its backend
                # cannot start yet, such as while its model downloads: the other
                # settings still apply, and the backend reports why it is not ready.
                if persist:
                    raise
                unavailable = error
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
        if unavailable is not None:
            print(f"Voxmasq: {providers(config)}", file=sys.stderr, flush=True)
            self.preparing = asyncio.create_task(self.prepare_correction(self.preparing))
            self.error = str(unavailable)
            print(f"Voxmasq: {self.error}", file=sys.stderr, flush=True)
            self.set_state("error")
            return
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

    def check_path(self, request):
        if "config_path" in request and request["config_path"] != str(self.path.resolve()):
            raise CommandError(
                "The running daemon uses a different configuration file; pass its --config path",
                "config_path",
            )

    async def correct(self, request):
        """Correct supplied text like a dictation's draft, without delivering it."""
        # First, so a client with another configuration can correct by itself.
        self.check_path(request)
        if self.training:
            raise CommandError(
                "Vocabulary training owns the daemon; close the trainer first", "busy"
            )
        if self.running() or self.state not in {"idle", "error"}:
            raise CommandError("Dictation is busy; correct text once it is idle", "busy")
        if self.correcting:
            raise CommandError("Another text correction is running", "busy")
        names = request.get("with", [])
        term_lists = request.get("terms", [])
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise ValueError("with must be a list of instruction names")
        if not isinstance(term_lists, list) or not all(isinstance(n, str) for n in term_lists):
            raise ValueError("terms must be a list of term list names")
        self.correcting = True

        async def run():
            # A preparation still running may retire the engine this correction uses.
            # New ones wait until it finishes: see reload and configure.
            if self.preparing:
                await asyncio.gather(self.preparing, return_exceptions=True)
            _, preset = self.config.choose(names, correction=True)
            selected = selected_terms(term_lists, preset, choices(names))
            vocab = await asyncio.to_thread(load_vocabulary, path_for(self.path))
            terms = vocab.resolve(selected)
            return await correct_text(
                self.config,
                request.get("text"),
                names=names,
                mappings=vocab.replacements,
                terms=terms,
            )

        try:
            # The correction bounds itself; this bounds a session that ignores it.
            timeout = self.config.value("correction", "timeout_seconds") * 2 + 10
            result = await asyncio.wait_for(run(), timeout)
        finally:
            self.correcting = False
        return {"status": "ok", "protocol": PROTOCOL, **result}

    async def suggest(self, request):
        """Ask the correction engine for ASR spelling hints for a topic."""
        from .correction import suggest_terms

        self.check_path(request)
        if self.suggesting:
            raise CommandError("Another term suggestion is running", "busy")
        topic = request.get("topic")
        existing = request.get("existing", [])
        count = request.get("count", 40)
        if not isinstance(topic, str) or not topic.strip():
            raise ValueError("Describe the topic or domain for term suggestions")
        if not isinstance(existing, list) or not all(isinstance(t, str) for t in existing):
            raise ValueError("existing must be a list of terms")
        if type(count) is not int or not 1 <= count <= 100:
            raise ValueError("count must be between 1 and 100")
        self.suggesting = True
        try:
            if self.preparing:
                await asyncio.gather(self.preparing, return_exceptions=True)
            timeout = max(self.config.value("correction", "timeout_seconds"), 45) + 10
            terms = await asyncio.wait_for(
                suggest_terms(self.config, topic, existing=existing, count=count), timeout
            )
        finally:
            self.suggesting = False
        return {"status": "ok", "protocol": PROTOCOL, "terms": terms}

    async def command(self, request):
        name = request["command"]
        if name == "status":
            return self.snapshot()
        if name == "health":
            return await self.health()
        if name == "correct":
            # Outside the lock: a dictation started meanwhile is never delayed.
            return await self.correct(request)
        if name == "suggest":
            return await self.suggest(request)
        # Status and cancellation of startup remain responsive during preparation.
        if name == "shutdown":
            self.shutdown.set()
            return self.snapshot()
        async with self.lock:
            if self.training:
                raise CommandError(
                    "Vocabulary training owns the daemon; close the trainer first", "busy"
                )
            if self.state in {"starting", "switching"}:
                raise CommandError("Backend is not ready", "busy")
            running = self.running()
            if name == "toggle":
                if self.state in {"flushing", "correcting", "draining"}:
                    return self.snapshot()
                name = "stop" if running else "start"
            if name == "start":
                if self.state in {"connecting", "recording"}:
                    return self.snapshot()
                if running:
                    raise CommandError("Previous recording is still finishing", "busy")
                if self.state == "error":
                    raise CommandError(
                        "Select a backend again to recover from the backend error", "backend"
                    )
                names = request.get("with", [])
                term_lists = request.get("terms", [])
                correction = request.get("correction")
                if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
                    raise ValueError("with must be a list of instruction names")
                if not isinstance(term_lists, list) or not all(
                    isinstance(n, str) for n in term_lists
                ):
                    raise ValueError("terms must be a list of term list names")
                if correction is not None and type(correction) is not bool:
                    raise ValueError("correction must be true or false")
                # Recordings keep the configuration they started with.
                self.recording, chosen = self.config.choose(names, correction)
                given = choices(names)
                selected = selected_terms(term_lists, chosen, given)
                if selected:
                    vocab = await asyncio.to_thread(load_vocabulary, path_for(self.path))
                    vocab.resolve(selected)
                self.error = None
                # A service started before the compositor finds its display here,
                # and an overlay whose socket appeared or changed may start again.
                await wayland.refresh()
                display = wayland.identity()
                if self.indicator and display is not None and display != self.display_seen:
                    self.indicator.failed = False
                self.display_seen = display
                self.stop_capture = asyncio.Event()
                self.recording_id = uuid.uuid4().hex
                # Capture applies to dictations that start while it is armed.
                self.captured_by = self.capture
                self.set_state("connecting")
                # The overlay names what was chosen, without slot values.
                names = list(given)
                self.active = asyncio.create_task(
                    self._record(
                        chosen=chosen,
                        names=names,
                        given=given,
                        term_lists=selected,
                        capture=self.capture,
                    )
                )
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
                            if self.reported != self.recording_id:
                                # Cancelled before it ran, so it published nothing.
                                self.report(
                                    self.recording_id,
                                    self.recording,
                                    {},
                                    None,
                                    {},
                                    self.captured_by,
                                )
                            self.notifications.show("Cancelled")
                            # The recording never ran, so close the overlay it started.
                            if self.indicator:
                                self.indicator.show("hidden")
                            self.set_state("idle")
                    elif self.state == "recording":
                        self.set_state("flushing")
            elif name in {"backend", "configure"}:
                if running:
                    raise CommandError("Stop the recording before changing configuration", "busy")
                if self.correcting:
                    raise CommandError(
                        "A text correction is running; change configuration once it finishes",
                        "busy",
                    )
                if self.suggesting:
                    raise CommandError(
                        "A term suggestion is running; change configuration once it finishes",
                        "busy",
                    )
                self.check_path(request)
                config = load(self.path)
                if name == "backend":
                    config.backend = request["backend"]
                elif "config" in request:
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
                    return {"status": "error", "code": "failed", "message": last["error"]}
                return result
            if name == "start" and result["state"] == "recording" and result["recording_id"] == rid:
                return result
            if result["state"] in {"idle", "error"} or result["recording_id"] != rid:
                return result
            if asyncio.get_running_loop().time() >= deadline:
                return {
                    "status": "timeout",
                    "code": "timeout",
                    "message": "Stopped waiting; the recording may still be active",
                }
            await asyncio.sleep(0.02)

    async def subscribe(self, reader, writer, request):
        """Stream events until the client disconnects. The client may arm and disarm
        capture on the same connection; its capture ends with it."""
        subscriber = Subscriber()
        if request.get("capture"):
            self.arm(subscriber)
        self.subscribers.add(subscriber)
        pump = incoming = None
        try:
            writer.write(line({**self.snapshot(), "event": "subscribed"}))
            await asyncio.wait_for(writer.drain(), Subscriber.WRITE_SECONDS)
            pump = subscriber.pumping = asyncio.create_task(subscriber.pump(writer))
            incoming = asyncio.create_task(reader.readline())
            while True:
                done, _ = await asyncio.wait([pump, incoming], return_when=asyncio.FIRST_COMPLETED)
                if pump in done:
                    return
                try:
                    message = incoming.result()
                except (OSError, ValueError):
                    return
                if not message:
                    return
                try:
                    message = json.loads(message)
                    name = message.get("command") if isinstance(message, dict) else None
                    if name == "capture":
                        self.arm(subscriber)
                        subscriber.push({"event": "capture", "armed": True})
                    elif name == "release":
                        self.disarm(subscriber)
                        subscriber.push({"event": "capture", "armed": False})
                    else:
                        raise ValueError("Subscriptions take capture and release")
                except CommandError as error:
                    subscriber.push({"event": "error", "code": error.code, "message": str(error)})
                except ValueError as error:
                    subscriber.push({"event": "error", "code": "invalid", "message": str(error)})
                incoming = asyncio.create_task(reader.readline())
        except (OSError, TimeoutError):
            return
        finally:
            self.subscribers.discard(subscriber)
            self.disarm(subscriber)
            if subscriber.closed == "dropped" or writer.transport.get_write_buffer_size():
                # Unsent events would otherwise keep the connection, and shutdown, waiting.
                writer.transport.abort()
            for task in (pump, incoming):
                if task:
                    task.cancel()
            await asyncio.gather(*(t for t in (pump, incoming) if t), return_exceptions=True)

    async def client(self, reader, writer):
        task = asyncio.current_task()
        self.clients.add(task)
        try:
            try:
                request = json.loads(await asyncio.wait_for(reader.readline(), 5))
                if not isinstance(request, dict):
                    raise ValueError("Request must be an object")
                if request.get("protocol", PROTOCOL) != PROTOCOL:
                    raise CommandError(
                        f"This daemon speaks control protocol {PROTOCOL}, the client "
                        f"{request['protocol']}; use one Voxmasq version",
                        "protocol",
                    )
                timeout = request.get("timeout", 30)
                if type(timeout) not in {int, float} or not 0 < timeout <= 3600:
                    raise ValueError("timeout must be between 0 and 3600 seconds")
                if request.get("command") == "training":
                    from .training import serve

                    await serve(self, reader, writer, request)
                    return
                if request.get("command") == "subscribe":
                    await self.subscribe(reader, writer, request)
                    return
                if request.get("command") == "suggest":
                    work = asyncio.create_task(self.command(request))
                    gone = asyncio.create_task(reader.read(1))
                    try:
                        done, _ = await asyncio.wait(
                            [work, gone], return_when=asyncio.FIRST_COMPLETED
                        )
                        if gone in done and not work.done():
                            work.cancel()
                            with contextlib.suppress(asyncio.CancelledError):
                                await work
                            return
                        response = work.result()
                    finally:
                        for pending in (work, gone):
                            if not pending.done():
                                pending.cancel()
                        await asyncio.gather(work, gone, return_exceptions=True)
                else:
                    response = await self.command(request)
                if request.get("wait") and request["command"] in {"start", "stop", "cancel"}:
                    response = await self.wait_for_command(request, response)
            except CommandError as error:
                response = {"status": "error", "code": error.code, "message": str(error)}
            except TimeoutError as error:
                response = {"status": "error", "code": "timeout", "message": str(error)}
            except (ValueError, KeyError, TypeError) as error:
                response = {"status": "error", "code": "invalid", "message": str(error)}
            except (OSError, RuntimeError) as error:
                response = {"status": "error", "code": "failed", "message": str(error)}
            response.setdefault("protocol", PROTOCOL)
            writer.write(line(response))
            await asyncio.wait_for(writer.drain(), Subscriber.WRITE_SECONDS)
        except (OSError, ConnectionError, TimeoutError):
            pass
        finally:
            self.clients.discard(task)
            if writer.transport.get_write_buffer_size():
                # A client that stopped reading never takes the rest.
                writer.transport.abort()
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def run(self):
        with instance_lock():
            path = socket_path()
            path.unlink(missing_ok=True)
            # The runtime directory is private already; the socket is too, from its start.
            previous = os.umask(0o177)
            try:
                server = await asyncio.start_unix_server(
                    self.client, path=str(path), limit=REQUEST_LIMIT
                )
            finally:
                os.umask(previous)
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
                asyncio.create_task(
                    self.watch(
                        terms_dir(self.path),
                        ".txt",
                        "term lists",
                        self.terms_changed,
                        "Vocabulary not loaded",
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
                        print(f"Voxmasq: {self.error}", file=sys.stderr, flush=True)
                        self.set_state("error")
                while not self.shutdown.is_set():
                    await self.evict_idle_backend()
                    # A local model finishes loading during a recording, between states.
                    self.check_backend()
                    process = getattr(self.backend, "process", None)
                    if self.state == "idle" and process and process.returncode is not None:
                        self.error = "Local worker exited; select the backend again to reload"
                        print(f"Voxmasq: {self.error}", file=sys.stderr, flush=True)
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
                for subscriber in list(self.subscribers):
                    subscriber.close("shutdown", "The daemon is shutting down")
                if self.clients:
                    # Subscribers get their closing event; then every client is cancelled.
                    await asyncio.wait(list(self.clients), timeout=0.5)
                for client in list(self.clients):
                    client.cancel()
                await asyncio.gather(*self.clients, return_exceptions=True)
                await server.wait_closed()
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
