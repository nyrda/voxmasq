import base64
import json
import logging
import sys

from websockets.asyncio.client import connect

from . import Transcript
from .websocket import WebSocketBackend

URL = "wss://api.inworld.ai/stt/v1/transcribe:streamBidirectional"
# The handshake carries the key in a header, which websockets logs at DEBUG.
LOG = logging.getLogger("voxmasq.inworld.websocket")
LOG.setLevel(logging.INFO)
MODEL = "inworld/inworld-stt-1"
MAX_PROMPTS = 100
# Besides letters and digits, Inworld rejects the whole request for any other character.
PUNCTUATION = frozenset(" .,'():!?;-")


def usable(term):
    return all(c.isalpha() or c.isdecimal() or c in PUNCTUATION for c in term)


class Backend(WebSocketBackend):
    name = "inworld-api"
    label = "Inworld"
    # Inworld accepts the connection and refuses a key with an error frame, about a
    # second after the configuration; nothing confirms an accepted one.
    key_settle_seconds = 5

    def __init__(self, options):
        super().__init__(options)
        self.prompts = []
        self.warned = set()

    async def begin(self, emit, terms=()):
        # Key terms are a soft recognition bias; a short list biases each term more.
        hints = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
        if skipped := [h for h in hints if not usable(h)]:
            self._warn(
                "Inworld skips vocabulary hints with unsupported characters: " + ", ".join(skipped)
            )
        hints = [h for h in hints if usable(h)]
        if len(hints) > MAX_PROMPTS:
            self._warn(f"Inworld uses the first {MAX_PROMPTS} of {len(hints)} vocabulary hints")
        self.prompts = hints[:MAX_PROMPTS]
        await super().begin(emit)

    def _warn(self, message):
        if message not in self.warned:
            self.warned.add(message)
            print(f"Voxmasq: {message}", file=sys.stderr, flush=True)

    async def _connect(self):
        return await connect(
            URL,
            additional_headers={"Authorization": f"Basic {self.key()}"},
            compression=None,
            max_size=2**22,
            open_timeout=30,
            logger=LOG,
        )

    async def _handshake(self):
        self.completed = ""
        self.partial = False
        config = {
            "modelId": MODEL,
            "audioEncoding": "LINEAR16",
            "sampleRateHertz": 16000,
            "numberOfChannels": 1,
        }
        if self.prompts:
            config["prompts"] = self.prompts
        await self.ws.send(json.dumps({"transcribeConfig": config}))

    def _handle(self, event, emit):
        result = event.get("result", {})
        if not isinstance(result, dict):
            raise RuntimeError("Invalid Inworld event")
        if event.get("error") or result.get("status", {}).get("code", 0):
            raise RuntimeError(
                "Inworld transcription failed; check credentials, quota, and connection"
            )
        if "usage" in result:
            if not self.finishing or self.partial:
                raise RuntimeError("Inworld ended before transcription finished")
            emit(Transcript(self.completed, final=True))
            return True
        value = result.get("transcription")
        if value is None:
            return False
        if not isinstance(value, dict):
            raise RuntimeError("Invalid Inworld transcript")
        text, final = value.get("transcript"), value.get("isFinal", False)
        if not isinstance(text, str) or type(final) is not bool:
            raise RuntimeError("Invalid Inworld transcript")
        separator = (
            " "
            if self.completed
            and text
            and not self.completed[-1].isspace()
            and not text[0].isspace()
            else ""
        )
        full = self.completed + separator + text
        if len(full) > 16384:
            raise RuntimeError("Inworld transcript exceeded the text buffer limit")
        self.partial = not final
        emit(Transcript(full))
        if final:
            self.completed = full
        return False

    async def _send_audio(self, audio):
        await self.ws.send(
            json.dumps(
                {
                    "audioChunk": {
                        "content": base64.b64encode(audio).decode(),
                    }
                }
            )
        )

    async def _end_audio(self):
        # closeStream finalizes pending audio. An endTurn before it finalizes an
        # empty turn, which Inworld may fill with invented text or the prompts.
        await self.ws.send(json.dumps({"closeStream": {}}))
