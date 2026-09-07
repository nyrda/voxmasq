import array
import asyncio
import base64
import contextlib
import json
import math
import sys

from websockets.asyncio.client import connect

from ..config import api_key

URL = "wss://api.mistral.ai/v1/audio/transcriptions/realtime?model=voxtral-mini-transcribe-realtime-2602"


class Backend:
    def __init__(self, options):
        self.options = options
        self.ws = None
        self.reader_task = None
        self.ready = False

    def validate(self):
        api_key(self.options)

    async def prepare(self):
        self.validate()
        self.ready = True

    async def _expect(self, kind):
        event = json.loads(await asyncio.wait_for(self.ws.recv(), 30))
        if event.get("type") != kind:
            raise RuntimeError(f"API handshake failed; expected {kind}")

    async def begin(self, emit):
        self.done = asyncio.get_running_loop().create_future()
        self.finishing = False
        try:
            self.ws = await connect(
                URL,
                additional_headers={"Authorization": f"Bearer {api_key(self.options)}"},
                max_size=2**22,
                open_timeout=30,
            )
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
            self.reader_task = asyncio.create_task(self._read(emit))
        except asyncio.CancelledError:
            await self.cancel()
            raise
        except Exception:
            await self.cancel()
            raise RuntimeError(
                "API connection failed; check credentials and connectivity"
            ) from None

    async def _read(self, emit):
        try:
            async for message in self.ws:
                event = json.loads(message)
                kind = event.get("type")
                if kind == "error":
                    raise RuntimeError(
                        "API transcription failed; check credentials, quota, and connection"
                    )
                if kind == "transcription.text.delta":
                    text = event.get("text", "")
                    if not isinstance(text, str):
                        raise RuntimeError("Invalid API text delta")
                    emit(text)
                if kind == "transcription.done":
                    if not self.finishing:
                        raise RuntimeError("API ended before recording stopped")
                    self.done.set_result(None)
                    return
            raise RuntimeError("API disconnected before transcription finished")
        except Exception as error:
            if not self.done.done():
                self.done.set_exception(error)

    async def send(self, pcm):
        if self.done.done():
            self.done.result()
            raise RuntimeError("API recording already ended")
        samples = array.array("f")
        samples.frombytes(pcm)
        if sys.byteorder != "little":
            samples.byteswap()
        values = array.array(
            "h",
            (
                min(32767, max(-32768, round(value * 32768))) if math.isfinite(value) else 0
                for value in samples
            ),
        )
        if sys.byteorder != "little":
            values.byteswap()
        await self.ws.send(
            json.dumps(
                {"type": "input_audio.append", "audio": base64.b64encode(values.tobytes()).decode()}
            )
        )

    async def finish(self):
        self.finishing = True
        await self.ws.send(json.dumps({"type": "input_audio.flush"}))
        await self.ws.send(json.dumps({"type": "input_audio.end"}))
        await self.done
        await self.cancel()
        return {}

    async def cancel(self):
        if self.reader_task:
            self.reader_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.reader_task
            self.reader_task = None
        if self.ws:
            await self.ws.close()
            self.ws = None
        if hasattr(self, "done") and self.done.done() and not self.done.cancelled():
            self.done.exception()  # Consume errors also when recording was cancelled.

    async def close(self):
        await self.cancel()
        self.ready = False
