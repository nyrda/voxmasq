import asyncio
import base64
import json

from websockets.asyncio.client import connect

from .websocket import WebSocketBackend

URL = "wss://api.mistral.ai/v1/audio/transcriptions/realtime?model=voxtral-mini-transcribe-realtime-2602"


class Backend(WebSocketBackend):
    name = "voxtral-api"
    label = "Mistral"

    async def _connect(self):
        return await connect(
            URL,
            additional_headers={"Authorization": f"Bearer {self.key()}"},
            max_size=2**22,
            open_timeout=30,
        )

    async def _expect(self, kind):
        event = json.loads(await asyncio.wait_for(self.ws.recv(), 30))
        if event.get("type") != kind:
            raise RuntimeError(f"API handshake failed; expected {kind}")

    async def _handshake(self):
        await self._expect("session.created")
        await self.ws.send(
            json.dumps(
                {
                    "type": "session.update",
                    "session": {
                        "audio_format": {"encoding": "pcm_s16le", "sample_rate": 16000},
                        "target_streaming_delay_ms": 480,
                    },
                }
            )
        )
        await self._expect("session.updated")

    def _handle(self, event, emit):
        kind = event.get("type")
        if kind == "transcription.text.delta":
            text = event.get("text", "")
            if not isinstance(text, str):
                raise RuntimeError("Invalid API text delta")
            emit(text)
        if kind == "transcription.done":
            if not self.finishing:
                raise RuntimeError("API ended before recording stopped")
            return True
        return False

    async def _send_audio(self, audio):
        await self.ws.send(
            json.dumps({"type": "input_audio.append", "audio": base64.b64encode(audio).decode()})
        )

    async def _end_audio(self):
        await self.ws.send(json.dumps({"type": "input_audio.flush"}))
        await self.ws.send(json.dumps({"type": "input_audio.end"}))
