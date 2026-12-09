import asyncio
import contextlib
import json
import tempfile

from . import wayland
from .locations import tool
from .process import host_environment, terminate


def literal_text(text: str) -> str:
    # Dictation is text. Newlines/tabs must not become Enter/Tab keystrokes.
    return text.replace("\r", " ").replace("\n", " ").replace("\t", " ").replace("<", "\\<")


def suffix_patch(previous, current):
    common = 0
    for old, new in zip(previous, current):
        if old != new:
            break
        common += 1
    count = len(previous) - common
    full, remainder = divmod(count, 100)
    controls = "<backspace:100>" * full
    if remainder:
        controls += f"<backspace:{remainder}>"
    return controls + literal_text(current[common:])


class Session:
    """One owner connection, one RPC at a time, independently received events."""

    async def connect(self, path):
        try:
            self.reader, self.writer = await asyncio.open_unix_connection(
                str(path), limit=4 * 1024 * 1024
            )
        except OSError as error:
            raise RuntimeError(
                "Keymasq session is unavailable; start your session or use stdout output"
            ) from error
        self.replies = asyncio.Queue()
        self.finished = asyncio.Queue()
        self.lock = asyncio.Lock()
        self.failure = None
        self.receiver = asyncio.create_task(self._receive())
        return self

    async def _receive(self):
        try:
            while line := await self.reader.readline():
                event = json.loads(line)
                if event.get("event") == "macro_playback_finished":
                    self.finished.put_nowait(event)
                elif "event" not in event:
                    self.replies.put_nowait(event)
            raise ConnectionError("Keymasq disconnected; playback outcome may be unknown")
        except (OSError, ValueError, ConnectionError) as exc:
            self.failure = exc
            self.replies.put_nowait(exc)
            self.finished.put_nowait(exc)

    async def request(self, payload):
        async with self.lock:
            if self.failure:
                raise self.failure
            self.writer.write((json.dumps(payload) + "\n").encode())
            await self.writer.drain()
            try:
                reply = await asyncio.wait_for(self.replies.get(), 5)
            except TimeoutError:
                await self.close()
                raise RuntimeError(
                    "Keymasq acknowledgement timed out; not replaying text"
                ) from None
            if isinstance(reply, Exception):
                raise reply
            if reply.get("status") != "ok":
                raise RuntimeError(reply.get("message", "Keymasq request failed"))
            return reply

    async def completion(self, playback_id):
        if self.failure:
            raise self.failure
        # Events can arrive before their acceptance response. The queue preserves them.
        event = await self.finished.get()
        if isinstance(event, Exception):
            raise event
        if event.get("playback_id") != playback_id:
            raise RuntimeError("Unexpected playback ID on the voice connection")
        if event.get("state") != "completed":
            raise RuntimeError(event.get("message", "Playback did not complete"))
        return event

    async def close(self):
        self.writer.close()
        with contextlib.suppress(OSError):
            await self.writer.wait_closed()
        self.receiver.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.receiver


class ClipboardError(RuntimeError):
    """wl-copy could not take the selection."""


async def _copy_selection(text, *extra):
    """Run wl-copy for one selection; raise ClipboardError if it cannot take it."""
    # wl-copy exits once it owns the selection and leaves a background server
    # that keeps any inherited output pipe open, so it gets none: its errors
    # go to a file instead.
    with tempfile.TemporaryFile() as errors:
        env = host_environment()
        try:
            process = await asyncio.create_subprocess_exec(
                tool("wl-copy"),
                *extra,
                "--type",
                "text/plain;charset=utf-8",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=errors,
                env=env,
            )
        except FileNotFoundError as error:
            raise ClipboardError("Clipboard copy failed: wl-copy is not installed") from error
        except OSError as error:
            raise ClipboardError(f"Clipboard copy failed: {error}") from error
        try:
            process.stdin.write(text.encode())
            await process.stdin.drain()
            process.stdin.close()
            code = await asyncio.wait_for(process.wait(), 5)
        except TimeoutError as error:
            raise ClipboardError("Clipboard copy failed: wl-copy timed out") from error
        except OSError as error:
            raise ClipboardError(f"Clipboard copy failed: {error}") from error
        finally:
            await terminate(process)
        if code:
            errors.seek(0)
            said = errors.read(2048).decode(errors="replace").strip().splitlines()
            reason = wayland.problem(env.get("WAYLAND_DISPLAY"), env)
            if reason is None:
                reason = said[-1] if said else f"wl-copy exited with status {code}"
            raise ClipboardError(f"Clipboard copy failed: {reason}")


async def copy(text):
    """Put text on the Wayland clipboard and, when supported, primary selection."""
    await _copy_selection(text)
    with contextlib.suppress(ClipboardError):
        await _copy_selection(text, "--primary")


def key_timing(config, instructions):
    """How long Keymasq holds each key and waits after it: [keymasq]'s, or the last
    instruction's that sets them, for applications that miss quick presses."""
    down, pause = config.down_ms, config.pause_ms
    for instruction in instructions:
        down = instruction.get("down_ms", down)
        pause = instruction.get("pause_ms", pause)
    return down, pause


def plan(config, text, instructions=()):
    """What delivering the final text with these instructions does, without doing it:
    the text as delivered, whether it is copied, and the Keymasq macro, if any."""
    instructions = list(instructions)
    if config.output != "keymasq":
        return {"output": "stdout", "text": text, "insert": None, "copy": False, "macro": None}
    insert = config.insert
    paste_shortcut = config.paste_shortcut
    settle = config.paste_settle_ms
    # The last instruction that sets a value wins, as with the insert mode.
    for instruction in instructions:
        insert = instruction.get("insert", insert)
        paste_shortcut = instruction.get("paste_shortcut", paste_shortcut)
        settle = instruction.get("paste_settle_ms", settle)
    before = "".join(i.get("before", "") for i in instructions)
    after = "".join(i.get("after", "") for i in instructions)
    text = text.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    # Separate consecutive dictations, unless the controls already end this one.
    spacing = config.value("keymasq", "trailing_space") and insert != "clipboard"
    if text and spacing and not (before or after) and not text[-1].isspace():
        text += " "
    macro = None
    if insert != "clipboard" and (text or before or after):
        if not text:
            body = ""
        elif insert == "paste":
            body = f"<shortcut:{paste_shortcut}>"
            # Applications read pasted text asynchronously; let it land before Enter.
            if after and settle:
                body += f"<wait:{settle}>"
        else:
            body = literal_text(text)
        macro = before + body + after
    return {
        "output": "keymasq",
        "text": text,
        "insert": insert if text else None,
        "copy": bool(text),
        "macro": macro,
        "before": before,
        "after": after,
        "paste_shortcut": paste_shortcut if text and insert == "paste" else None,
        "timing": key_timing(config, instructions),
    }


def report(plan):
    """A plan without its text and macro, which holds the text when typed: how the text
    goes out, whether it is copied, and the controls around it."""
    if plan["output"] == "stdout":
        return {"output": "stdout", "mode": "stdout" if plan["text"] else "none"}
    mode = plan["insert"] or ("controls" if plan["macro"] else "none")
    # Clipboard-only delivery sends no controls.
    sends = plan["macro"] is not None
    return {
        "output": "keymasq",
        "mode": mode,
        "copy": plan["copy"],
        "keymasq": sends,
        "before": plan["before"] if sends else "",
        "after": plan["after"] if sends else "",
        "paste_shortcut": plan["paste_shortcut"],
    }


class Output:
    """Deliver one finished transcript: stdout, the clipboard, or clipboard plus Keymasq.

    Instructions add their configured Keymasq controls around the pasted or
    escaped text and can choose how it is inserted.
    """

    def __init__(self, config):
        self.config = config
        self.session = None
        self.chars = 0
        self.inserted = None
        self.copied = False
        # Why a delivery that still reached the application went differently.
        self.warning = None

    async def open(self):
        return self

    def describe(self, text, instructions=()):
        return report(plan(self.config, text, instructions))

    async def deliver(self, text, instructions=()):
        planned = plan(self.config, text, instructions)
        text = planned["text"]
        if planned["output"] == "stdout":
            if text:
                print(text, flush=True)
            self.chars = len(text)
            return
        macro = planned["macro"]
        uncopied = None
        if text:
            try:
                await copy(text)
            except ClipboardError as error:
                if macro is None:
                    raise RuntimeError(f"{error}. The dictation was not delivered") from error
                # Pasting needs the clipboard, typing does not: the text still arrives.
                uncopied = error
                macro = planned["before"] + literal_text(text) + planned["after"]
            self.chars = len(text)
            self.copied = uncopied is None
            self.inserted = "type" if uncopied else planned["insert"]
        if macro is None:
            return
        down, pause = planned["timing"]
        try:
            self.session = await Session().connect(self.config.keymasq_socket())
            response = await self.session.request(
                {
                    "command": "type_text",
                    "text": macro,
                    "track": True,
                    "ordered": True,
                    "cancel_on_disconnect": True,
                    "down_ms": down,
                    "pause_ms": pause,
                }
            )
            playback_id = response.get("playback_id")
            if not playback_id:
                raise RuntimeError(
                    "Keymasq must support tracked playback requests; see docs/keymasq.md"
                )
            await self.session.completion(playback_id)
        except Exception as error:
            if not text:
                raise
            if uncopied:
                raise RuntimeError(
                    f"The dictation was not delivered: {error}, and {uncopied}"
                ) from error
            raise RuntimeError(f"Transcript is on the clipboard, but {error}") from error
        if uncopied:
            done = "typed instead of pasted" if planned["insert"] == "paste" else "typed"
            self.warning = f"{uncopied}. The dictation was {done}, and is not on the clipboard"

    async def close(self):
        if self.session:
            # Ownership is connection-scoped. Closing also cancels a request
            # accepted by Keymasq whose acknowledgement we haven't received yet.
            await self.session.close()
            self.session = None


class LiveOutput:
    """Type text while recording, revising earlier words with Backspace patches.

    Instructions chosen at start, and those that always apply, play their `before`
    controls with the first typed text and their `after` controls once typing finishes."""

    def __init__(self, config, instructions=()):
        self.config = config
        instructions = list(instructions)
        self.down_ms, self.pause_ms = key_timing(config, instructions)
        self.before = "".join(i.get("before", "") for i in instructions)
        self.after = "".join(i.get("after", "") for i in instructions)
        # Whether any text was typed; a dictation that typed nothing plays no controls.
        self.started = False
        self.pending = ""
        self.wake = asyncio.Event()
        self.idle = asyncio.Event()
        self.idle.set()
        self.error = None
        self.session = None
        self.task = None
        self.chars = 0
        self.playback_id = None
        self.target = None
        self.committed = ""
        self.final = False
        self.last_char = ""

    def describe(self, text=None, instructions=()):
        if self.config.output != "keymasq":
            return {"output": "stdout", "mode": "stdout", "live": True}
        return {
            "output": "keymasq",
            "mode": "type",
            "live": True,
            "copy": False,
            "keymasq": True,
            "before": self.before,
            "after": self.after,
            "paste_shortcut": None,
        }

    async def open(self):
        if self.config.output == "keymasq":
            self.session = await Session().connect(self.config.keymasq_socket())
        self.task = asyncio.create_task(self._run())
        return self

    def append(self, text):
        if self.error:
            raise self.error
        if not text:
            return
        if len(self.pending) + len(text) > 16384:
            raise RuntimeError("Typing is too far behind; stopped with pending text discarded")
        self.pending += text
        self.last_char = text[-1]
        self.idle.clear()
        self.wake.set()

    def replace(self, text, *, final=False):
        if self.error:
            raise self.error
        if len(text) > 16384:
            raise RuntimeError("Transcript exceeded the text buffer limit")
        # Diff the characters actually typed, before escaping macro syntax.
        if self.config.output == "keymasq":
            text = text.replace("\r", " ").replace("\n", " ").replace("\t", " ")
        self.target = text
        self.final = final
        self.idle.clear()
        self.wake.set()

    def finish_dictation(self):
        if self.error:
            raise self.error
        if self.config.output != "keymasq" or not self.config.value("keymasq", "trailing_space"):
            return
        # As with delivered text, controls already end the dictation.
        if self.before or self.after:
            return
        tail = self.target[-1:] if self.target is not None else self.last_char
        if tail and not tail.isspace():
            if self.target is not None:
                self.target += " "
                self.final = True
            else:
                self.pending += " "
                self.last_char = " "
            # Reserve one extra character beyond the transcript buffer for separation.
            self.idle.clear()
            self.wake.set()

    async def _run(self):
        try:
            while True:
                await self.wake.wait()
                self.wake.clear()
                text, self.pending = self.pending, ""
                target = self.target
                if target is not None:
                    if not self.session and not self.final:
                        # Pipes and logs cannot erase earlier bytes. Emit the final version once.
                        self.idle.set()
                        continue
                    text = suffix_patch(self.committed, target) if self.session else target
                    if target == self.committed:
                        self.idle.set()
                        continue
                if self.session:
                    body = text if target is not None else literal_text(text)
                    if not self.started and self.before:
                        # Backspace patches count typed text only, never these controls.
                        body = self.before + body
                    self.started = True
                    await self._play(body, True if target is not None else self.config.ordered)
                else:
                    print(text, end="", flush=True)
                if target is not None:
                    self.committed = target
                    self.chars = len(target)
                else:
                    self.chars += len(text)
                if not self.pending and self.target == target:
                    self.idle.set()
        except Exception as exc:
            self.error = exc
            self.idle.set()

    async def _play(self, text, ordered):
        response = await self.session.request(
            {
                "command": "type_text",
                "text": text,
                "track": True,
                "ordered": ordered,
                "cancel_on_disconnect": True,
                "down_ms": self.down_ms,
                "pause_ms": self.pause_ms,
            }
        )
        self.playback_id = response.get("playback_id")
        if not self.playback_id:
            raise RuntimeError(
                "Keymasq must support tracked playback requests; see docs/keymasq.md"
            )
        await self.session.completion(self.playback_id)
        self.playback_id = None

    async def drain(self):
        await self.idle.wait()
        if self.error:
            raise self.error

    async def play_after(self):
        """Play the chosen `after` controls once all text is typed."""
        await self.drain()
        if self.session and self.after and self.started:
            await self._play(self.after, True)

    async def close(self):
        self.pending = ""
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
        if self.session:
            # Ownership is connection-scoped. Closing also cancels a request
            # accepted by Keymasq whose acknowledgement we haven't received yet.
            await self.session.close()


class CaptureOutput(Output):
    """Final delivery for a captured dictation: what would happen is planned, and
    nothing is printed, copied, or sent to Keymasq."""

    def __init__(self, config):
        super().__init__(config)
        self.planned = None

    async def deliver(self, text, instructions=()):
        self.planned = plan(self.config, text, instructions)
        self.chars = len(self.planned["text"])
        self.inserted = self.planned["insert"]


class CaptureLive(LiveOutput):
    """Live typing for a captured dictation: the text is kept in memory, bounded like
    live typing, and nothing is printed or typed."""

    def __init__(self, config, instructions=()):
        super().__init__(config, instructions)
        self.text = ""

    async def open(self):
        return self

    def append(self, text):
        if len(self.text) + len(text) > 16384:
            raise RuntimeError("Transcript exceeded the text buffer limit")
        self.text += text
        self.chars = len(self.text)

    def replace(self, text, *, final=False):
        if len(text) > 16384:
            raise RuntimeError("Transcript exceeded the text buffer limit")
        self.text = text
        self.chars = len(text)

    def finish_dictation(self):
        pass

    async def drain(self):
        pass

    async def play_after(self):
        pass

    async def close(self):
        pass
