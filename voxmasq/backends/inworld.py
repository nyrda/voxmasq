import base64
import json

from websockets.asyncio.client import connect

from . import Transcript
from .websocket import WebSocketBackend

URL = "wss://api.inworld.ai/stt/v1/transcribe:streamBidirectional"
MODEL = "inworld/inworld-stt-1"


class Backend(WebSocketBackend):
    name = "inworld-api"
    label = "Inworld"

    async def _connect(self):
        return await connect(
            URL,
            additional_headers={"Authorization": f"Basic {self.key()}"},
            compression=None,
            max_size=2**22,
            open_timeout=30,
        )

    async def _handshake(self):
        self.completed = ""
        self.partial = False
        await self.ws.send(
            json.dumps(
                {
                    "transcribeConfig": {
                        "modelId": MODEL,
                        "audioEncoding": "LINEAR16",
                        "sampleRateHertz": 16000,
                        "numberOfChannels": 1,
                    }
                }
            )
        )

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
        await self.ws.send(json.dumps({"endTurn": {}}))
        await self.ws.send(json.dumps({"closeStream": {}}))
