"""Streaming transcription through Vercel AI Gateway's experimental WebSocket envelope."""

import asyncio
import contextlib
import json
import logging
import re
import sys
import urllib.parse
import urllib.request

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from . import Transcript
from .gemini import MAX_TERMS
from .websocket import WebSocketBackend

URL = "wss://ai-gateway.vercel.sh/v4/ai/transcription-model"
CATALOG = "https://ai-gateway.vercel.sh/v1/models"
STREAMING_TAG = "websocket-transcription"
# The sample rate a streaming model needs, where it accepts only one, as checked
# live; the catalog does not say. Picking one of these sets `sample_rate`.
RATES = {
    "openai/gpt-realtime-whisper": 24000,
    "spacexai/grok-stt": 16000,
    "google/gemini-3.5-transcribe-live": 16000,
    "google/gemini-transcribe-live-1": 16000,
}
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._:-]*")
# The envelope allows 64 KiB frames, but MAI failed on a 64,000-byte one.
# Capture chunks are at most 7,680 bytes, so only oversized sends are split.
FRAME_BYTES = 8192
# websockets logs request headers at DEBUG, and these carry the key twice.
# A fixed level keeps this connection's handshake out of debug logs.
LOG = logging.getLogger("voxmasq.vercel.websocket")
LOG.setLevel(logging.INFO)
# Sockets closing in the background, kept so their tasks are not collected early.
CLOSING = set()
# Error types are a fixed enum; their messages are never shown.
ERRORS = {
    "authentication_error": "rejected the API key; check AI_GATEWAY_API_KEY or run "
    "`voxmasq backend configure vercel-api`",
    "forbidden": "denied access; check that the key's team can use AI Gateway",
    "model_not_found": "does not know model {model}",
    "rate_limit_exceeded": "rate limit or credit limit exceeded; try again later",
    "failed_dependency": "could not reach the model provider; try again or choose another model",
    "internal_server_error": "failed internally; try again later",
}


def transcription_models():
    """The transcription models in the public catalog, as its entries."""
    with urllib.request.urlopen(CATALOG, timeout=15) as response:
        models = json.load(response)["data"]
    return [m for m in models if isinstance(m, dict) and m.get("type") == "transcription"]


def catalog():
    """Transcription model IDs in the public catalog, mapped to whether they stream."""
    return {m["id"]: STREAMING_TAG in (m.get("tags") or []) for m in transcription_models()}


def streaming_models():
    """The streaming models in the public catalog, by ID, each a dict of `id`, `name`,
    the catalog's display name, and `creator`, the part of the ID before the slash.

    Only these neutral facts are kept: the catalog's descriptions also rank models."""
    found = {}
    for m in transcription_models():
        model = m.get("id")
        if not isinstance(model, str) or not MODEL.fullmatch(model):
            continue
        if STREAMING_TAG not in (m.get("tags") or []):
            continue
        name = m.get("name") if isinstance(m.get("name"), str) and m["name"].strip() else model
        found[model] = {"id": model, "name": name.strip(), "creator": model.split("/")[0]}
    return dict(sorted(found.items()))


def google(model):
    """Whether the gateway serves the model over Google's Live API, which takes the
    `google` provider options: custom vocabulary, Smart transcription, and one turn."""
    return model.startswith("google/")


async def drop(ws):
    """Close a socket, for a session that is over either way."""
    with contextlib.suppress(Exception):
        await ws.close()


def dropped(task, ws):
    CLOSING.discard(task)
    # A close cancelled as the event loop ends, as when a one-shot command exits,
    # aborts the connection rather than leaving the socket open.
    if task.cancelled():
        ws.transport.abort()


def join(prefix, text):
    """Append text, adding a space when neither side brings one."""
    if prefix and text and not prefix[-1].isspace() and not text[0].isspace():
        return f"{prefix} {text}"
    return prefix + text


class Backend(WebSocketBackend):
    name = "vercel-api"
    label = "Vercel AI Gateway"

    def __init__(self, options):
        super().__init__(options)
        self.vocabulary = []
        self.warned = set()

    def validate(self):
        super().validate()
        if not MODEL.fullmatch(self.options["model"]):
            raise ValueError("Vercel model must look like creator/model")

    async def check(self):
        """Look the model up in the public catalog; no session is opened and nothing bills."""
        model = self.options["model"]
        try:
            models = await asyncio.to_thread(catalog)
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            raise RuntimeError("Could not read the Vercel AI Gateway model catalog") from None
        if not models.get(model):
            reason = "is batch-only" if model in models else "is not a transcription model"
            streaming = ", ".join(sorted(m for m, live in models.items() if live))
            raise ValueError(f"Vercel model {model} {reason}; streaming models: {streaming}")

    async def _connect(self):
        key, model = self.key(), self.options["model"]
        try:
            return await connect(
                f"{URL}?ai-model-id={urllib.parse.quote(model, safe='')}",
                # The SDK's required path carries the key as a subprotocol; it
                # also sends the headers, so both are sent here.
                subprotocols=["ai-gateway-transcription.v1", f"ai-gateway-auth.{key}"],
                additional_headers={
                    "Authorization": f"Bearer {key}",
                    "ai-gateway-protocol-version": "0.0.1",
                    "ai-gateway-auth-method": "api-key",
                    "ai-transcription-model-specification-version": "4",
                    "ai-model-id": model,
                },
                compression=None,
                max_size=2**22,
                open_timeout=30,
                logger=LOG,
                # The gateway answers the close handshake but leaves the TCP
                # connection open, so a close ends by dropping it after this.
                close_timeout=0.2,
            )
        except InvalidStatus as error:
            # Only the error type is used; the response may echo request details.
            try:
                kind = json.loads(error.response.body)["error"]["type"]
            except (TypeError, ValueError, KeyError):
                kind = None
            if kind == "invalid_request_error":
                # Rejected at upgrade, before any audio format is known.
                self.rejection = f"{self.label} cannot stream {model}; choose a streaming model"
            else:
                self.rejection = self._message(kind)
            raise

    def _message(self, kind):
        if not isinstance(kind, str):
            return None
        if kind in ERRORS:
            return f"{self.label} {ERRORS[kind].format(model=self.options['model'])}"
        if kind == "invalid_request_error":
            return f"{self.label} rejected the request; check the model and sample_rate"
        return None

    async def begin(self, emit, terms=()):
        # Only Google's models take hints through the gateway, as custom vocabulary
        # that biases recognition without forcing the terms. MAI's streaming session
        # refuses phrase lists.
        hints = []
        if google(self.options["model"]):
            hints = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
            if len(hints) > MAX_TERMS:
                self._warn(
                    f"{self.label} sends the first {MAX_TERMS} of {len(hints)} vocabulary hints"
                )
        self.vocabulary = hints[:MAX_TERMS]
        self.rejection = None
        try:
            await super().begin(emit)
        except RuntimeError:
            if self.rejection:
                raise RuntimeError(self.rejection) from None
            raise

    def _warn(self, message):
        if message not in self.warned:
            self.warned.add(message)
            print(f"Voxmasq: {message}", file=sys.stderr, flush=True)

    def _provider_options(self):
        """The options the gateway hands the model's provider, if it takes any."""
        if not google(self.options["model"]):
            return None
        # Voxmasq marks the speech itself, so the whole recording is one turn that
        # ends at stop, rather than segments Google's detection ends at pauses.
        options = {"streaming": {"automaticActivityDetection": {"disabled": True}}}
        if self.vocabulary:
            options["customVocabulary"] = self.vocabulary
        if self.options.get("mode") == "smart":
            options["mode"] = "SMART"
        return {"google": options}

    async def _handshake(self):
        self.committed = self.deltas = self.partial = ""
        self.warnings = []
        start = {
            "type": "transcription-stream.start",
            "inputAudioFormat": {"type": "audio/pcm", "rate": self.options["sample_rate"]},
            "includeRawChunks": False,
        }
        if provider := self._provider_options():
            start["providerOptions"] = provider
        # The gateway closes sessions without a first message within 30 seconds.
        await self.ws.send(json.dumps(start))

    def _failed(self, event):
        error = event.get("error")
        kind = error.get("type") if isinstance(error, dict) else None
        return self._message(kind) or super()._failed(event)

    def _text(self, event, key):
        value = event.get(key)
        if not isinstance(value, str):
            raise RuntimeError(f"Invalid {self.label} transcript")
        return value

    def _handle(self, event, emit):
        kind = event.get("type")
        before = self._draft()
        if kind == "stream-start":
            warnings = event.get("warnings")
            if isinstance(warnings, list):
                self.warnings = [
                    f"{w.get('type')}: {w.get('feature') or w.get('setting') or w.get('message')}"
                    for w in warnings
                    if isinstance(w, dict)
                ]
            return False
        if kind == "transcript-delta":
            delta = self._text(event, "delta")
            self.deltas += delta
            # Partial text is the provisional tail after the latest delta; the
            # confirmed part moves into the delta without changing the draft.
            self.partial = self.partial[len(delta) :] if self.partial.startswith(delta) else ""
        elif kind == "transcript-partial":
            self.partial = self._text(event, "text")
        elif kind == "transcript-final":
            # A final segment replaces its deltas and partial text.
            self.committed = join(self.committed, self._text(event, "text"))
            self.deltas = self.partial = ""
        elif kind == "finish":
            if not self.finishing:
                raise RuntimeError(f"{self.label} ended before recording stopped")
            # The provider's final text is authoritative, like other final snapshots.
            emit(Transcript(self._checked(self._text(event, "text").lstrip()), final=True))
            return True
        else:
            return False
        draft = self._checked(self._draft())
        if draft != before:
            emit(Transcript(draft))
        return False

    def _draft(self):
        # Some models start deltas with a space their final text lacks; a
        # leading space would make live typing retype the whole draft.
        return join(self.committed, self.deltas + self.partial).lstrip()

    def _checked(self, text):
        if len(text) > 16384:
            raise RuntimeError(f"{self.label} transcript exceeded the text buffer limit")
        return text

    async def _send_audio(self, audio):
        for start in range(0, len(audio), FRAME_BYTES):
            await self.ws.send(audio[start : start + FRAME_BYTES])

    async def _end_audio(self):
        await self.ws.send(json.dumps({"type": "transcription-stream.audio-done"}))

    async def cancel(self):
        # The gateway holds the TCP connection open after the close handshake, so
        # the socket closes in the background rather than holding the final
        # transcript, or the next recording, for close_timeout.
        ws, self.ws = self.ws, None
        try:
            await super().cancel()
        finally:
            if ws:
                task = asyncio.create_task(drop(ws))
                CLOSING.add(task)
                task.add_done_callback(lambda task: dropped(task, ws))

    async def finish(self):
        metrics = await super().finish()
        if self.warnings:
            metrics["provider_warnings"] = self.warnings
        return metrics
