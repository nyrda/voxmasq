import asyncio
import base64
import json
import logging

from websockets.asyncio.client import connect

from .websocket import WebSocketBackend

# The handshake carries the key in a header, which websockets logs at DEBUG.
LOG = logging.getLogger("voxmasq.mistral.websocket")
LOG.setLevel(logging.INFO)
MODEL = "voxtral-mini-transcribe-realtime-3"
URL = "wss://{host}/v1/audio/transcriptions/realtime?model=" + MODEL
# Regional endpoints keep inference in the EU and EFTA or in the US.
HOSTS = {"global": "api.mistral.ai", "eu": "api.eu.mistral.ai", "us": "api.us.mistral.ai"}


class Backend(WebSocketBackend):
    name = "voxtral-api"
    label = "Mistral"

    def __init__(self, options):
        super().__init__(options)
        self.context = []

    async def begin(self, emit, terms=()):
        # Context bias steers spelling for the whole session without forcing it;
        # a short list biases each term more.
        self.context = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
        await super().begin(emit)

    async def _connect(self):
        return await connect(
            URL.format(host=HOSTS[self.options["region"]]),
            additional_headers={"Authorization": f"Bearer {self.key()}"},
            max_size=2**22,
            open_timeout=30,
            logger=LOG,
        )

    async def _expect(self, kind):
        event = json.loads(await asyncio.wait_for(self.ws.recv(), 30))
        if event.get("type") != kind:
            raise RuntimeError(f"API handshake failed; expected {kind}")

    async def _handshake(self):
        await self._expect("session.created")
        session = {
            "audio_format": {"encoding": "pcm_s16le", "sample_rate": 16000},
            "target_streaming_delay_ms": 480,
        }
        if self.context:
            session["context_bias"] = self.context
        await self.ws.send(json.dumps({"type": "session.update", "session": session}))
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
