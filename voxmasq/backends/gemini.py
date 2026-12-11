"""Gemini Transcribe Live 1 through Google's Gemini Live API."""

import asyncio
import base64
import json
import logging
import sys

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from . import Transcript
from .websocket import WebSocketBackend

URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)
MODEL = "gemini-transcribe-live-1"
RATE = 16000
# The Live API refuses the whole session for a longer custom vocabulary.
MAX_TERMS = 1000
# A final transcript this much shorter than the draft, by this many characters at
# least, lost speech the draft heard, as Gemini can when a recording repeats itself.
# Shorter drops are the final's own formatting, such as "one hundred" as "100", or
# noise the draft heard as a word.
TRUNCATED = 0.6
DROPPED = 50
# Google sends the final transcript independently of the turn's other messages, so
# a turn that ended without one waits this long for it before keeping the draft.
LATE_FINAL_SECONDS = 1.0
# The handshake carries the key in a header, which websockets logs at DEBUG.
LOG = logging.getLogger("voxmasq.gemini.websocket")
LOG.setLevel(logging.INFO)
CONFIGURE = "check GEMINI_API_KEY or run `voxmasq backend configure gemini-api`"
LIMIT = "quota, rate, or spend limit reached; check the project's billing and spend cap"
# Google closes the socket with a reason for a refused session. Only these markers
# are matched; the provider's text is never shown, as it may carry request details.
REASONS = (
    ("api key not valid", f"rejected the API key; {CONFIGURE}"),
    ("api_key_invalid", f"rejected the API key; {CONFIGURE}"),
    ("api key expired", f"rejected the API key; {CONFIGURE}"),
    ("custom_vocabulary", "rejected the vocabulary hints; check vocabulary.toml"),
    ("resource_exhausted", LIMIT),
    ("quota", LIMIT),
    ("spend", LIMIT),
    ("billing", LIMIT),
    ("rate limit", LIMIT),
    ("location is not supported", "is not available in your region"),
    ("permission_denied", f"denied access to {MODEL}; check the key's project"),
    ("is not found", f"denied access to {MODEL}; check the key's project"),
    ("not supported for bidigeneratecontent", f"denied access to {MODEL}"),
)


class Backend(WebSocketBackend):
    name = "gemini-api"
    label = "Gemini"
    # Google confirms an accepted session with setupComplete and refuses a key
    # before it, so the handshake itself checks the key.
    key_settle_seconds = 0.5

    def __init__(self, options):
        super().__init__(options)
        self.vocabulary = []
        self.warned = set()
        # Smart transcription: Google removes fillers and false starts, applies spoken
        # self-corrections and edits, and formats the final transcript.
        self.smart = options.get("mode") == "smart"

    async def begin(self, emit, terms=()):
        # Custom vocabulary biases recognition without forcing the terms.
        hints = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
        if len(hints) > MAX_TERMS:
            self._warn(f"Gemini uses the first {MAX_TERMS} of {len(hints)} vocabulary hints")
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

    def _reason(self, reason):
        """What a close frame's reason says went wrong, in Voxmasq's words."""
        reason = (reason or "").lower()
        for marker, message in REASONS:
            if marker in reason:
                return f"{self.label} {message}"
        return None

    async def _connect(self):
        return await connect(
            URL,
            additional_headers={"x-goog-api-key": self.key()},
            compression=None,
            max_size=2**22,
            open_timeout=30,
            logger=LOG,
        )

    async def _handshake(self):
        self.draft = ""
        self.final = None
        self.settled = False
        self.late = None
        transcription = {}
        if self.vocabulary:
            transcription["customVocabulary"] = self.vocabulary
        if self.smart:
            transcription["mode"] = "SMART"
        setup = {
            "model": f"models/{MODEL}",
            "generationConfig": {"responseModalities": ["TEXT"]},
            "inputAudioTranscription": transcription,
            # Voxmasq marks the speech itself, so the whole recording is one turn:
            # Google's own detection would end it at pauses, and a recording that
            # ends in silence would then never be answered.
            "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
        }
        try:
            await self.ws.send(json.dumps({"setup": setup}))
            while True:
                event = json.loads(await asyncio.wait_for(self.ws.recv(), 30))
                if not isinstance(event, dict):
                    raise RuntimeError(f"Invalid {self.label} event")
                if "setupComplete" in event:
                    break
            await self.ws.send(json.dumps({"realtimeInput": {"activityStart": {}}}))
        except ConnectionClosed as error:
            self.rejection = self._reason(error.rcvd.reason if error.rcvd else "")
            raise

    def _disconnected(self, *what):
        # A session Google closed says why in the close frame.
        reason = self.ws.close_reason if self.ws else ""
        return self._reason(reason) or super()._disconnected(*what)

    def _handle(self, event, emit):
        if self.settled:
            return False
        content = event.get("serverContent")
        activity = event.get("voiceActivity")
        if content is None and activity is None:
            return False
        if content is not None and not isinstance(content, dict):
            raise RuntimeError(f"Invalid {self.label} event")
        content = content or {}
        if (interim := content.get("interimInputTranscription")) is not None:
            text = self._text(interim)
            if self.final is None and text != self.draft:
                self.draft = text
                emit(Transcript(text))
        if (final := content.get("inputTranscription")) is not None:
            if not self.finishing:
                raise RuntimeError(f"{self.label} ended before recording stopped")
            self.final = self._text(final)
            # One recording is one turn, so its final transcript ends it.
            self._settle(emit)
            return True
        # generationComplete, turnComplete, or ACTIVITY_END ends the turn, ACTIVITY_END
        # alone when it held no speech. The transcript usually comes first but is not
        # ordered with them.
        ended = isinstance(activity, dict) and activity.get("type") == "ACTIVITY_END"
        complete = content.get("generationComplete") or content.get("turnComplete")
        if self.finishing and (complete or ended) and not self.late:
            self.late = asyncio.get_running_loop().call_later(
                LATE_FINAL_SECONDS, self._without_final, emit
            )
        return False

    def _settle(self, emit):
        self.settled = True
        if self.late:
            self.late.cancel()
        emit(Transcript(self._settled(), final=True))

    def _without_final(self, emit):
        if not self.settled and not self.done.done():
            self._settle(emit)
            self.done.set_result(None)

    async def cancel(self):
        if getattr(self, "late", None):
            self.late.cancel()
        await super().cancel()

    def _text(self, value):
        text = value.get("text", "") if isinstance(value, dict) else None
        if not isinstance(text, str):
            raise RuntimeError(f"Invalid {self.label} transcript")
        if len(text) > 16384:
            raise RuntimeError(f"{self.label} transcript exceeded the text buffer limit")
        # A leading space would make live typing retype the whole draft.
        return text.strip()

    def _settled(self):
        """The final transcript, or the draft when the final dropped much of it."""
        final = self.final if self.final is not None else self.draft
        # A smart transcript is shorter than the literal draft on purpose.
        if self.smart:
            return final
        if len(final) < TRUNCATED * len(self.draft) and len(self.draft) - len(final) >= DROPPED:
            self._warn("Gemini's final transcript dropped speech; using its draft")
            return self.draft
        return final

    async def _send_audio(self, audio):
        await self.ws.send(
            json.dumps(
                {
                    "realtimeInput": {
                        "audio": {
                            "data": base64.b64encode(audio).decode(),
                            "mimeType": f"audio/pcm;rate={RATE}",
                        }
                    }
                }
            )
        )

    async def _end_audio(self):
        # Ending the turn finalizes it: the transcript follows in about 0.1 to 0.7 s.
        await self.ws.send(json.dumps({"realtimeInput": {"activityEnd": {}}}))
