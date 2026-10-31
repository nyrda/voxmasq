"""GPT Live Transcribe through OpenAI's Realtime transcription sessions."""

import asyncio
import base64
import json
import logging
import sys

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from . import Transcript
from .websocket import WebSocketBackend

URL = "wss://api.openai.com/v1/realtime?intent=transcription"
MODEL = "gpt-live-transcribe"
RATE = 24000
# OpenAI rejects the whole session update for a keyword with any of these.
FORBIDDEN = frozenset("<>\r\n")
KEYWORDS = "session.audio.input.transcription.keywords"
# The Realtime API rejects commits of under 100 ms, which hold no speech anyway.
MIN_AUDIO_BYTES = RATE * 2 // 10
# websockets logs request headers at DEBUG, and they carry the key.
LOG = logging.getLogger("voxmasq.openai.websocket")
LOG.setLevel(logging.INFO)
CONFIGURE = "check OPENAI_API_KEY or run `voxmasq backend configure openai-api`"
QUOTA = "quota or spend limit reached; check the organization's credits and limits"
# Only error codes and HTTP statuses are used; provider messages are never shown.
ERRORS = {
    "invalid_api_key": f"rejected the API key; {CONFIGURE}",
    "insufficient_quota": QUOTA,
    "credit_balance_exhausted": QUOTA,
    "organization_spend_limit_exceeded": QUOTA,
    "project_spend_limit_exceeded": QUOTA,
    "organization_usage_limit_exceeded": QUOTA,
    "rate_limit_exceeded": "rate limit reached; try again later",
    "slow_down": "rate limit reached; try again later",
    "model_not_found": f"denied access to {MODEL}; check the key's project",
    "server_is_overloaded": "is overloaded; try again later",
}
STATUSES = {
    401: f"rejected the API key; {CONFIGURE}",
    403: f"denied access to {MODEL}; check the key's project",
    429: "rate, quota, or spend limit reached; check the organization's credits and limits",
}


class Backend(WebSocketBackend):
    name = "openai-api"
    label = "OpenAI"

    def __init__(self, options):
        super().__init__(options)
        self.keywords = []
        self.warned = set()

    async def begin(self, emit, terms=()):
        # Keywords guide recognition without being required in the output.
        hints = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
        if skipped := [h for h in hints if FORBIDDEN & set(h)]:
            self._warn("OpenAI skips vocabulary hints with < or >: " + ", ".join(skipped))
        self.keywords = [h for h in hints if not FORBIDDEN & set(h)]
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

    def _message(self, error):
        if not isinstance(error, dict):
            return None
        # Quota errors may carry a specific code or only the broader type.
        for kind in (error.get("code"), error.get("type")):
            if isinstance(kind, str) and kind in ERRORS:
                return f"{self.label} {ERRORS[kind]}"
        if error.get("param") == KEYWORDS:
            return f"{self.label} rejected the vocabulary hints; check vocabulary.toml"
        return None

    async def _connect(self):
        try:
            return await connect(
                URL,
                additional_headers={"Authorization": f"Bearer {self.key()}"},
                compression=None,
                max_size=2**22,
                open_timeout=30,
                logger=LOG,
                # OpenAI takes about two seconds to finish the closing handshake,
                # which would hold every finish after the final transcript.
                close_timeout=0.2,
            )
        except InvalidStatus as error:
            if reason := STATUSES.get(error.response.status_code):
                self.rejection = f"{self.label} {reason}"
            raise

    async def _handshake(self):
        self.deltas = ""
        self.sent = 0
        await self._expect("session.created")
        transcription = {"model": MODEL}
        if self.keywords:
            transcription["keywords"] = self.keywords
        await self.ws.send(
            json.dumps(
                {
                    "type": "session.update",
                    "session": {
                        "type": "transcription",
                        "audio": {
                            "input": {
                                "format": {"type": "audio/pcm", "rate": RATE},
                                "transcription": transcription,
                                # Voxmasq commits once at stop; the model streams deltas meanwhile.
                                "turn_detection": None,
                            }
                        },
                    },
                }
            )
        )
        # A rejected update, such as an unusable keyword, fails before recording continues.
        await self._expect("session.updated")

    async def _expect(self, kind):
        while True:
            event = json.loads(await asyncio.wait_for(self.ws.recv(), 30))
            if not isinstance(event, dict):
                raise RuntimeError(f"Invalid {self.label} event")
            if event.get("type") == "error":
                self.rejection = self._message(event.get("error"))
                raise RuntimeError(f"{self.label} rejected the session")
            if event.get("type") == kind:
                return

    def _failed(self, event):
        return self._message(event.get("error")) or super()._failed(event)

    def _handle(self, event, emit):
        kind = event.get("type")
        if kind == "conversation.item.input_audio_transcription.delta":
            delta = event.get("delta") or ""
            if not isinstance(delta, str):
                raise RuntimeError(f"Invalid {self.label} transcript")
            before = self._draft()
            self.deltas += delta
            if (draft := self._checked(self._draft())) != before:
                emit(Transcript(draft))
        elif kind == "conversation.item.input_audio_transcription.completed":
            if not self.finishing:
                raise RuntimeError(f"{self.label} ended before recording stopped")
            text = event.get("transcript")
            if not isinstance(text, str):
                raise RuntimeError(f"Invalid {self.label} transcript")
            # The completed transcript is authoritative and may revise the deltas.
            emit(Transcript(self._checked(text.strip()), final=True))
            return True
        elif kind == "conversation.item.input_audio_transcription.failed":
            raise RuntimeError(self._failed(event))
        return False

    def _draft(self):
        # A leading space would make live typing retype the whole draft.
        return self.deltas.lstrip()

    def _checked(self, text):
        if len(text) > 16384:
            raise RuntimeError(f"{self.label} transcript exceeded the text buffer limit")
        return text

    async def _send_audio(self, audio):
        self.sent += len(audio)
        await self.ws.send(
            json.dumps(
                {"type": "input_audio_buffer.append", "audio": base64.b64encode(audio).decode()}
            )
        )

    async def _end_audio(self):
        if self.sent < MIN_AUDIO_BYTES:
            # Committing an empty buffer is an error; there is nothing to transcribe.
            if not self.done.done():
                self.done.set_result(None)
            return
        await self.ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
