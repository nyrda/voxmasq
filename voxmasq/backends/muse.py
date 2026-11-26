import asyncio
import json
import logging
import uuid

from websockets.asyncio.client import connect

from . import Transcript
from .websocket import WebSocketBackend

URL = "wss://api.meta.ai/v1/asr/realtime"
MODEL = "muse-voice-transcribe-1.0"
# The first message carries the key, and websockets logs frames at DEBUG.
LOG = logging.getLogger("voxmasq.muse.websocket")
LOG.setLevel(logging.INFO)


class Backend(WebSocketBackend):
    name = "muse-api"
    label = "Muse"

    async def _connect(self):
        return await connect(
            f"{URL}?sessionId=voxmasq-{uuid.uuid4()}",
            compression=None,
            max_size=2**22,
            open_timeout=30,
            logger=LOG,
        )

    async def _handshake(self):
        self.transcript = ""
        await self.ws.send(
            json.dumps(
                {
                    "authorization": {"accessToken": f"Bearer {self.key()}"},
                    "audioEncoding": f"PCM_{self.options['sample_rate'] // 1000}KHZ",
                    "model": MODEL,
                    "mode": "PUSH_TO_TALK",
                    "partialMode": "CUMULATIVE",
                    "emitAudioProgress": False,
                }
            )
        )
        ack = json.loads(await asyncio.wait_for(self.ws.recv(), 15))
        if not isinstance(ack.get("sessionId"), str) or not ack["sessionId"]:
            raise RuntimeError("Muse rejected the session")
        if ack.get("type") == "error":
            raise RuntimeError("Muse rejected the session")

    def _handle(self, event, emit):
        if event.get("type") != "transcript":
            return False
        text = event.get("transcript")
        final = event.get("final", False)
        if not isinstance(text, str) or type(final) is not bool:
            raise RuntimeError("Invalid Muse transcript")
        if final and not self.finishing:
            raise RuntimeError("Muse ended before recording stopped")
        if len(text) > 16384:
            raise RuntimeError("Muse transcript exceeded the text buffer limit")
        changed = text != self.transcript
        self.transcript = text
        if changed or final:
            emit(Transcript(text, final))
        return final

    async def _send_audio(self, audio):
        await self.ws.send(audio)

    async def _end_audio(self):
        await self.ws.send(json.dumps({"type": "endStream"}))
